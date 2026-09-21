"""Shared OpenRouter client + the structured-output helper every LLM call
in this app uses (drafting, resume tailoring, resume import, posting
extraction).

Uses OpenRouter's own official SDK (`openrouter` on PyPI, OpenRouterTeam/
python-sdk) rather than pointing an unrelated vendor's SDK at OpenRouter's
base URL - it gives typed request/response models and a real OpenRouter
error hierarchy instead of guessing at how a compatibility shim maps onto
OpenRouter's actual error shapes.

`OPENROUTER_MODEL` can be any model slug from openrouter.ai/models - Claude,
GPT, Gemini, Llama, DeepSeek, whatever. The tradeoff for that freedom is that
not every model/provider behind OpenRouter supports native JSON-schema-
constrained output the way a single vendor's API might, so structured
output here is done the portable way instead of the strict way:

  1. Describe the schema in the system prompt and ask for JSON only.
  2. Try `response_format: {"type": "json_object"}` - most capable models
     honour it and it measurably reduces chatty preambles - but if the
     specific model/provider rejects the parameter outright (a 400 from
     OpenRouter), drop it and retry the same messages in plain-prompt mode
     rather than failing.
  3. Parse the reply tolerantly (strip markdown fences, fall back to the
     outermost {...}) and validate with Pydantic.
  4. If it still doesn't validate, give the model exactly one chance to fix
     its own output before giving up.
"""
import json
import logging

from pydantic import ValidationError

import config

log = logging.getLogger(__name__)

MAX_REPAIR_ATTEMPTS = 1

_client = None


class LLMNotConfigured(Exception):
    pass


def is_configured():
    return bool(config.OPENROUTER_API_KEY)


def get_client():
    global _client
    if _client is None:
        if not is_configured():
            raise LLMNotConfigured("OPENROUTER_API_KEY is not set")
        from openrouter import OpenRouter

        _client = OpenRouter(api_key=config.OPENROUTER_API_KEY)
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


def _text_of(message):
    """Assistant message content is either a plain string or a list of
    content items (e.g. alongside reasoning/image parts) - handle both."""
    content = message.content
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "".join(getattr(item, "text", None) or "" for item in content)


def _chat(client, messages, max_tokens, temperature, use_json_mode, plugins):
    from openrouter import components

    kwargs = dict(model=config.OPENROUTER_MODEL, messages=messages, max_tokens=max_tokens, temperature=temperature)
    if use_json_mode:
        kwargs["response_format"] = components.ChatFormatJSONObjectConfig(type="json_object")
    if plugins:
        kwargs["plugins"] = plugins
    return client.chat.send(**kwargs)


def complete_json(system, user_content, schema_cls, max_tokens=4000, temperature=0.4, plugins=None):
    """Ask the configured model for one JSON object matching schema_cls's
    shape and return a validated instance. Raises RuntimeError if the model
    never produces something that validates, after one repair attempt."""
    from openrouter.errors import BadRequestResponseError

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
            response = _chat(client, messages, max_tokens, temperature, use_json_mode, plugins)
        except BadRequestResponseError as exc:
            if use_json_mode:
                # This model/provider doesn't support response_format at
                # all - degrade to plain prompting instead of failing.
                log.info(
                    "OpenRouter model %s rejected json_object mode (%s); retrying without it",
                    config.OPENROUTER_MODEL, exc,
                )
                use_json_mode = False
                response = _chat(client, messages, max_tokens, temperature, use_json_mode, plugins)
            else:
                raise

        choice = response.choices[0]
        text = _text_of(choice.message)
        if choice.finish_reason == "content_filter":
            raise RuntimeError("model declined the request (content filter)")

        if choice.finish_reason == "length":
            # Ran out of output tokens before finishing - most likely a
            # verbose/reasoning model that burned its budget on a preamble
            # and never reached the JSON. Distinguish this from "the model
            # ignored the instruction" (same symptom, different fix) and
            # give the retry more room rather than repeating with the same
            # budget that already wasn't enough.
            last_error = f"ran out of output tokens (max_tokens={max_tokens}) before finishing - the response was cut off mid-answer, not just non-compliant"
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
