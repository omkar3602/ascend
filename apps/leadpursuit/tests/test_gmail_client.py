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
