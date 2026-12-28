"""Context budget, history fitting and long-term memory driven by real context pressure."""

import asyncio
import itertools
import json
import math
from pathlib import Path

import pytest

from app.ai.base import AIProvider, ChatContext, ChatMessage, ChatResult, ImageInput
from app.ai.providers.mock import MockAIProvider
from app.character.config import load_character_config
from app.character.registry import Character
from app.character.service import CharacterService
from app.character.state import CharacterStateStore
from app.conversation.context import (
    DEFAULT_CHARS_PER_TOKEN,
    MAX_CHARS_PER_TOKEN,
    MEMORY_FLOOR_TOKENS,
    MESSAGE_OVERHEAD_TOKENS,
    MIN_HISTORY_MESSAGES,
    REPLY_TOKEN_RESERVE,
    TokenEstimator,
    fit_history,
    for_prompt,
    memory_budget,
    render_recap,
)
from app.conversation.service import MEMORY_REPLY_RESERVE, ConversationService
from app.core.errors import AIProviderError
from app.memory.long_term import MEMORY_UPDATE_SCHEMA, MemoryConsolidator, render_memory
from app.memory.store import (
    InMemoryConversationStore,
    LongTermMemory,
    SqliteConversationStore,
    StoredMessage,
)
from app.models.protocol import MemoryState
from app.web.search import SearchResult, WebFindings, WebSearch

PERSONAS = [2300, 5600]
WINDOWS = [8192, 12288, 16384]


class Publisher:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def publish(self, event: object) -> None:
        self.events.append(event)


class ContextProvider(AIProvider):
    """Mock replies plus memory updates, with a fixed window. Checks every request it gets
    against the window with an independent (uncalibrated) estimate."""

    name = "fake"
    is_remote = False

    def __init__(self, window: int | None, report_chars_per_token: float | None = None) -> None:
        self.window = window
        self.report_chars_per_token = report_chars_per_token
        self.chats: list[ChatContext] = []
        self.memory_requests: list[ChatContext] = []
        self.memory_delay = 0.0
        self.memory_failures = 0  # the next N memory updates fail
        self.memory_in_flight = 0
        self.max_memory_in_flight = 0
        self.oversized: list[int] = []
        self.on_memory_request: list[object] = []
        # Long-term memory as it was when each reply was requested (set `store` to record).
        self.store: InMemoryConversationStore | None = None
        self.covered_at_request: list[int] = []
        self._mock = MockAIProvider(0)

    @property
    def context_window(self) -> int | None:
        return self.window

    async def chat(self, context: ChatContext) -> str:
        return (await self.chat_with_usage(context)).text

    async def chat_with_usage(self, context: ChatContext) -> ChatResult:
        size = _prompt_tokens(context)
        if context.response_schema == MEMORY_UPDATE_SCHEMA:
            self.memory_requests.append(context)
            if self.window is not None and size + MEMORY_REPLY_RESERVE > self.window:
                self.oversized.append(size)
            self.memory_in_flight += 1
            self.max_memory_in_flight = max(self.max_memory_in_flight, self.memory_in_flight)
            try:
                await asyncio.sleep(self.memory_delay)
                for hook in self.on_memory_request:
                    hook()  # type: ignore[operator]
                if self.memory_failures > 0:
                    self.memory_failures -= 1
                    raise AIProviderError("memory model down")
                excerpt = context.messages[0].content.split("NEW CONVERSATION EXCERPT:\n")[1]
                facts = [f"Dato {len(self.memory_requests)}: {excerpt[:60]}"]
                return ChatResult(text=json.dumps({"facts": facts, "summary": "Resumen."}))
            finally:
                self.memory_in_flight -= 1
        self.chats.append(context)
        if self.store is not None:
            self.covered_at_request.append(self.store.get_long_term("testy").covered_until)
        if self.window is not None and size + REPLY_TOKEN_RESERVE > self.window:
            self.oversized.append(size)
        text = await self._mock.chat(context)
        reported = None
        if self.report_chars_per_token is not None:
            chars = len(context.system_prompt) + sum(len(m.content) for m in context.messages)
            reported = math.ceil(chars / self.report_chars_per_token) + 5 * (
                1 + len(context.messages)
            )
            if self.window is not None:
                reported = min(reported, self.window)
        return ChatResult(text=text, prompt_tokens=reported)

    async def analyze_image(self, image: ImageInput, prompt: str) -> str:
        return ""


