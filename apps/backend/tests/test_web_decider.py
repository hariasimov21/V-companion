import pytest

from app.ai.base import AIProvider, ChatContext, ImageInput
from app.core.errors import AIProviderError
from app.web.decider import SearchDecider


class Scripted(AIProvider):
    name = "scripted"
    is_remote = False

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.contexts: list[ChatContext] = []

    async def chat(self, context: ChatContext) -> str:
        self.contexts.append(context)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def analyze_image(self, image: ImageInput, prompt: str) -> str:
        return ""


@pytest.mark.anyio
async def test_returns_the_query_with_recent_context() -> None:
    provider = Scripted('{"search": "  latest   java version "}')
    query = await SearchDecider(provider).decide(
        "sí, búscalo", [("user", "¿última versión de Java?"), ("assistant", "¿La busco?")]
    )
    assert query == "latest java version"
    message = provider.contexts[0].messages[-1].content
    assert "Assistant: ¿La busco?" in message and "Latest message: sí, búscalo" in message


@pytest.mark.anyio
async def test_shares_the_characters_system_prompt_when_given() -> None:
    provider = Scripted('{"search": ""}')
    assert await SearchDecider(provider).decide("hola", [], system_prompt="PERSONA") == ""
    context = provider.contexts[0]
    assert context.system_prompt == "PERSONA"
    assert context.messages[-1].content.startswith("[Task from the app")


@pytest.mark.anyio
@pytest.mark.parametrize("reply", ["not json", '{"search": 3}', AIProviderError("down")])
async def test_any_failure_means_no_search(reply: str | Exception) -> None:
    assert await SearchDecider(Scripted(reply)).decide("x", []) == ""
