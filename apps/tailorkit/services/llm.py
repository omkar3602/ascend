"""Azure OpenAI client + the structured-output helper every model call in
this app uses (reading a base resume, tailoring, shortening, reachout drafts).

Every call goes to one Azure deployment (AZURE_OPENAI_* in .env), so usage
is billed to your Azure subscription's credits. Azure is called through its
OpenAI-compatible /openai/v1 endpoint with the official `openai` SDK.

Structured output is done the portable way:

  1. Describe the schema in the system prompt and ask for JSON only.
  2. Ask for `response_format: {"type": "json_object"}`; if the deployment
     rejects it (a 400), retry the same messages without it.
  3. Parse the reply tolerantly (strip markdown fences, fall back to the
     outermost {...}) and validate with Pydantic.
  4. If it still doesn't validate, give the model exactly one chance to fix
     its own output before giving up.
"""
import json
import logging

from pydantic import ValidationError

from apps.tailorkit import config

log = logging.getLogger(__name__)

MAX_REPAIR_ATTEMPTS = 1

_client = None
# Set once Azure rejects `temperature` (reasoning models only accept the
# default), so later calls stop sending it.
_no_temperature = False


class LLMNotConfigured(Exception):
    pass


class _BadRequest(Exception):
    """A 400 from Azure - the request shape was rejected."""


def is_configured():
    return bool(config.AZURE_OPENAI_ENDPOINT and config.AZURE_OPENAI_API_KEY and config.AZURE_OPENAI_DEPLOYMENT)


def model_label():
    return f"{config.AZURE_OPENAI_DEPLOYMENT} on Azure"


def azure_base_url(endpoint):
    """Accepts the endpoint as the portal shows it, with or without the
    /openai/v1 suffix: https://<resource>.openai.azure.com/ or
    https://<resource>.services.ai.azure.com/openai/v1/."""
    endpoint = endpoint.strip().rstrip("/")
    for suffix in ("/openai/v1", "/openai"):
        if endpoint.endswith(suffix):
            endpoint = endpoint[: -len(suffix)]
            break
    return f"{endpoint}/openai/v1/"


def get_client():
    global _client
    if _client is None:
        if not is_configured():
            raise LLMNotConfigured("Azure isn't set up - add AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY to .env")
        from openai import OpenAI

        _client = OpenAI(api_key=config.AZURE_OPENAI_API_KEY, base_url=azure_base_url(config.AZURE_OPENAI_ENDPOINT))
    return _client


def _strip_fence(text):
    text = text.strip()
    if not text.startswith("```"):
        return text
    text = text[3:]
    if "\n" in text:
        # Drop an optional language tag on the fence's opening line ("```json").
        first_line, rest = text.split("\n", 1)
        text = rest if first_line.strip().isalpha() or not first_line.strip() else text
    return text[: text.rfind("```")].strip() if "```" in text else text.strip()


def extract_json(text):
    """Tolerant JSON extraction: exact parse first, then the outermost
    {...} or [...] found in the text. Returns None rather than raising."""
    text = _strip_fence(text or "")
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start, end = text.find(open_ch), text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except ValueError:
                continue
    return None


def _chat(client, messages, max_tokens, temperature, use_json_mode):
    """Newer OpenAI models take max_completion_tokens (which also covers
    their reasoning tokens) and reject a non-default temperature."""
    global _no_temperature
    from openai import BadRequestError

    kwargs = dict(model=config.AZURE_OPENAI_DEPLOYMENT, messages=messages, max_completion_tokens=max_tokens)
    if use_json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if not _no_temperature:
        kwargs["temperature"] = temperature
    try:
        return client.chat.completions.create(**kwargs)
    except BadRequestError as exc:
        if "temperature" in kwargs and "temperature" in str(exc).lower():
            log.info("Azure deployment %s rejected temperature; retrying without it", config.AZURE_OPENAI_DEPLOYMENT)
            _no_temperature = True
            return _chat(client, messages, max_tokens, temperature, use_json_mode)
        raise _BadRequest(str(exc)) from exc


def complete_json(system, user_content, schema_cls, max_tokens=4000, temperature=0.4):
    """Ask the deployment for one JSON object matching schema_cls's shape and
    return a validated instance. Raises RuntimeError if the model never
    produces something that validates, after one repair attempt."""
    client = get_client()
    schema = schema_cls.model_json_schema()
    full_system = (
        f"{system}\n\n"
        "Respond with a single JSON object and nothing else - no markdown fences, "
        f"no commentary before or after it. It must match this JSON Schema:\n{json.dumps(schema)}"
    )
    messages = [{"role": "system", "content": full_system}, {"role": "user", "content": user_content}]

    use_json_mode = True
    last_error = None
    for attempt in range(MAX_REPAIR_ATTEMPTS + 1):
        try:
            response = _chat(client, messages, max_tokens, temperature, use_json_mode)
        except _BadRequest as exc:
            if not use_json_mode:
                raise RuntimeError(f"Azure rejected the request: {exc}") from exc
            # This deployment doesn't support response_format - degrade to
            # plain prompting instead of failing.
            log.info("%s rejected json_object mode (%s); retrying without it", model_label(), exc)
            use_json_mode = False
            response = _chat(client, messages, max_tokens, temperature, use_json_mode)

        choice = response.choices[0]
        text = choice.message.content or ""
        if choice.finish_reason == "content_filter":
            raise RuntimeError("Azure's content filter blocked the response")

        if choice.finish_reason == "length":
            # Ran out of output tokens before finishing - usually a
            # reasoning model that spent its budget thinking. Give the retry
            # more room rather than repeating with the same budget.
            last_error = f"ran out of output tokens (max {max_tokens}) before finishing - the response was cut off mid-answer"
            max_tokens = min(max_tokens * 2, 32000)
        else:
            parsed = extract_json(text)
            if parsed is not None:
                try:
                    return schema_cls.model_validate(parsed)
                except ValidationError as exc:
                    last_error = f"validation error: {exc}"
            else:
                last_error = f"response was not valid JSON: {text[:200]!r}"

        if attempt < MAX_REPAIR_ATTEMPTS:
            messages.append({"role": "assistant", "content": text})
            messages.append(
                {
                    "role": "user",
                    "content": f"That didn't work: {last_error}. Reply again with ONLY the corrected JSON object, no other text.",
                }
            )

    raise RuntimeError(f"model never returned valid JSON matching the schema: {last_error}")


if __name__ == "__main__":
    # Connection check, from the repo root: .venv/bin/python -m apps.tailorkit.services.llm
    from pydantic import BaseModel

    class _Ping(BaseModel):
        ok: bool

    print(f"Calling {model_label()}...")
    print("Connected:", complete_json("Reply with ok set to true.", "ping", _Ping, max_tokens=2000).ok)
