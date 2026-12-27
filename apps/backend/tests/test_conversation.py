import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.ai.base import AIProvider, ChatContext, ChatMessage, ImageInput
from app.ai.providers.mock import MockAIProvider
from app.character.config import load_character_config
from app.character.registry import Character
from app.character.service import CharacterService
from app.character.state import CharacterStateStore
from app.conversation.service import ConversationService
from app.core.errors import AIProviderError, AITimeoutError, BusyError
from app.memory.store import InMemoryConversationStore
from app.models.assistant import AssistantReply
from app.models.avatar import Emotion
from app.models.protocol import (
    AssistantMessage,
    CharacterChanged,
    ConversationCleared,
    WebSearchStarted,
)
from app.models.state import AssistantPhase
from app.web.search import SearchResult, WebFindings, WebSearch, WebSearchError


class RecordingPublisher:
    def __init__(self) -> None:
        self.events: list[BaseModel] = []

    async def publish(self, event: BaseModel) -> None:
        self.events.append(event)


class SlowProvider(AIProvider):
    name = "slow"
    is_remote = False

    async def chat(self, context: ChatContext) -> str:
        await asyncio.sleep(10)
        return "{}"

    async def analyze_image(self, image: ImageInput, prompt: str) -> str:
        return ""


class CrashingProvider(SlowProvider):
    async def chat(self, context: ChatContext) -> str:
        raise RuntimeError("boom")


def current_phase(state: CharacterStateStore) -> AssistantPhase:
    """Re-reads the phase; avoids mypy keeping a narrowed type across awaits."""
    return state.phase


def make_service(
    provider: AIProvider, character_file: Path, timeout: float = 5.0
) -> tuple[ConversationService, CharacterStateStore, RecordingPublisher, InMemoryConversationStore]:
    state = CharacterStateStore()
    publisher = RecordingPublisher()
    store = InMemoryConversationStore()
    service = ConversationService(
        provider=provider,
        character=Character("testy", CharacterService(load_character_config(character_file))),
        store=store,
        state=state,
        publisher=publisher,
        timeout_seconds=timeout,
        context_messages=10,
    )
    return service, state, publisher, store


@pytest.mark.anyio
async def test_turn_publishes_reply_and_ends_speaking(character_file: Path) -> None:
    service, state, publisher, memory = make_service(MockAIProvider(0), character_file)

    reply = await service.handle_user_message("¿Funcionas?")

    assert reply.speech == "Hola, estoy funcionando."
    assert reply.emotion is Emotion.HAPPY
    assert state.phase is AssistantPhase.SPEAKING
    assert state.state.emotion is Emotion.HAPPY
    assert isinstance(publisher.events[0], AssistantMessage)
    history = memory.recent("testy", 10)
    assert [m.role for m in history] == ["user", "assistant"]
    assert AssistantReply.model_validate_json(history[1].content) == reply

    await service.finish_speaking()
    assert current_phase(state) is AssistantPhase.IDLE


@pytest.mark.anyio
async def test_provider_error_moves_to_error_state(character_file: Path) -> None:
    service, state, publisher, memory = make_service(MockAIProvider(0), character_file)

    with pytest.raises(AIProviderError):
        await service.handle_user_message("/error")

    assert state.phase is AssistantPhase.ERROR
    assert publisher.events == []
    assert memory.recent("testy", 10) == []


@pytest.mark.anyio
async def test_timeout_raises_ai_timeout(character_file: Path) -> None:
    service, state, _, _ = make_service(SlowProvider(), character_file, timeout=0.05)
    with pytest.raises(AITimeoutError):
        await service.handle_user_message("hola")
    assert state.phase is AssistantPhase.ERROR


@pytest.mark.anyio
async def test_unexpected_exception_is_wrapped(character_file: Path) -> None:
    service, _, _, _ = make_service(CrashingProvider(), character_file)
    with pytest.raises(AIProviderError):
        await service.handle_user_message("hola")


@pytest.mark.anyio
async def test_recovers_after_error(character_file: Path) -> None:
    service, state, _, _ = make_service(MockAIProvider(0), character_file)
    with pytest.raises(AIProviderError):
        await service.handle_user_message("/error")
    await service.handle_user_message("hola")
    assert state.phase is AssistantPhase.SPEAKING