def _prompt_tokens(context: ChatContext) -> int:
    estimator = TokenEstimator()
    return estimator.count(context.system_prompt) + sum(
        estimator.count(m.content) for m in context.messages
    )


def make_character(
    tmp_path: Path, persona_tokens: int, memory_tokens: int | None = None
) -> Character:
    """A character whose hand-written persona is about `persona_tokens` long."""
    folder = tmp_path / f"persona{persona_tokens}"
    folder.mkdir(exist_ok=True)
    sentence = "Soy Testy, hablo con calma y recuerdo lo que me cuentas. "
    chars = int((persona_tokens - MESSAGE_OVERHEAD_TOKENS) * DEFAULT_CHARS_PER_TOKEN)
    (folder / "prompt.md").write_text((sentence * (chars // len(sentence) + 1))[:chars])
    memory = f"memory:\n  max_tokens: {memory_tokens}\n" if memory_tokens else ""
    (folder / "character.yaml").write_text(
        "character:\n  name: Testy\n  language: es\n  prompt_file: prompt.md\n" + memory,
        encoding="utf-8",
    )
    return Character("testy", CharacterService(load_character_config(folder / "character.yaml")))


def make_service(
    provider: ContextProvider,
    character: Character,
    store: InMemoryConversationStore | SqliteConversationStore | None = None,
    web_search: WebSearch | None = None,
    memory_batch: int = 6,
    publisher: Publisher | None = None,
) -> ConversationService:
    return ConversationService(
        provider=provider,
        character=character,
        store=store or InMemoryConversationStore(),
        state=CharacterStateStore(),
        publisher=publisher or Publisher(),
        timeout_seconds=5,
        context_messages=30,
        consolidator=MemoryConsolidator(provider, timeout_seconds=5),
        memory_batch=memory_batch,
        web_search=web_search,
    )


async def say(service: ConversationService, text: str) -> None:
    await service.handle_user_message(text)
    await service.finish_speaking()
    if service._consolidation is not None:
        await service._consolidation


def user_text(i: int) -> str:
    return f"mensaje {i}: te cuento algo de mi día, " + "detalles y más detalles " * 12


def stored(messages: list[ChatMessage]) -> list[StoredMessage]:
    return [StoredMessage(i + 1, m) for i, m in enumerate(messages)]


def reply(speech: str, content: str = "") -> ChatMessage:
    data: dict[str, object] = {"speech": speech, "content": content, "emotion": "happy"}
    data |= {"gesture": "nod", "sources": [{"title": "t", "url": "https://example.org"}]}
    return ChatMessage(role="assistant", content=json.dumps(data))


# --- Estimator ------------------------------------------------------------------------------


def test_estimates_are_marked_until_a_real_count_calibrates_them() -> None:
    estimator = TokenEstimator()
    assert estimator.count("") == 0
    assert estimator.count("x" * 35) == 10 + MESSAGE_OVERHEAD_TOKENS
    assert not estimator.calibrated

    # The model read 4000 characters in 2 messages as 1008 tokens: ~4 chars per token.
    estimator.calibrate(chars=4000, messages=2, prompt_tokens=1008)
    assert estimator.calibrated
    assert estimator.chars_per_token == pytest.approx(4.0 * 0.95)

    estimator.calibrate(chars=10, messages=1, prompt_tokens=1)  # nonsense reading: ignored
    estimator.calibrate(chars=100_000, messages=1, prompt_tokens=100)  # absurd: clamped
    assert estimator.chars_per_token <= MAX_CHARS_PER_TOKEN


# --- History fitting --------------------------------------------------------------------------


def test_fit_says_which_messages_are_sent_compressed_or_left_out() -> None:
    history = stored(
        [
            ChatMessage(role="user", content="hola " * 100),
            reply("respuesta vieja", "paso " * 200),
            ChatMessage(role="user", content="¿y entonces?"),
            reply("respuesta nueva", "detalle " * 20),
        ]
    )
    everything = fit_history(history, None, TokenEstimator())
    assert everything.excluded == []
    assert everything.included == [1, 3, 4]  # the latest reply goes whole
    assert everything.compressed == [2]  # older help text is clipped

    tight = fit_history(history, 120, TokenEstimator())
    assert tight.excluded == [1]
    assert tight.first_sent_id == 2
    assert tight.tokens <= 120


def test_older_replies_are_slimmed_for_the_model() -> None:
    message = reply("Hola.", "paso " * 100)
    full = json.loads(for_prompt(message, True).content)
    old = json.loads(for_prompt(message, False).content)
    bare = json.loads(for_prompt(message, False, content_chars=0).content)
    assert full["content"] == "paso " * 100 and "sources" not in full and "gesture" not in full
    assert old["speech"] == "Hola." and old["emotion"] == "happy"
    assert len(old["content"]) <= 201 and old["content"].endswith("…")
    assert "content" not in bare
    user = ChatMessage(role="user", content="{no es json")
    assert for_prompt(user, False) is user


def test_when_help_texts_do_not_fit_only_what_was_said_is_kept() -> None:
    messages: list[ChatMessage] = []
    for i in range(10):
        messages += [ChatMessage(role="user", content=f"pregunta {i}"), reply(f"r{i}", "x" * 3000)]
    fit = fit_history(stored(messages), 200, TokenEstimator())
    assert len(fit.messages) >= MIN_HISTORY_MESSAGES
    assert fit.messages[-1].content == '{"speech": "r9", "emotion": "happy"}'
    assert fit.messages[-2].content == "pregunta 9"


# --- Memory budget ------------------------------------------------------------------------------


@pytest.mark.parametrize("persona", PERSONAS)
@pytest.mark.parametrize("window", WINDOWS)
def test_memory_budget_adapts_to_window_and_persona(persona: int, window: int) -> None:
    budget = memory_budget(window, persona, turn=300, reserve=REPLY_TOKEN_RESERVE, ceiling=1000)
    assert MEMORY_FLOOR_TOKENS <= budget <= 1000
    # Never so much that the latest conversation has no room left next to it.
    assert persona + budget + 300 + REPLY_TOKEN_RESERVE + 600 <= window
    bigger = memory_budget(window * 2, persona, 300, REPLY_TOKEN_RESERVE, 1000)
    assert bigger >= budget
    assert memory_budget(None, persona, 300, REPLY_TOKEN_RESERVE, 1000) == 1000


@pytest.mark.parametrize("budget", [MEMORY_FLOOR_TOKENS, 400, 1000])
def test_a_grown_memory_is_shown_within_its_budget(budget: int) -> None:
    memory = LongTermMemory(
        [f"Hecho número {i} sobre el usuario, bastante largo " * 3 for i in range(40)],
        "Primera parte. " * 80 + "Lo último que pasó fue la mudanza.",
        covered_until=500,
    )
    estimator = TokenEstimator()
    text = render_memory(memory, budget, estimator.count)
    assert estimator.count(text) <= budget
    assert "Hecho número 0 " in text  # the most important (first) facts survive
    if budget == 1000:
        assert "Lo último que pasó fue la mudanza." in text  # the summary keeps its end


def test_recap_keeps_the_newest_lines_and_who_said_them() -> None:
    lines = [("user", f"dato {i} " * 10) for i in range(30)] + [("assistant", "te creo")]
    estimator = TokenEstimator()
    recap = render_recap(lines, "Mimi", 150, estimator)
    assert estimator.count(recap) <= 150 + MESSAGE_OVERHEAD_TOKENS
    assert recap.endswith("- You (Mimi): te creo")
    assert "dato 29" in recap and "dato 0 " not in recap
    assert render_recap(lines, "Mimi", 10, estimator) == ""


# --- Whole conversations ------------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("persona", PERSONAS)
@pytest.mark.parametrize("window", WINDOWS)
async def test_long_conversations_fit_and_leave_no_unremembered_gap(
    tmp_path: Path, persona: int, window: int
) -> None:
    provider = ContextProvider(window)
    store = InMemoryConversationStore()
    provider.store = store
    service = make_service(provider, make_character(tmp_path, persona), store)
    gaps: list[int] = []
    for i in range(40):
        stored_before = len(store.recent("testy", 1000))
        await say(service, user_text(i))
        fit = service.last_fit
        assert fit is not None
        covered = provider.covered_at_request[-1]  # memory when this prompt was built
        # Ids run 1, 2, 3... here: the ones above `stored_before` are this turn's own pair.
        gap = [
            m
            for m in store.between("testy", covered, fit.first_sent_id, limit=1000)
            if m.id <= stored_before
        ]
        gaps.append(len(gap))
        if gap:  # what is neither sent nor remembered yet is recapped, newest first
            assert provider.chats[-1].system_prompt.count("JUST BEFORE THE MESSAGES BELOW") == 1
            last_user = next(m for m in reversed(gap) if m.message.role == "user")
            assert last_user.message.content[:40] in provider.chats[-1].system_prompt

    assert provider.oversized == []  # no request ever overflowed the window
    budget = service.last_budget
    assert budget is not None and budget.free is not None and budget.free >= 0
    assert budget.estimated  # the fake reports no real counts
    memory = store.get_long_term("testy")
    assert memory.covered_until > 0 and memory.facts
    # Memory updates keep up with what leaves the prompt: the gap stays small.
    assert max(gaps) <= 12
    history = provider.chats[-1].messages[:-1]
    assert len(history) >= 2 and history[-1].role == "assistant"
    # Roles still alternate and the stored conversation is untouched.
    assert all(a.role != b.role for a, b in itertools.pairwise(history))
    assert len(store.recent("testy", 1000)) == 80
    assert provider.chats[-1].system_prompt.startswith("Soy Testy")  # persona stays first


@pytest.mark.anyio
async def test_memory_is_folded_before_messages_leave_the_prompt(tmp_path: Path) -> None:
    """With room to spare, memory waits; under pressure, it is updated in time."""
    roomy = ContextProvider(16384)
    service = make_service(roomy, make_character(tmp_path, 2300))
    for i in range(8):
        await say(service, user_text(i))
    assert roomy.memory_requests == []  # everything still fits: nothing to fold

    tight = ContextProvider(8192)
    service = make_service(tight, make_character(tmp_path, 5600))
    for i in range(8):
        await say(service, user_text(i))
    assert tight.memory_requests  # driven by tokens, long before 30 messages


@pytest.mark.anyio
async def test_a_character_can_cap_its_own_memory(tmp_path: Path) -> None:
    provider = ContextProvider(16384)
    store = InMemoryConversationStore()
    store.save_long_term("testy", LongTermMemory(["Hecho " * 30] * 40, "Resumen " * 200, 0))
    service = make_service(provider, make_character(tmp_path, 2300, memory_tokens=300), store)
    await say(service, "hola")
    assert service.last_budget is not None
    assert 0 < service.last_budget.memory <= 300


@pytest.mark.anyio
async def test_real_counts_calibrate_the_estimate(tmp_path: Path) -> None:
    provider = ContextProvider(8192, report_chars_per_token=3.9)
    service = make_service(provider, make_character(tmp_path, 2300))
    await say(service, "hola")
    first = service.last_budget
    await say(service, "¿cómo estás?")
    second = service.last_budget
    assert first is not None and first.estimated
    assert second is not None and not second.estimated
    assert 3.5 < second.chars_per_token < 3.9


@pytest.mark.anyio
async def test_a_count_at_the_window_limit_is_not_used_to_calibrate(tmp_path: Path) -> None:
    # Reports more tokens than fit: Ollama would have cut the prompt.
    provider = ContextProvider(8192, report_chars_per_token=0.5)
    service = make_service(provider, make_character(tmp_path, 2300))
    await say(service, "hola")
    await say(service, "otra vez")
    assert service.last_budget is not None and service.last_budget.estimated


# --- Web search ---------------------------------------------------------------------------------


class FakeWeb(WebSearch):
    def __init__(self) -> None:
        super().__init__("http://127.0.0.1:1")

    async def search(self, query: str) -> WebFindings:
        results = [
            SearchResult(title=f"Resultado {i}", url=f"https://example.org/{i}", snippet="s " * 140)
            for i in range(5)
        ]
        return WebFindings(query, results, {results[0].url: "texto " * 200})


@pytest.mark.anyio
@pytest.mark.parametrize("window", WINDOWS)
async def test_web_results_are_counted_and_history_makes_room(tmp_path: Path, window: int) -> None:
    provider = ContextProvider(window)
    web = FakeWeb()
    service = make_service(provider, make_character(tmp_path, 2300), web_search=web)
    for i in range(16):
        await say(service, user_text(i) * 3)
    plain, plain_fit = service.last_budget, service.last_fit
    await say(service, "búscame el clima de mañana")
    searched, searched_fit = service.last_budget, service.last_fit
    assert plain is not None and searched is not None
    assert plain_fit is not None and searched_fit is not None
    assert plain.web == 0 and searched.web > 500
    assert searched.free is not None and searched.free >= 0
    assert len(searched_fit.messages) >= 2  # still sees the latest exchange
    if window == 8192:  # only this window is under pressure here
        assert plain_fit.excluded
        assert len(searched_fit.excluded) > len(plain_fit.excluded)
    else:
        assert searched_fit.excluded == []
    assert provider.oversized == []
    await web.aclose()


@pytest.mark.anyio
async def test_a_prompt_that_cannot_fit_is_reported(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    web = FakeWeb()
    service = make_service(provider, make_character(tmp_path, 5600), web_search=web)
    await say(service, "búscame " + "algo muy largo " * 150)
    budget = service.last_budget
    assert budget is not None and budget.free is not None and budget.free < 0
    assert budget.history == 0
    await web.aclose()


# --- Failures and concurrency -------------------------------------------------------------------


@pytest.mark.anyio
async def test_failed_memory_updates_lose_nothing_and_back_off(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    provider.memory_failures = 1
    store = SqliteConversationStore(tmp_path / "memory.sqlite3")
    service = make_service(provider, make_character(tmp_path, 5600), store)
    turns = 0
    while not provider.memory_requests:
        await say(service, user_text(turns))
        turns += 1
    assert store.get_long_term("testy").covered_until == 0  # nothing marked as remembered
    assert [r.status for r in store.consolidation_log("testy", 10)] == ["failed"]

    await say(service, user_text(turns))
    assert len(provider.memory_requests) == 1  # waiting before retrying, not every turn

    service._memory_retry_at.clear()  # the wait is over
    await say(service, user_text(turns + 1))
    retry = provider.memory_requests[1].messages[0].content
    assert "mensaje 0:" in retry  # the failed messages were retried, from the first one
    memory = store.get_long_term("testy")
    assert memory.covered_until > 0
    assert store.consolidation_log("testy", 10)[-1].status == "done"
    first_ids = [r.first_id for r in store.consolidation_log("testy", 10) if r.status == "done"]
    assert len(first_ids) == len(set(first_ids))  # no message range folded twice
    store.close()


@pytest.mark.anyio
async def test_only_one_memory_update_runs_at_a_time(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    provider.memory_delay = 0.2
    service = make_service(provider, make_character(tmp_path, 5600), memory_batch=2)
    for i in range(12):
        await service.handle_user_message(user_text(i))
        await service.finish_speaking()
    if service._consolidation is not None:
        await service._consolidation
    assert provider.memory_requests
    assert provider.max_memory_in_flight == 1


@pytest.mark.anyio
async def test_an_update_based_on_an_old_memory_is_discarded(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    provider.memory_delay = 0.05
    store = InMemoryConversationStore()
    service = make_service(provider, make_character(tmp_path, 5600), store)
    external = LongTermMemory(["Escrito por otro proceso."], "", 10_000)
    provider.on_memory_request.append(lambda: store.save_long_term("testy", external))
    i = 0
    while not provider.memory_requests:
        await say(service, user_text(i))
        i += 1
    assert store.get_long_term("testy") == external  # not overwritten by the stale update
    assert store.consolidation_log("testy", 5)[-1].status == "stale"


@pytest.mark.anyio
async def test_a_long_backlog_is_folded_in_requests_that_fit(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    store = InMemoryConversationStore()
    for i in range(60):
        store.add(
            "testy",
            [
                ChatMessage(role="user", content=f"antiguo {i} " + "palabra " * 200),
                reply(f"vale {i}"),
            ],
        )
    service = make_service(provider, make_character(tmp_path, 2300), store)
    await say(service, "hola de nuevo")
    while service._consolidation is not None and not service._consolidation.done():
        await service._consolidation
    assert len(provider.memory_requests) > 1  # split into several updates...
    assert provider.oversized == []  # ...each one fitting the window
    covered = store.get_long_term("testy").covered_until
    assert covered >= 100  # and the whole backlog that left the prompt was folded


@pytest.mark.anyio
async def test_the_user_can_correct_what_the_character_remembers(tmp_path: Path) -> None:
    store = InMemoryConversationStore()
    publisher = Publisher()
    service = make_service(
        ContextProvider(8192), make_character(tmp_path, 2300), store, None, 6, publisher
    )
    store.save_long_term("testy", LongTermMemory(["Se llama Jame", "Odia el café"], "Hola.", 7))

    state = service.memory_state()
    assert (state.facts, state.summary, state.enabled) == (
        ["Se llama Jame", "Odia el café"],
        "Hola.",
        True,
    )

    await service.edit_memory(
        ["  Se llama Jaime ", "", "Se llama Jaime", "Tiene un perro"], " Hola. "
    )
    saved = store.get_long_term("testy")
    assert saved.facts == ["Se llama Jaime", "Tiene un perro"]  # trimmed, no blanks or repeats
    assert saved.summary == "Hola."
    assert saved.covered_until == 7  # which messages are folded in does not change
    assert publisher.events[-1] == MemoryState(
        character_id="testy", facts=saved.facts, summary="Hola.", enabled=True
    )
    assert "Se llama Jaime" in service._system_prompt(
        service.character
    )  # the next reply already uses it


@pytest.mark.anyio
async def test_an_edit_wins_over_a_memory_update_in_flight(tmp_path: Path) -> None:
    provider = ContextProvider(8192)
    provider.memory_delay = 0.05
    store = InMemoryConversationStore()
    publisher = Publisher()
    service = make_service(provider, make_character(tmp_path, 5600), store, None, 6, publisher)
    i = 0
    while service._consolidation is None:
        await service.handle_user_message(user_text(i))
        await service.finish_speaking()
        i += 1
    await service.edit_memory(["Se llama Jaime"], "")
    await service._consolidation

    # The update started from the old memory: dropped, so the edit survives...
    assert store.get_long_term("testy").facts == ["Se llama Jaime"]
    assert store.get_long_term("testy").covered_until == 0
    # ...and its messages are folded in later, on top of the edited memory.
    provider.memory_delay = 0
    await say(service, user_text(i))
    memory = store.get_long_term("testy")
    assert memory.covered_until > 0
    assert "Se llama Jaime" in provider.memory_requests[-1].messages[0].content
    # The open panel is told about the automatic update too.
    assert any(isinstance(e, MemoryState) and e.facts == memory.facts for e in publisher.events)
