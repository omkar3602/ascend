import base64

from services.gmail_client import parse_message


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_parse_message_walks_multipart_and_decodes():
    msg = {
        "id": "m1",
        "threadId": "t1",
        "snippet": "Thanks for reaching out",
        "internalDate": "1700000000000",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": "Jane Doe <jane@stripe.com>"},
                {"name": "To", "value": "me@gmail.com"},
                {"name": "Subject", "value": "Re: Backend role"},
            ],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64("Thanks for reaching out!")}},
                {"mimeType": "text/html", "body": {"data": _b64("<p>Thanks</p>")}},
            ],
        },
    }
    parsed = parse_message(msg)
    assert parsed["from_address"] == "jane@stripe.com"
    assert parsed["from_display"] == "Jane Doe <jane@stripe.com>"
    assert parsed["subject"] == "Re: Backend role"
    assert parsed["body_text"] == "Thanks for reaching out!"
    assert parsed["body_html"] == "<p>Thanks</p>"
    assert parsed["internal_date"].year == 2023


def test_parse_message_tolerates_missing_pieces():
    parsed = parse_message({"id": "m2"})
    assert parsed["gmail_message_id"] == "m2"
    assert parsed["body_text"] == ""
    assert parsed["internal_date"] is None


def test_send_reply_threads_onto_the_newest_message(monkeypatch):
    from email import message_from_bytes

    from services import gmail_client

    thread = {"messages": [
        {"payload": {"headers": [{"name": "Message-ID", "value": "<first@x>"}]}},
        {"payload": {"headers": [{"name": "Message-ID", "value": "<second@x>"}, {"name": "References", "value": "<first@x>"}]}},
    ]}
    sent = {}

    class _Service:
        def users(self): return self
        def messages(self): return self
        def send(self, userId, body):
            sent.update(body)
            return self
        def execute(self): return {"id": "m3", "threadId": "t1"}

    monkeypatch.setattr(gmail_client, "get_thread", lambda thread_id: thread)
    monkeypatch.setattr(gmail_client, "get_service", lambda: _Service())
    monkeypatch.setattr(gmail_client, "get_profile_email", lambda: "me@example.com")

    assert gmail_client.send_reply("t1", "jane@stripe.com", "Backend Engineer", "Thanks!", to_name="Jane") == ("m3", "t1")
    assert sent["threadId"] == "t1"
    mime = message_from_bytes(base64.urlsafe_b64decode(sent["raw"]))
    assert mime["Subject"] == "Re: Backend Engineer"
    assert mime["In-Reply-To"] == "<second@x>" and mime["References"] == "<first@x> <second@x>"
    assert gmail_client.reply_subject("RE: hi") == "RE: hi"
