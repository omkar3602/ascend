"""Gmail via the official API with a one-time OAuth consent.

Files under instance/ (both gitignored):
  gmail_client_secret.json  - downloaded by hand from Google Cloud console
                              (OAuth client of type "Web application")
  gmail_token.json          - written by finish_auth(); holds the refresh
                              token, auto-refreshed on load.

Sending builds a MIME message with the resume PDF attached and POSTs it as
base64url. Replies are read back by the poller through threads().get().
"""
import base64
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, parseaddr

import config

log = logging.getLogger(__name__)

# gmail.compose is a superset of gmail.send that additionally allows
# creating/reading/updating/deleting drafts and sending an existing draft -
# needed so drafts made here also show up in the user's real Gmail Drafts.
# Anyone who connected before this scope changed has to reconnect once
# (Disconnect, then Connect again) - an old gmail.send-only token can't be
# silently upgraded, and draft calls with it fail with a 403.
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
]

_profile_email_cache = {"value": None}

# The nav bar's context_processor calls is_connected() on *every* page
# render, and a naive google-auth Request() has no timeout - if Google's
# token endpoint is slow or a connection hangs in SYN_SENT (seen in
# practice on this network), that stalls every request in the app, not
# just the Gmail-specific ones. Two mitigations: a short hard timeout on
# the actual network call, and a brief cache so concurrent renders don't
# each trigger their own refresh.
GMAIL_NETWORK_TIMEOUT_S = 5
_CONNECTED_CACHE_TTL_S = 15
_connected_cache = {"value": None, "checked_at": 0.0}
_connected_lock = threading.Lock()


def _timeout_session():
    import requests
    from requests.adapters import HTTPAdapter

    class _TimeoutAdapter(HTTPAdapter):
        def send(self, *args, **kwargs):
            kwargs.setdefault("timeout", GMAIL_NETWORK_TIMEOUT_S)
            return super().send(*args, **kwargs)

    session = requests.Session()
    adapter = _TimeoutAdapter()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


class GmailNotConnected(Exception):
    pass


def has_client_secret():
    return os.path.exists(config.GMAIL_CLIENT_SECRET_PATH)


def _save_credentials(creds):
    with open(config.GMAIL_TOKEN_PATH, "w") as fh:
        fh.write(creds.to_json())
    try:
        os.chmod(config.GMAIL_TOKEN_PATH, 0o600)
    except OSError:
        pass
    # A freshly-written token (new connect, or a refresh that just
    # succeeded) is by definition connected - don't leave a stale "not
    # connected" cache entry from an earlier failed check sitting around.
    _invalidate_connected_cache()


