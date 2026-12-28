"""Optional cloud models: off by default, never sent anything unless chosen."""

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from app.ai.base import ChatContext, ChatMessage
from app.ai.factory import create_ai_provider
from app.ai.providers.anthropic_provider import AnthropicProvider, strict_schema
from app.ai.providers.hybrid import HybridProvider
from app.ai.providers.mock import MockAIProvider
from app.ai.providers.ollama_provider import OllamaProvider
from app.config.settings import AIProviderName, Settings
from app.core.errors import AIProviderError
from app.models.assistant import reply_schema

Handler = Callable[[httpx2.Request], httpx2.Response]

CONTEXT = ChatContext(
    system_prompt="Eres Akari.",
    messages=[
        ChatMessage(role="assistant", content='{"speech": "¡Volviste!"}'),
        ChatMessage(role="user", content="hola"),
    ],
    response_schema=reply_schema(),
)


def message(text: str, stop: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-6",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "x"},
            {"type": "text", "text": text},
        ],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 900,
        },
    }


def make_cloud(handler: Handler, model: str = "claude-sonnet-5-6") -> AnthropicProvider:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(
        api_key=None,
        models=[model, "claude-haiku-5-5"],
        timeout_seconds=5,
        client=client,
    )


@pytest.mark.anyio
async def test_cloud_request_is_cached_structured_and_starts_with_the_user() -> None:
    captured: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.append(request)
        return httpx2.Response(200, json=message('{"speech": "¡Hola!"}'))

    provider = make_cloud(handler)
    result = await provider.chat_with_usage(CONTEXT)

    assert result.text == '{"speech": "¡Hola!"}'
    assert result.prompt_tokens == 1000  # cached tokens are still part of the prompt
    body = json.loads(captured[0].content)
    assert body["model"] == "claude-sonnet-5-6"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in captured[0].headers["anthropic-beta"]
    # An initiative greeting comes first in the history; the API needs a user turn first.
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert "temperature" not in body


@pytest.mark.anyio
async def test_haiku_is_sent_without_fallbacks() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=message('{"speech": "ok"}'))

    provider = make_cloud(handler)
    await provider.set_model("claude-haiku-5-5")
    await provider.chat(CONTEXT)
    assert "fallbacks" not in bodies[0]


@pytest.mark.anyio
async def test_schema_failure_is_retried_and_refusal_reported() -> None:
    replies = [message("", "schema_enforcement_failed"), message('{"speech": "ok"}')]
    provider = make_cloud(lambda _: httpx2.Response(200, json=replies.pop(0)))
    assert await provider.chat(CONTEXT) == '{"speech": "ok"}'

    refusing = make_cloud(lambda _: httpx2.Response(200, json=message("", "refusal")))
    with pytest.raises(AIProviderError, match="declined"):
        await refusing.chat(CONTEXT)


@pytest.mark.anyio
async def test_bad_key_is_a_clear_error_without_the_key() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            401, json={"type": "error", "error": {"type": "authentication_error", "message": "x"}}
        )

    with pytest.raises(AIProviderError, match="ANTHROPIC_API_KEY") as error:
        await make_cloud(handler).chat(CONTEXT)
    assert "test-key" not in error.value.message


def test_schema_is_closed_and_free_of_unsupported_limits() -> None:
    schema = strict_schema(reply_schema())
    assert schema["additionalProperties"] is False
    speech = schema["properties"]["speech"]
    assert "minLength" not in speech
    intensity = schema["properties"]["emotion_intensity"]
    assert "minimum" not in intensity and "maximum" not in intensity
    # The original stays intact: the response parser still validates the limits.
    assert reply_schema()["properties"]["speech"]["minLength"] == 1


class Local(MockAIProvider):
    def __init__(self) -> None:
        super().__init__(0)
        self._model = "qwen3:14b"
        self.unloaded: list[str] = []

    @property
    def model(self) -> str:
        return self._model

    async def list_models(self) -> list[str]:
        return ["qwen3:14b"]

    async def set_model(self, model: str) -> None:
        self._model = model

    async def unload(self, model: str) -> None:
        self.unloaded.append(model)


@pytest.mark.anyio
async def test_hybrid_routes_to_the_selected_side_only() -> None:
    sent: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content)["model"])
        return httpx2.Response(200, json=message('{"speech": "nube"}'))

    local = Local()
    hybrid = HybridProvider(local, make_cloud(handler))
    assert (hybrid.name, hybrid.is_remote, hybrid.model) == ("mock", False, "qwen3:14b")
    assert await hybrid.list_models() == ["qwen3:14b", "claude-sonnet-5-6", "claude-haiku-5-5"]

    await hybrid.chat(CONTEXT)
    assert sent == []  # local by default: nothing leaves the PC

    await hybrid.set_model("claude-sonnet-5-6")
    await hybrid.unload("qwen3:14b")  # frees the VRAM of the local model
    assert (hybrid.name, hybrid.is_remote) == ("anthropic", True)
    assert await hybrid.chat(CONTEXT) == '{"speech": "nube"}'
    assert sent == ["claude-sonnet-5-6"]
    assert local.unloaded == ["qwen3:14b"]

    await hybrid.set_model("qwen3:14b")
    assert (hybrid.is_remote, hybrid.model) == (False, "qwen3:14b")


def ollama_settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        ai_provider=AIProviderName.OLLAMA,
        ollama_model="qwen3:14b",
        **overrides,
    )


def test_cloud_is_off_by_default() -> None:
    settings = ollama_settings()
    assert settings.privacy.cloud_ai_enabled is False
    assert isinstance(create_ai_provider(settings), OllamaProvider)


def test_cloud_switch_adds_the_claude_models() -> None:
    provider = create_ai_provider(
        ollama_settings(
            privacy_cloud_ai_enabled=True,
            anthropic_api_key=SecretStr("k"),
            anthropic_models="claude-sonnet-5-6, claude-haiku-5-5",
        )
    )
    assert isinstance(provider, HybridProvider)
    assert provider.is_remote is False  # still local until a Claude model is picked
