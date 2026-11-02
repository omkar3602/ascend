"""Tells automatic delivery notices apart from replies written by a person.

Mail servers report failures by replying in the original thread, so without
this a dead address looks exactly like a recruiter who wrote back.
"""
BOUNCE = "bounce"  # the mail wasn't delivered and won't be
DELAY = "delay"  # still retrying; neither a reply nor a failure yet

AUTOMATED_SENDERS = ("mailer-daemon", "mail-daemon", "postmaster")
NOTICE_SUBJECTS = (
    "delivery status notification",
    "undeliverable",
    "undelivered mail",
    "mail delivery failed",
    "mail delivery failure",
    "delivery failure",
    "delivery has failed",
    "failure notice",
    "returned mail",
    "returned to sender",
)
DELAY_MARKERS = ("(delay)", "delayed", "delivery incomplete", "will retry", "will keep trying")


def classify(from_address, subject, body=""):
    """Returns BOUNCE, DELAY, or None for an ordinary message. A subject only
    counts at the start, so a person's "Re: undeliverable..." stays a reply."""
    sender = (from_address or "").strip().lower().split("@")[0]
    title = (subject or "").strip().lower()
    if not sender.startswith(AUTOMATED_SENDERS) and not title.startswith(NOTICE_SUBJECTS):
        return None
    text = f"{title}\n{(body or '').lower()}"
    if any(marker in text for marker in DELAY_MARKERS) and "address not found" not in text:
        return DELAY
    return BOUNCE