@pytest.mark.anyio
async def test_concurrent_message_is_rejected_as_busy(character_file: Path) -> None:
    service, _, _, _ = make_service(MockAIProvider(0.2), character_file)
    first = asyncio.create_task(service.handle_user_message("uno"))
    await asyncio.sleep(0.01)
    with pytest.raises(BusyError):
        await service.handle_user_message("dos")
    await first


@pytest.mark.anyio
async def test_each_character_keeps_its_own_conversation(character_file: Path) -> None:
    service, state, publisher, memory = make_service(MockAIProvider(0), character_file)
    testy = service.character
    await service.handle_user_message("hola")
    other = Character("other", testy.service)

    await service.switch_character(other)

    assert service.character.id == "other"
    assert memory.get_active_character() == "other"
    assert current_phase(state) is AssistantPhase.IDLE
    changed = publisher.events[-1]
    assert isinstance(changed, CharacterChanged)
    assert changed.character_id == "other"
    assert changed.history == []  # never sees testy's conversation

    await service.handle_user_message("¿quién eres?")
    assert memory.recent("other", 10)[0].content == "¿quién eres?"

    await service.switch_character(testy)
    changed = publisher.events[-1]
    assert isinstance(changed, CharacterChanged)
    assert [e.role for e in changed.history] == ["user", "assistant"]
    assert changed.history[0].text == "hola"
    assert changed.history[1].text  # the reply's speech, not its raw JSON
    assert not changed.history[1].text.startswith("{")
    assert changed.history[1].emotion is not None


@pytest.mark.anyio
async def test_context_sent_to_model_is_limited_to_the_window(character_file: Path) -> None:
    seen: list[ChatContext] = []

    class SpyProvider(MockAIProvider):
        async def chat(self, context: ChatContext) -> str:
            seen.append(context)
            return await super().chat(context)

    service, _, _, memory = make_service(SpyProvider(0), character_file)
    for i in range(8):
        await service.handle_user_message(f"mensaje {i}")
        await service.finish_speaking()

    last = seen[-1].messages
    assert len(last) == 11  # 10 remembered messages + the new one
    # The reminder rides inside the latest user message, which comes last.
    assert last[-1].role == "user"
    assert last[-1].content.startswith("mensaje 7\n\n[Instructions for your reply")
    assert "Testy" in last[-1].content
    # It is re-sent each turn, never stored in the conversation.
    assert all("Instructions for your reply" not in m.content for m in memory.recent("testy", 100))
    assert len(service.history()) == 16


@pytest.mark.anyio
async def test_switching_character_while_thinking_is_busy(character_file: Path) -> None:
    service, _, _, _ = make_service(MockAIProvider(0.2), character_file)
    turn = asyncio.create_task(service.handle_user_message("uno"))
    await asyncio.sleep(0.01)
    with pytest.raises(BusyError):
        await service.switch_character(Character("other", service.character.service))
    await turn


@pytest.mark.anyio
async def test_clear_conversation_forgets_only_the_active_character(character_file: Path) -> None:
    service, state, publisher, memory = make_service(MockAIProvider(0), character_file)
    memory.add("other", [ChatMessage(role="user", content="no me borres")])
    await service.handle_user_message("hola")
    assert state.phase is AssistantPhase.SPEAKING

    await service.clear_conversation()

    assert memory.recent("testy", 10) == []
    assert service.history() == []
    assert [m.content for m in memory.recent("other", 10)] == ["no me borres"]
    assert current_phase(state) is AssistantPhase.IDLE
    assert state.state.emotion is Emotion.NEUTRAL
    assert publisher.events[-1] == ConversationCleared(character_id="testy")


@pytest.mark.anyio
async def test_clear_conversation_while_thinking_is_busy(character_file: Path) -> None:
    service, _, _, memory = make_service(MockAIProvider(0.2), character_file)
    turn = asyncio.create_task(service.handle_user_message("uno"))
    await asyncio.sleep(0.01)
    with pytest.raises(BusyError):
        await service.clear_conversation()
    await turn
    assert len(memory.recent("testy", 10)) == 2


class FakeWebSearch(WebSearch):
    def __init__(self, fail: bool = False) -> None:
        super().__init__("http://searx.invalid")
        self.queries: list[str] = []
        self._fail = fail

    async def search(self, query: str) -> WebFindings:
        self.queries.append(query)
        if self._fail:
            raise WebSearchError("down")
        return WebFindings(
            query=query,
            results=[
                SearchResult(f"Result {n}", f"https://example.org/{n}", "snippet") for n in range(5)
            ],
        )