def load_credentials():
    """Cached credentials, refreshed and re-saved if the access token has
    expired. None if never connected or the refresh token was revoked."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not os.path.exists(config.GMAIL_TOKEN_PATH):
        return None
    try:
        creds = Credentials.from_authorized_user_file(config.GMAIL_TOKEN_PATH, GMAIL_SCOPES)
    except (ValueError, json.JSONDecodeError) as exc:
        log.warning("gmail token file unreadable: %s", exc)
        return None
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request(session=_timeout_session()))
        except Exception as exc:  # noqa: BLE001 - google-auth raises a family of errors
            log.warning("gmail token refresh failed: %s", exc)
            return None
        _save_credentials(creds)
        return creds
    return None


def is_connected():
    """Cached for a few seconds so a page render that hits this from several
    places (nav badge, folder counts, etc.) doesn't fire off that many
    refresh attempts, and so a slow/hung one doesn't stall every request
    behind it - see the cache/timeout comment above."""
    now = time.monotonic()
    if now - _connected_cache["checked_at"] < _CONNECTED_CACHE_TTL_S:
        return _connected_cache["value"]
    if not _connected_lock.acquire(blocking=False):
        # Someone else is already refreshing; serve the last known value
        # rather than piling on and waiting for their result.
        return _connected_cache["value"]
    try:
        value = load_credentials() is not None
        _connected_cache["value"] = value
        _connected_cache["checked_at"] = time.monotonic()
        return value
    finally:
        _connected_lock.release()


def _invalidate_connected_cache():
    _connected_cache["value"] = None
    _connected_cache["checked_at"] = 0.0


def disconnect():
    _profile_email_cache["value"] = None
    _invalidate_connected_cache()
    if os.path.exists(config.GMAIL_TOKEN_PATH):
        os.remove(config.GMAIL_TOKEN_PATH)


def _flow(redirect_uri, state=None, code_verifier=None):
    from google_auth_oauthlib.flow import Flow

    if not has_client_secret():
        raise GmailNotConnected(
            f"missing {config.GMAIL_CLIENT_SECRET_PATH} - download the OAuth client JSON from Google Cloud"
        )
    return Flow.from_client_secrets_file(
        config.GMAIL_CLIENT_SECRET_PATH,
        scopes=GMAIL_SCOPES,
        redirect_uri=redirect_uri,
        state=state,
        code_verifier=code_verifier,
    )


def build_auth_url(redirect_uri):
    """Returns (authorization_url, state, code_verifier). `prompt=consent`
    forces Google to issue a refresh token even if the user consented
    before.

    google-auth-oauthlib auto-generates a PKCE code_verifier here and only
    keeps it on this Flow instance - since /connect and /callback are
    separate requests (each building its own Flow), the caller must stash
    `code_verifier` (session works fine, same as `state`) and hand it back
    to finish_auth(), or the token exchange fails with a `Missing code
    verifier` invalid_grant error from Google.
    """
    flow = _flow(redirect_uri)
    auth_url, state = flow.authorization_url(
        access_type="offline", prompt="consent", include_granted_scopes="true"
    )
    return auth_url, state, flow.code_verifier


def finish_auth(redirect_uri, authorization_response, state, code_verifier):
    """Exchange the callback URL for tokens and persist them."""
    if authorization_response.startswith("http://"):
        # oauthlib refuses plain-http callbacks unless told it's local dev.
        # Only loopback dev ever hits this; Tailscale is HTTPS end to end.
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
    # build_auth_url() passes include_granted_scopes=true, so anyone who
    # granted a scope under an older GMAIL_SCOPES list (e.g. gmail.send,
    # before it was replaced by gmail.compose) gets that old scope folded
    # back in by Google alongside what we actually asked for this time.
    # oauthlib's strict scope check then raises "Scope has changed" because
    # the granted set is a superset of the requested one - relax it, since
    # a superset that still contains everything we requested is fine.
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    flow = _flow(redirect_uri, state=state, code_verifier=code_verifier)
    flow.fetch_token(authorization_response=authorization_response)
    creds = flow.credentials
    _save_credentials(creds)
    _profile_email_cache["value"] = None
    return creds


def get_service():
    from googleapiclient.discovery import build

    creds = load_credentials()
    if creds is None:
        raise GmailNotConnected("Gmail is not connected - connect it from Settings")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def get_profile_email():
    if _profile_email_cache["value"]:
        return _profile_email_cache["value"]
    profile = get_service().users().getProfile(userId="me").execute()
    _profile_email_cache["value"] = (profile.get("emailAddress") or "").lower()
    return _profile_email_cache["value"]


def _build_mime(to_email, subject, body_text, to_name=None, from_name=None,
                attachment_path=None, attachment_filename=None, extra_headers=None):
    sender = get_profile_email()
    msg = MIMEMultipart("mixed")
    msg["To"] = formataddr((to_name, to_email)) if to_name else to_email
    msg["From"] = formataddr((from_name, sender)) if from_name else sender
    msg["Subject"] = subject
    for name, value in (extra_headers or {}).items():
        if value:
            msg[name] = value
    msg.attach(MIMEText(body_text, "plain", "utf-8"))

    if attachment_path:
        with open(attachment_path, "rb") as fh:
            part = MIMEApplication(fh.read(), _subtype="pdf")
        part.add_header(
            "Content-Disposition",
            "attachment",
            filename=attachment_filename or os.path.basename(attachment_path),
        )
        msg.attach(part)

    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


def send_email(to_email, subject, body_text, to_name=None, from_name=None,
               attachment_path=None, attachment_filename=None):
    """Send directly with no Gmail draft involved - the fallback path for a
    message that never got (or lost) a Gmail draft. Returns (gmail_message_id,
    gmail_thread_id)."""
    raw = _build_mime(to_email, subject, body_text, to_name, from_name, attachment_path, attachment_filename)
    sent = get_service().users().messages().send(userId="me", body={"raw": raw}).execute()
    return sent.get("id"), sent.get("threadId")


def reply_subject(subject):
    subject = (subject or "").strip()
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


def send_reply(thread_id, to_email, subject, body_text, to_name=None, from_name=None):
    """Reply inside an existing thread. threadId keeps it in the thread on our
    side; In-Reply-To/References (from the thread's newest message) are what
    thread it in the recipient's mail client. Returns (gmail_message_id,
    gmail_thread_id)."""
    messages = get_thread(thread_id).get("messages") or []
    headers = ((messages[-1].get("payload") or {}).get("headers") or []) if messages else []
    parent_id = _header(headers, "Message-ID")
    references = " ".join(p for p in (_header(headers, "References"), parent_id) if p)
    raw = _build_mime(
        to_email, reply_subject(subject), body_text, to_name, from_name,
        extra_headers={"In-Reply-To": parent_id, "References": references},
    )
    sent = get_service().users().messages().send(userId="me", body={"raw": raw, "threadId": thread_id}).execute()
    return sent.get("id"), sent.get("threadId")


def create_draft(to_email, subject, body_text, to_name=None, from_name=None,
                  attachment_path=None, attachment_filename=None):
    """Create a Gmail draft. Returns (gmail_draft_id, gmail_message_id, gmail_thread_id)."""
    raw = _build_mime(to_email, subject, body_text, to_name, from_name, attachment_path, attachment_filename)
    draft = get_service().users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    message = draft.get("message") or {}
    return draft.get("id"), message.get("id"), message.get("threadId")


def update_draft(draft_id, to_email, subject, body_text, to_name=None, from_name=None,
                  attachment_path=None, attachment_filename=None):
    """Overwrite an existing Gmail draft's content. Returns (gmail_message_id,
    gmail_thread_id) - Gmail assigns a fresh message id to the draft on every
    update, so both need re-storing even though the draft id itself is stable."""
    raw = _build_mime(to_email, subject, body_text, to_name, from_name, attachment_path, attachment_filename)
    draft = get_service().users().drafts().update(userId="me", id=draft_id, body={"message": {"raw": raw}}).execute()
    message = draft.get("message") or {}
    return message.get("id"), message.get("threadId")


def send_draft(draft_id):
    """Send an existing Gmail draft as-is. Returns (gmail_message_id, gmail_thread_id)."""
    sent = get_service().users().drafts().send(userId="me", body={"id": draft_id}).execute()
    return sent.get("id"), sent.get("threadId")


def delete_draft(draft_id):
    get_service().users().drafts().delete(userId="me", id=draft_id).execute()


def get_thread(thread_id):
    return get_service().users().threads().get(userId="me", id=thread_id, format="full").execute()


# --- message parsing -------------------------------------------------------

def _header(headers, name):
    for h in headers or []:
        if (h.get("name") or "").lower() == name.lower():
            return h.get("value") or ""
    return ""


def _decode_body(data):
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def _walk_parts(payload, found):
    mime = payload.get("mimeType") or ""
    body = payload.get("body") or {}
    if mime == "text/plain" and body.get("data") and not found["text"]:
        found["text"] = _decode_body(body["data"])
    elif mime == "text/html" and body.get("data") and not found["html"]:
        found["html"] = _decode_body(body["data"])
    for part in payload.get("parts") or []:
        _walk_parts(part, found)


def parse_message(message):
    """Flatten a Gmail API message (format=full) into the fields ThreadMessage
    stores. Never raises on odd payloads - missing pieces come back empty."""
    payload = message.get("payload") or {}
    headers = payload.get("headers") or []
    found = {"text": "", "html": ""}
    _walk_parts(payload, found)
    internal_ms = message.get("internalDate")
    internal_date = None
    if internal_ms:
        try:
            internal_date = datetime.fromtimestamp(int(internal_ms) / 1000, tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, OverflowError):
            internal_date = None
    from_raw = _header(headers, "From")
    return {
        "gmail_message_id": message.get("id"),
        "gmail_thread_id": message.get("threadId"),
        "from_address": parseaddr(from_raw)[1].lower() or from_raw,
        "from_display": from_raw,
        "to_address": _header(headers, "To"),
        "subject": _header(headers, "Subject"),
        "snippet": message.get("snippet") or "",
        "body_text": found["text"],
        "body_html": found["html"],
        "internal_date": internal_date,
        "label_ids": message.get("labelIds") or [],
    }
