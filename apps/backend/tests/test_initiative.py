import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.ai.base import ChatContext, ChatMessage
from app.ai.providers.mock import MockAIProvider
from app.behavior.policy import (
    MAX_PER_DAY,
    InitiativeKind,
    InitiativeLog,
    Moment,
    choose_initiative,
)
from app.behavior.service import InitiativeService
from app.character.config import load_character_config
from app.character.registry import Character
from app.character.service import CharacterService
from app.character.state import CharacterStateStore
from app.conversation.service import ConversationService
from app.core.errors import AIProviderError
from app.memory.store import InMemoryConversationStore, SqliteConversationStore
from app.models.protocol import AssistantMessage
from app.models.state import AssistantPhase
from tests.test_conversation import RecordingPublisher

NOON = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
NIGHT = datetime(2026, 12, 19, 2, 0, tzinfo=UTC)


def minutes(value: float) -> timedelta:
    return timedelta(minutes=value)


def moment(
    now: datetime = NOON,
    quiet: timedelta | None = timedelta(minutes=15),
    returned: bool = False,
    min_interval: timedelta = timedelta(minutes=30),
) -> Moment:
    last = None if quiet is None else now - quiet
    return Moment(now, last, last, returned, minutes(12), min_interval)


def spoke(kind: InitiativeKind, ago: timedelta, now: datetime = NOON) -> InitiativeLog:
    return InitiativeLog().record(kind, now - ago)


# --- Rules -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (moment(quiet=minutes(5)), None),
        (moment(quiet=minutes(15)), InitiativeKind.SILENCE),
        (moment(quiet=minutes(45)), None),  # too late to pick the conversation up
        (moment(quiet=None), None),  # never talked
        (moment(quiet=minutes(600), returned=True), InitiativeKind.RETURN),
        (moment(quiet=minutes(600)), None),
        (moment(now=NIGHT, quiet=minutes(5)), InitiativeKind.NIGHT),
        (moment(now=NIGHT, quiet=minutes(1)), None),
        (moment(now=NIGHT, quiet=minutes(90)), None),
    ],
)
def test_moments(when: Moment, expected: InitiativeKind | None) -> None:
    assert choose_initiative(when, InitiativeLog()) is expected


def test_stays_silent_until_answered() -> None:
    log = spoke(InitiativeKind.SILENCE, minutes(40))
    assert choose_initiative(moment(quiet=minutes(60)), log) is None
    now = moment(quiet=minutes(15))
    assert choose_initiative(now, log) is InitiativeKind.SILENCE  # the user wrote since


def test_greets_on_a_new_visit_but_never_twice_unanswered() -> None:
    back = moment(quiet=minutes(900), returned=True)
    ignored_comment = spoke(InitiativeKind.SILENCE, minutes(880))
    assert choose_initiative(back, ignored_comment) is InitiativeKind.RETURN
    ignored_greeting = spoke(InitiativeKind.RETURN, minutes(300))
    assert choose_initiative(back, ignored_greeting) is None


def test_interval_daily_cap_and_once_per_night() -> None:
    assert choose_initiative(moment(), spoke(InitiativeKind.SILENCE, minutes(29))) is None
    earlier = spoke(InitiativeKind.SILENCE, minutes(40))
    assert choose_initiative(moment(min_interval=minutes(60)), earlier) is None
    # A character cannot lower the app-wide minimum.
    recent = spoke(InitiativeKind.SILENCE, minutes(20))
    assert choose_initiative(moment(min_interval=minutes(5)), recent) is None

    log = InitiativeLog()
    for _ in range(MAX_PER_DAY):
        log = log.record(InitiativeKind.SILENCE, NOON - minutes(60))
    assert choose_initiative(moment(), log) is None
    assert choose_initiative(moment(now=NOON + timedelta(days=1)), log) is InitiativeKind.SILENCE

    night = spoke(InitiativeKind.NIGHT, minutes(45), NIGHT)
    assert choose_initiative(moment(now=NIGHT, quiet=minutes(5)), night) is None


# --- Service -----------------------------------------------------------------


class SpyProvider(MockAIProvider):
    def __init__(self, latency: float = 0, fail: bool = False) -> None:
        super().__init__(latency)
        self.contexts: list[ChatContext] = []
        self.fail = fail

    async def chat(self, context: ChatContext) -> str:
        self.contexts.append(context)
        if self.fail:
            raise AIProviderError("down")
        return await super().chat(context)


class Setup:
    def __init__(self, character_file: Path, provider: SpyProvider) -> None:
        self.now = datetime.now(UTC).replace(hour=12)
        self.provider = provider
        self.publisher = RecordingPublisher()
        self.store = InMemoryConversationStore()
        self.state = CharacterStateStore()
        self.conversation = ConversationService(
            provider=provider,
            character=Character("testy", CharacterService(load_character_config(character_file))),
            store=self.store,
            state=self.state,
            publisher=self.publisher,
            timeout_seconds=5,
            context_messages=10,
        )
        self.service = self.new_service()

    def new_service(self) -> InitiativeService:
        return InitiativeService(
            self.conversation, self.store, self.publisher, clock=lambda: self.now
        )

    async def quiet_chat(self, quiet: timedelta = timedelta(minutes=25)) -> None:
        """Enabled, one window open, and the last user message `quiet` ago."""
        await self.service.set_enabled(True)
        self.store.add("testy", [ChatMessage(role="user", content="hola")])
        last = self.store.last_user_message_at("testy")
        assert last is not None
        self.now = last + quiet
        self.service.client_connected("window")

    def said(self) -> list[AssistantMessage]:
        return [e for e in self.publisher.events if isinstance(e, AssistantMessage)]


