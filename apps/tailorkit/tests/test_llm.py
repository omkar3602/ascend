from types import SimpleNamespace

import httpx2 as httpx  # the HTTP client openai depends on
import openai
import pytest
from pydantic import BaseModel

from apps.tailorkit import config
from apps.tailorkit.services import llm


class _Out(BaseModel):
    ok: bool


def _reply(text, finish="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish)])


def _bad_request(message):
    response = httpx.Response(400, request=httpx.Request("POST", "https://x/openai/v1/chat/completions"))
    return openai.BadRequestError(message, response=response, body=None)


@pytest.fixture
def fake_azure(monkeypatch):
    """Records every create() call; `script` decides what each one returns."""
    calls, script = [], []

    def create(**kwargs):
        calls.append(kwargs)
        result = script.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "_client", client)
    monkeypatch.setattr(llm, "_no_temperature", False)
    return calls, script


@pytest.mark.parametrize("endpoint", [
    "https://res.openai.azure.com",
    "https://res.openai.azure.com/",
    "https://res.openai.azure.com/openai/v1/",
    "https://res.openai.azure.com/openai",
])
def test_endpoint_is_normalised_to_the_v1_api(endpoint):
    assert llm.azure_base_url(endpoint) == "https://res.openai.azure.com/openai/v1/"


def test_calls_the_deployment_with_json_mode(fake_azure):
    calls, script = fake_azure
    script.append(_reply('{"ok": true}'))
    assert llm.complete_json("sys", "user", _Out, max_tokens=500, temperature=0.2).ok
    call = calls[0]
    assert call["model"] == config.AZURE_OPENAI_DEPLOYMENT
    assert call["max_completion_tokens"] == 500 and "max_tokens" not in call
    assert call["response_format"] == {"type": "json_object"} and call["temperature"] == 0.2


def test_drops_temperature_once_the_deployment_rejects_it(fake_azure):
    calls, script = fake_azure
    script += [_bad_request("Unsupported value: 'temperature' does not support 0.2"), _reply('{"ok": true}'), _reply('{"ok": true}')]
    llm.complete_json("sys", "user", _Out, temperature=0.2)
    llm.complete_json("sys", "user", _Out, temperature=0.2)
    assert "temperature" in calls[0] and "temperature" not in calls[1] and "temperature" not in calls[2]


def test_falls_back_to_plain_prompting_without_json_mode(fake_azure):
    calls, script = fake_azure
    script += [_bad_request("response_format json_object is not supported"), _reply('```json\n{"ok": true}\n```')]
    assert llm.complete_json("sys", "user", _Out).ok
    assert "response_format" in calls[0] and "response_format" not in calls[1]


def test_retries_with_more_room_when_cut_off(fake_azure):
    calls, script = fake_azure
    script += [_reply("", finish="length"), _reply('{"ok": true}')]
    assert llm.complete_json("sys", "user", _Out, max_tokens=1000).ok
    assert [c["max_completion_tokens"] for c in calls] == [1000, 2000]


def test_content_filter_is_reported(fake_azure):
    _, script = fake_azure
    script.append(_reply("", finish="content_filter"))
    with pytest.raises(RuntimeError, match="content filter"):
        llm.complete_json("sys", "user", _Out)


def test_not_configured_without_endpoint_and_key(monkeypatch):
    monkeypatch.setattr(config, "AZURE_OPENAI_API_KEY", "")
    monkeypatch.setattr(llm, "_client", None)
    assert not llm.is_configured()
    with pytest.raises(llm.LLMNotConfigured):
        llm.get_client()
