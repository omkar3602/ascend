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
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, parseaddr

import config

log = logging.getLogger(__name__)

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]

_profile_email_cache = {"value": None}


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
            creds.refresh(Request())
        except Exception as exc:  # noqa: BLE001 - google-auth raises a family of errors
            log.warning("gmail token refresh failed: %s", exc)
            return None
        _save_credentials(creds)
        return creds
    return None


def is_connected():
    return load_credentials() is not None


def disconnect():
    _profile_email_cache["value"] = None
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


def send_email(to_email, subject, body_text, to_name=None, from_name=None,
               attachment_path=None, attachment_filename=None):
    """Send and return (gmail_message_id, gmail_thread_id)."""
    service = get_service()
    sender = get_profile_email()

    msg = MIMEMultipart("mixed")
    msg["To"] = formataddr((to_name, to_email)) if to_name else to_email
    msg["From"] = formataddr((from_name, sender)) if from_name else sender
    msg["Subject"] = subject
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

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()
    return sent.get("id"), sent.get("threadId")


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