@pytest.fixture
def daytime(monkeypatch: pytest.MonkeyPatch) -> None:
    """The night rule depends on the wall clock here; keep it out of these tests."""
    monkeypatch.setattr("app.behavior.policy.NIGHT_HOURS", range(0))


@pytest.mark.anyio
async def test_speaks_first_and_remembers_it(character_file: Path, daytime: None) -> None:
    setup = Setup(character_file, SpyProvider())
    await setup.quiet_chat()

    assert await setup.service.tick() is InitiativeKind.SILENCE

    assert len(setup.said()) == 1
    assert setup.state.phase is AssistantPhase.SPEAKING
    assert [m.role for m in setup.store.recent("testy", 10)] == ["user", "assistant"]
    note = setup.provider.contexts[0].messages[-1].content
    assert "went quiet about 25 minutes ago" in note
    assert 'The last things the user told you were: "hola".' in note
    # The limits survive a restart.
    await setup.conversation.finish_speaking()
    restarted = setup.new_service()
    restarted.client_connected("window")
    setup.now += minutes(3)
    assert restarted.enabled
    assert await restarted.tick() is None


@pytest.mark.anyio
async def test_is_off_until_enabled(character_file: Path, daytime: None) -> None:
    setup = Setup(character_file, SpyProvider())
    assert not setup.service.enabled
    await setup.quiet_chat()
    await setup.service.set_enabled(False)
    assert await setup.service.tick() is None


def _typing(setup: Setup) -> None:
    setup.service.set_user_active("window", True)


def _closed(setup: Setup) -> None:
    setup.service.client_disconnected("window")


@pytest.mark.anyio
@pytest.mark.parametrize("block", [_typing, _closed])
async def test_not_while_typing_or_closed(
    character_file: Path, daytime: None, block: Callable[[Setup], None]
) -> None:
    setup = Setup(character_file, SpyProvider())
    await setup.quiet_chat()
    block(setup)
    assert await setup.service.tick() is None
    assert setup.provider.contexts == []


@pytest.mark.anyio
@pytest.mark.parametrize("block", [_typing, _closed])
async def test_dropped_if_the_user_acts_while_it_is_prepared(
    character_file: Path, daytime: None, block: Callable[[Setup], None]
) -> None:
    setup = Setup(character_file, SpyProvider(latency=5))
    await setup.quiet_chat()
    tick = asyncio.create_task(setup.service.tick())
    await asyncio.sleep(0.01)
    assert setup.state.phase is AssistantPhase.IDLE  # the user can still write
    block(setup)
    assert await asyncio.wait_for(tick, 1) is None
    assert setup.said() == []


@pytest.mark.anyio
async def test_a_user_message_wins_over_the_initiative(character_file: Path, daytime: None) -> None:
    setup = Setup(character_file, SpyProvider(latency=0.05))
    await setup.quiet_chat()
    tick = asyncio.create_task(setup.service.tick())
    await asyncio.sleep(0.01)
    await setup.conversation.handle_user_message("¿sigues ahí?")
    assert await tick is None
    assert len(setup.said()) == 1  # only the answer


@pytest.mark.anyio
async def test_a_failed_model_is_silent_and_not_retried_at_once(
    character_file: Path, daytime: None
) -> None:
    setup = Setup(character_file, SpyProvider(fail=True))
    await setup.quiet_chat()
    assert await setup.service.tick() is None
    assert await setup.service.tick() is None
    assert len(setup.provider.contexts) == 1
    assert setup.state.phase is AssistantPhase.IDLE


@pytest.mark.anyio
async def test_greets_after_a_long_absence(character_file: Path, daytime: None) -> None:
    setup = Setup(character_file, SpyProvider())
    await setup.quiet_chat(timedelta(hours=9))
    assert await setup.service.tick() is None  # the page is still loading
    setup.now += timedelta(seconds=5)
    assert await setup.service.tick() is InitiativeKind.RETURN
    assert "about 9 hours ago" in setup.provider.contexts[0].messages[-1].content


@pytest.mark.anyio
async def test_no_greeting_if_the_user_spoke_first(character_file: Path, daytime: None) -> None:
    setup = Setup(character_file, SpyProvider())
    await setup.quiet_chat(timedelta(hours=9))
    setup.now += timedelta(seconds=2)
    # The user says hello while the page settles (stamped to the second, as in SQLite).
    setup.store._last_user["testy"] = setup.now.replace(microsecond=0)
    setup.now += timedelta(seconds=30)  # their turn is over
    assert await setup.service.tick() is None
    assert setup.said() == []


def test_sqlite_knows_when_the_user_last_wrote(tmp_path: Path) -> None:
    store = SqliteConversationStore(tmp_path / "m.sqlite3")
    assert store.last_user_message_at(None) is None
    store.add("a", [ChatMessage(role="user", content="hola")])
    store.add("b", [ChatMessage(role="assistant", content="hey")])
    last = store.last_user_message_at(None)
    assert last is not None and abs(datetime.now(UTC) - last) < timedelta(seconds=5)
    assert store.last_user_message_at("a") == last
    assert store.last_user_message_at("b") is None
    store.close()
