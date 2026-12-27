"""Lets the character speak first, within the limits in `policy`."""

import asyncio
import contextlib
import json
import random
from collections.abc import Callable, Hashable
from datetime import datetime, timedelta

from app.behavior.policy import (
    MIN_INTERVAL,
    RETURN_GAP,
    SILENCE_MAX,
    SILENCE_MIN,
    InitiativeKind,
    InitiativeLog,
    Moment,
    choose_initiative,
)
from app.conversation.service import ConversationService, EventPublisher
from app.core.logging import get_logger
from app.memory.store import ConversationStore
from app.models.protocol import InitiativeChanged

log = get_logger("behavior")

TICK_SECONDS = 5.0
# Let the page finish loading before greeting; give up if it could not be said in time.
RETURN_DELAY = timedelta(seconds=4)
RETURN_WINDOW = timedelta(minutes=5)
RETRY_AFTER_FAILURE = timedelta(minutes=5)
# SQLite keeps message times to the second.
STORE_PRECISION = timedelta(seconds=1)


def local_now() -> datetime:
    return datetime.now().astimezone()


class InitiativeService:
    def __init__(
        self,
        conversation: ConversationService,
        store: ConversationStore,
        publisher: EventPublisher,
        clock: Callable[[], datetime] = local_now,
    ) -> None:
        self._conversation = conversation
        self._store = store
        self._publisher = publisher
        self._clock = clock
        self._enabled = store.get_initiative_enabled() or False
        self._log = _load_log(store.get_initiative_log())
        self._clients: set[Hashable] = set()
        self._active_clients: set[Hashable] = set()  # typing or recording right now
        self._returned_at: datetime | None = None
        self._not_before: datetime | None = None
        # Random threshold, drawn once per silence so every tick compares with the same one.
        self._silence: tuple[datetime | None, timedelta] = (None, SILENCE_MIN)
        self._loop: asyncio.Task[None] | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._store.set_initiative_enabled(enabled)
        if not enabled:
            self._conversation.cancel_initiative()
        await self._publisher.publish(InitiativeChanged(enabled=enabled))

    def client_connected(self, client: Hashable) -> None:
        if not self._clients:
            last = self._store.last_user_message_at(None)
            now = self._clock()
            self._returned_at = now if last is not None and now - last >= RETURN_GAP else None
        self._clients.add(client)

    def client_disconnected(self, client: Hashable) -> None:
        self._clients.discard(client)
        self._active_clients.discard(client)
        if not self._clients:
            self._returned_at = None
            self._conversation.cancel_initiative()

    def set_user_active(self, client: Hashable, active: bool) -> None:
        if active and client in self._clients:
            self._active_clients.add(client)
            self._conversation.cancel_initiative()
        else:
            self._active_clients.discard(client)

    def start(self) -> None:
        self._loop = asyncio.create_task(self._run())

    async def aclose(self) -> None:
        if self._loop is not None:
            self._loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop

    async def tick(self) -> InitiativeKind | None:
        """Speaks if this is a good moment; returns what was said, if anything."""
        if not self._may_speak() or not self._conversation.can_take_initiative():
            return None
        now = self._clock()
        if self._not_before is not None and now < self._not_before:
            return None
        character = self._conversation.character
        config = character.service.config.proactivity
        if not config.enabled:
            return None
        last_user = self._store.last_user_message_at(character.id)
        last_user_any = self._store.last_user_message_at(None)
        if (
            self._returned_at is not None
            and last_user_any is not None
            and last_user_any >= self._returned_at - STORE_PRECISION
        ):
            self._returned_at = None  # they spoke first after coming back: no greeting
        kind = choose_initiative(
            Moment(
                now=now,
                last_user=last_user,
                last_user_any=last_user_any,
                returned=self._just_returned(now),
                silence_after=self._silence_threshold(last_user),
                min_interval=timedelta(
                    seconds=max(config.minimum_interval_seconds, MIN_INTERVAL.total_seconds())
                ),
            ),
            self._log,
        )
        if kind is None or last_user is None:
            return None
        situation = describe_situation(kind, now, now - last_user)
        outcome = await self._conversation.take_initiative(situation, self._may_speak)
        if outcome is None:  # the model failed: do not insist every few seconds
            self._not_before = now + RETRY_AFTER_FAILURE
            return None
        if not outcome:
            return None  # the user got there first
        self._log = self._log.record(kind, self._clock())
        self._store.set_initiative_log(_dump_log(self._log))
        self._returned_at = None
        log.info("Spoke first", extra={"fields": {"kind": kind.value}})
        return kind

    def _may_speak(self) -> bool:
        return self._enabled and bool(self._clients) and not self._active_clients

    def _just_returned(self, now: datetime) -> bool:
        if self._returned_at is None:
            return False
        return RETURN_DELAY <= now - self._returned_at <= RETURN_WINDOW

    def _silence_threshold(self, last_user: datetime | None) -> timedelta:
        if self._silence[0] != last_user:
            seconds = random.uniform(SILENCE_MIN.total_seconds(), SILENCE_MAX.total_seconds())
            self._silence = (last_user, timedelta(seconds=seconds))
        return self._silence[1]

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self.tick()
            except Exception:
                log.exception("Initiative check failed")


def describe_situation(kind: InitiativeKind, now: datetime, quiet: timedelta) -> str:
    clock = f"It is {now:%A}, {now:%H:%M} for the user."
    ago = _describe_gap(quiet)
    match kind:
        case InitiativeKind.RETURN:
            return (
                f"{clock} The user just opened the app; you last talked {ago} ago. Greet them "
                "and ask about, or mention, something concrete from what they last told you (if "
                "it was about something coming up, it may have happened by now)."
            )
        case InitiativeKind.NIGHT:
            return (
                f"{clock} It is very late and the user is still awake: you were talking "
                f"{ago} ago. Remark on the hour in your own way, linked to what they told you "
                "if it fits."
            )
        case InitiativeKind.SILENCE:
            return (
                f"{clock} The conversation went quiet {ago} ago. Pick up the last topic with "
                "a new thought, a tip or a question about it; if it was exhausted, share "
                "something small of your own."
            )


def _describe_gap(gap: timedelta) -> str:
    minutes = int(gap.total_seconds() // 60)
    if minutes < 90:
        return f"about {max(minutes, 1)} minutes"
    hours = round(minutes / 60)
    return f"about {hours} hours" if hours < 36 else f"about {round(hours / 24)} days"


def _dump_log(entry: InitiativeLog) -> str:
    return json.dumps(
        {
            "last_at": entry.last_at.isoformat() if entry.last_at else None,
            "last_kind": entry.last_kind,
            "day": entry.day,
            "count": entry.count,
            "night": entry.night,
        }
    )


def _load_log(raw: str | None) -> InitiativeLog:
    if raw is None:
        return InitiativeLog()
    try:
        data = json.loads(raw)
        return InitiativeLog(
            last_at=datetime.fromisoformat(data["last_at"]) if data["last_at"] else None,
            last_kind=InitiativeKind(data["last_kind"]) if data["last_kind"] else None,
            day=str(data["day"]),
            count=int(data["count"]),
            night=str(data["night"]),
        )
    except (ValueError, KeyError, TypeError):
        log.warning("Ignoring an unreadable initiative log")
        return InitiativeLog()
