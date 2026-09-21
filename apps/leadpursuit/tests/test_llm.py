"""services/llm.py's model-agnostic parts: tolerant JSON extraction and the
json_object -> plain-prompt fallback + repair loop, with the OpenRouter
client itself stubbed so no network call happens."""
import httpx
import pytest
from openrouter.components import badrequestresponseerrordata as bred
from openrouter.errors.badrequestresponse_error import BadRequestResponseError, BadRequestResponseErrorData

from services import llm
from services.llm_schema import DraftEmail


def test_extract_json_handles_clean_fenced_and_surrounded_text():
    clean = '{"subject": "Hi", "body_text": "Hi {first_name},\\n\\nBody"}'
    assert llm.extract_json(clean)["subject"] == "Hi"
    assert llm.extract_json("```json\n" + clean + "\n```")["subject"] == "Hi"
    assert llm.extract_json("Sure, here you go:\n" + clean + "\nHope that helps!")["subject"] == "Hi"
    assert llm.extract_json("not json at all") is None
    assert llm.extract_json("") is None


def test_text_of_handles_plain_string_and_content_item_list():
    class _Item:
        def __init__(self, text):
            self.text = text

    assert llm._text_of(type("M", (), {"content": "hello"})()) == "hello"
    assert llm._text_of(type("M", (), {"content": [_Item("a"), _Item("b")]})()) == "ab"
    assert llm._text_of(type("M", (), {"content": None})()) == ""


class _Msg:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content, finish_reason="stop"):
        self.message = _Msg(content)
        self.finish_reason = finish_reason


class _Response:
    def __init__(self, content, finish_reason="stop"):
        self.choices = [_Choice(content, finish_reason)]


class _FakeChat:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def send(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class _FakeClient:
    def __init__(self, replies):
        self.chat = _FakeChat(replies)


def _fake_bad_request(message="response_format not supported for this model"):
    raw = httpx.Response(
        400,
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        json={"error": {"code": 400, "message": message}},
    )
    data = BadRequestResponseErrorData(error=bred.BadRequestResponseErrorData(code=400, message=message))
    return BadRequestResponseError(data=data, raw_response=raw)


GOOD_JSON = '{"subject": "Backend role", "body_text": "Hi {first_name},\\n\\nBody.\\n\\nOmkar"}'


def test_complete_json_succeeds_on_first_valid_reply(monkeypatch):
    fake = _FakeClient([_Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    result = llm.complete_json("sys", "user", DraftEmail)
    assert result.subject == "Backend role"
    assert fake.chat.calls[0]["response_format"].type == "json_object"


def test_complete_json_repairs_once_on_bad_json_then_succeeds(monkeypatch):
    fake = _FakeClient([_Response("not json"), _Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    result = llm.complete_json("sys", "user", DraftEmail)
    assert result.subject == "Backend role"
    assert len(fake.chat.calls) == 2
    # the repair turn carries the model's bad output + a correction request
    second_messages = fake.chat.calls[1]["messages"]
    assert second_messages[-2]["role"] == "assistant" and second_messages[-2]["content"] == "not json"
    assert "corrected JSON" in second_messages[-1]["content"]


def test_complete_json_gives_up_after_repair_attempt(monkeypatch):
    fake = _FakeClient([_Response("nope"), _Response("still nope")])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    with pytest.raises(RuntimeError, match="never returned valid JSON"):
        llm.complete_json("sys", "user", DraftEmail)


def test_complete_json_falls_back_when_json_mode_is_rejected(monkeypatch):
    fake = _FakeClient([_fake_bad_request(), _Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    result = llm.complete_json("sys", "user", DraftEmail)
    assert result.subject == "Backend role"
    calls = fake.chat.calls
    assert "response_format" in calls[0] and "response_format" not in calls[1]


def test_complete_json_does_not_retry_json_mode_twice(monkeypatch):
    """A second BadRequestResponseError, once already in plain-prompt mode,
    must propagate rather than looping forever."""
    fake = _FakeClient([_fake_bad_request(), _fake_bad_request("still broken")])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    with pytest.raises(BadRequestResponseError):
        llm.complete_json("sys", "user", DraftEmail)


def test_complete_json_raises_on_a_content_filter_stop(monkeypatch):
    fake = _FakeClient([_Response("", finish_reason="content_filter")])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    with pytest.raises(RuntimeError, match="content filter"):
        llm.complete_json("sys", "user", DraftEmail)


def test_complete_json_distinguishes_truncation_from_noncompliance(monkeypatch):
    """A finish_reason of 'length' means the model ran out of room, not that
    it ignored the instruction - the error should say so, and the retry
    should get more tokens rather than repeating with the same budget."""
    fake = _FakeClient([_Response("partial reasoning that never reache", finish_reason="length"), _Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    result = llm.complete_json("sys", "user", DraftEmail, max_tokens=100)
    assert result.subject == "Backend role"
    assert fake.chat.calls[0]["max_tokens"] == 100
    assert fake.chat.calls[1]["max_tokens"] == 200  # doubled after the truncation
    correction = fake.chat.calls[1]["messages"][-1]["content"]
    assert "ran out of output tokens" in correction and "cut off mid-answer" in correction


def test_complete_json_caps_the_doubled_token_budget(monkeypatch):
    fake = _FakeClient([_Response("x", finish_reason="length"), _Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    llm.complete_json("sys", "user", DraftEmail, max_tokens=30000)
    assert fake.chat.calls[1]["max_tokens"] == 32000  # capped, not 60000


def test_complete_json_passes_plugins_through(monkeypatch):
    fake = _FakeClient([_Response(GOOD_JSON)])
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    llm.complete_json("sys", "user", DraftEmail, plugins=[{"id": "web-fetch", "max_uses": 3}])
    assert fake.chat.calls[0]["plugins"] == [{"id": "web-fetch", "max_uses": 3}]