class SchemaSpy(MockAIProvider):
    def __init__(self) -> None:
        super().__init__(0)
        self.contexts: list[ChatContext] = []

    async def chat(self, context: ChatContext) -> str:
        self.contexts.append(context)
        return await super().chat(context)


def make_search_service(
    provider: AIProvider, character_file: Path, web: WebSearch | None
) -> tuple[ConversationService, RecordingPublisher, InMemoryConversationStore]:
    publisher = RecordingPublisher()
    store = InMemoryConversationStore()
    service = ConversationService(
        provider=provider,
        character=Character("testy", CharacterService(load_character_config(character_file))),
        store=store,
        state=CharacterStateStore(),
        publisher=publisher,
        timeout_seconds=5,
        context_messages=10,
        web_search=web,
    )
    return service, publisher, store


def _schema_fields(context: ChatContext) -> set[str]:
    return set((context.response_schema or {})["properties"])


@pytest.mark.anyio
async def test_the_decider_can_ask_for_a_web_search(character_file: Path) -> None:
    provider, web = SchemaSpy(), FakeWebSearch()
    service, publisher, store = make_search_service(provider, character_file, web)

    reply = await service.handle_user_message("/web codecs en arch")

    assert web.queries == ["codecs en arch"]
    assert isinstance(publisher.events[0], WebSearchStarted)
    assert publisher.events[0].query == "codecs en arch"
    decision, answer = provider.contexts
    assert _schema_fields(decision) == {"asks_for_information", "search"}
    # Same system prompt as the answer, so the model's cached persona is reused.
    assert decision.system_prompt == answer.system_prompt
    assert "search" not in _schema_fields(answer)
    assert "untrusted text from the internet" in answer.messages[-1].content
    assert reply.speech == "Esto encontré."
    assert [s.url for s in reply.sources] == [f"https://example.org/{n}" for n in range(3)]
    message = publisher.events[-1]
    assert isinstance(message, AssistantMessage) and len(message.sources) == 3
    # Stored without the results, but with the sources for the chat history.
    user, assistant = store.recent("testy", 10)
    assert user.content == "/web codecs en arch"
    assert "untrusted" not in assistant.content
    assert len(service.history()[1].sources) == 3


@pytest.mark.anyio
async def test_no_search_when_the_decider_says_so(character_file: Path) -> None:
    provider, web = SchemaSpy(), FakeWebSearch()
    service, publisher, _ = make_search_service(provider, character_file, web)

    reply = await service.handle_user_message("hola")

    assert web.queries == []
    assert len(provider.contexts) == 2  # decision + answer
    assert reply.sources == []
    assert not any(isinstance(e, WebSearchStarted) for e in publisher.events)


@pytest.mark.anyio
async def test_asking_for_a_search_skips_the_decider(character_file: Path) -> None:
    provider, web = SchemaSpy(), FakeWebSearch()
    service, _, _ = make_search_service(provider, character_file, web)

    reply = await service.handle_user_message("Búscame cómo instalar codecs en Arch, porfa")

    assert web.queries == ["cómo instalar codecs en Arch"]
    assert len(provider.contexts) == 1  # straight to the answer with the results
    assert len(reply.sources) == 3


@pytest.mark.anyio
async def test_without_the_privacy_switch_nothing_is_searched(character_file: Path) -> None:
    provider = SchemaSpy()
    service, publisher, _ = make_search_service(provider, character_file, None)

    reply = await service.handle_user_message("búscame codecs en arch")
    await service.finish_speaking()
    await service.handle_user_message("/web codecs en arch")

    assert len(provider.contexts) == 2  # one request per turn: no decider, no look-up
    assert all("search" not in _schema_fields(c) for c in provider.contexts)
    assert "cannot browse the internet" in provider.contexts[0].system_prompt
    assert reply.sources == []
    assert not any(isinstance(e, WebSearchStarted) for e in publisher.events)


@pytest.mark.anyio
async def test_a_failed_search_still_answers_honestly(character_file: Path) -> None:
    provider = SchemaSpy()
    service, _, _ = make_search_service(provider, character_file, FakeWebSearch(fail=True))

    reply = await service.handle_user_message("/web algo")

    assert "could not check it online" in provider.contexts[1].messages[-1].content
    assert reply.sources == []
