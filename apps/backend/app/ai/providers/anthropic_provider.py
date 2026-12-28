"""Claude models through the Anthropic API (optional, off by default).

Only used when PRIVACY_CLOUD_AI_ENABLED=true: every message of the conversation, the
character's prompt and the long-term memory are then sent to Anthropic's servers.
"""

import base64
import copy
from typing import Any

import anthropic
from pydantic import SecretStr

from app.ai.base import AIProvider, ChatContext, ChatResult, ImageInput
from app.core.errors import AIProviderError, AITimeoutError
from app.core.logging import get_logger

log = get_logger("ai")

# Replies are short JSON, but thinking also counts toward the limit; the memory update
# (facts + summary) is the longest output.
MAX_OUTPUT_TOKENS = 8000
# A schema the model failed to follow is sometimes followed on a second try.
SCHEMA_RETRIES = 1
# Server-side fallback on refusals (Anthropic picks the substitute model per category).
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Haiku has no server-side fallback.
NO_FALLBACK_PREFIXES = ("claude-haiku",)
# Keywords the API's structured outputs do not accept; the response parser validates
# them on our side anyway.
UNSUPPORTED_SCHEMA_KEYS = {"minimum", "maximum", "multipleOf", "minLength", "maxLength"}
# The API needs the conversation to start with the user; initiative greetings do not.
CONTINUATION_NOTE = "(The conversation continues.)"


class AnthropicProvider(AIProvider):
    name = "anthropic"
    is_remote = True

    def __init__(
        self,
        api_key: SecretStr | None,
        models: list[str],
        timeout_seconds: float,
        effort: str = "low",
        context_tokens: int = 32768,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        if not models:
            raise ValueError("At least one Claude model is required")
        self._models = models
        self._model = models[0]
        self._effort = effort
        self._context_tokens = context_tokens
        # Without a key in .env the SDK uses ANTHROPIC_API_KEY or an `ant auth login`
        # profile from the environment.
        self._client = client or anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value() if api_key else None,
            timeout=timeout_seconds,
            max_retries=1,
        )

    @property
    def context_window(self) -> int:
        # The models read far more; this caps what each turn sends (and costs).
        return self._context_tokens

    @property
    def model(self) -> str:
        return self._model

    async def list_models(self) -> list[str]:
        return list(self._models)

    async def set_model(self, model: str) -> None:
        if model not in self._models:
            raise AIProviderError(f"Unknown Claude model: {model}")
        self._model = model
        log.info("Model selected", extra={"fields": {"model": model}})

    async def chat(self, context: ChatContext) -> str:
        return (await self.chat_with_usage(context)).text

    async def chat_with_usage(self, context: ChatContext) -> ChatResult:
        messages = _messages(context)
        output_config: dict[str, Any] = {"effort": self._effort}
        if context.response_schema is not None:
            output_config["format"] = {
                "type": "json_schema",
                "schema": strict_schema(context.response_schema),
            }
        # The persona leads the system prompt and barely changes: cache it.
        system = [
            {
                "type": "text",
                "text": context.system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ]
        for attempt in range(1 + SCHEMA_RETRIES):
            response = await self._create(
                system=system, messages=messages, output_config=output_config
            )
            stop = response.stop_reason
            if stop == "schema_enforcement_failed":
                log.warning("Claude broke the reply schema", extra={"fields": {"try": attempt}})
                continue
            if stop == "refusal":
                raise AIProviderError("Claude declined to answer this message")
            if stop == "max_tokens":
                raise AIProviderError("Claude's reply was cut off (too long)")
            text = _last_text(response.content)
            if not text.strip():
                raise AIProviderError("Claude returned an empty reply")
            usage = response.usage
            prompt_tokens = (
                usage.input_tokens
                + (usage.cache_creation_input_tokens or 0)
                + (usage.cache_read_input_tokens or 0)
            )
            return ChatResult(text=text, prompt_tokens=prompt_tokens)
        raise AIProviderError("Claude could not follow the reply format")

    async def analyze_image(self, image: ImageInput, prompt: str) -> str:
        content = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.mime_type,
                    "data": base64.standard_b64encode(image.data).decode("ascii"),
                },
            },
            {"type": "text", "text": prompt},
        ]
        response = await self._create(
            system=None,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": self._effort},
        )
        if response.stop_reason == "refusal":
            raise AIProviderError("Claude declined to describe the image")
        return _last_text(response.content)

    async def aclose(self) -> None:
        await self._client.close()

    async def _create(
        self,
        system: list[dict[str, Any]] | None,
        messages: list[dict[str, Any]],
        output_config: dict[str, Any],
    ) -> Any:
        params: dict[str, Any] = {
            "model": self._model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "messages": messages,
            "output_config": output_config,
        }
        if system is not None:
            params["system"] = system
        try:
            if self._model.startswith(NO_FALLBACK_PREFIXES):
                return await self._client.messages.create(**params)
            return await self._client.beta.messages.create(
                **params, betas=[FALLBACK_BETA], fallbacks="default"
            )
        except anthropic.APITimeoutError as exc:
            raise AITimeoutError("Claude took too long to answer") from exc
        except anthropic.APIConnectionError as exc:
            raise AIProviderError("Cannot reach the Claude API. Is there internet?") from exc
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise AIProviderError(
                "Claude rejected the credentials: check ANTHROPIC_API_KEY in .env"
            ) from exc
        except anthropic.NotFoundError as exc:
            raise AIProviderError(f"Claude model not found: {self._model}") from exc
        except anthropic.RateLimitError as exc:
            raise AIProviderError("Claude rate limit reached; try again in a moment") from exc
        except anthropic.APIStatusError as exc:
            raise AIProviderError(f"Claude API error {exc.status_code}") from exc
        except anthropic.AnthropicError as exc:
            # e.g. no credentials at all: raised before any request is sent.
            raise AIProviderError(
                "Claude is not configured: set ANTHROPIC_API_KEY in .env"
            ) from exc


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The app's JSON schemas, adapted to the API: closed objects, no numeric/length limits."""
    result = copy.deepcopy(schema)
    _close(result)
    return result


def _close(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _close(item)
        return
    if not isinstance(node, dict):
        return
    for key in UNSUPPORTED_SCHEMA_KEYS:
        node.pop(key, None)
    if node.get("type") == "object" or "properties" in node:
        node["additionalProperties"] = False
    for key, value in node.items():
        if key in {"properties", "$defs"} and isinstance(value, dict):
            for child in value.values():  # keys here are names, not schema keywords
                _close(child)
        else:
            _close(value)


def _messages(context: ChatContext) -> list[dict[str, Any]]:
    messages = [{"role": m.role, "content": m.content} for m in context.messages]
    if messages and messages[0]["role"] != "user":
        messages.insert(0, {"role": "user", "content": CONTINUATION_NOTE})
    return messages


def _last_text(content: Any) -> str:
    """Structured replies are in the last text block (thinking blocks come first)."""
    for block in reversed(content or []):
        if getattr(block, "type", None) == "text":
            return str(block.text)
    return ""
