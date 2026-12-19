"""When the character may speak first. Pure rules: no clock, no I/O, easy to test."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

RETURN_GAP = timedelta(hours=4)
SILENCE_MIN = timedelta(minutes=10)
SILENCE_MAX = timedelta(minutes=20)
# A silence comment that could not be made in time (user typing, cooldown...) is dropped.
SILENCE_STALE = timedelta(minutes=30)
NIGHT_HOURS = range(1, 5)
NIGHT_RECENT_CHAT = timedelta(hours=1)
# Never right on top of an answer.
NIGHT_QUIET = timedelta(minutes=2)
MIN_INTERVAL = timedelta(minutes=30)
MAX_PER_DAY = 6


class InitiativeKind(StrEnum):
    RETURN = "return"
    SILENCE = "silence"
    NIGHT = "night"


@dataclass(frozen=True)
class InitiativeLog:
    """What has been said unprompted so far. Saved, so a restart does not reset the limits."""

    last_at: datetime | None = None
    last_kind: InitiativeKind | None = None
    day: str = ""
    count: int = 0
    night: str = ""

    def count_on(self, now: datetime) -> int:
        return self.count if self.day == now.date().isoformat() else 0

    def record(self, kind: InitiativeKind, now: datetime) -> "InitiativeLog":
        today = now.date().isoformat()
        return InitiativeLog(
            last_at=now,
            last_kind=kind,
            day=today,
            count=self.count_on(now) + 1,
            night=today if kind is InitiativeKind.NIGHT else self.night,
        )


@dataclass(frozen=True)
class Moment:
    """`now` is local time (night and "per day" follow the user's clock)."""

    now: datetime
    # Last thing the user said to the active character / to any character.
    last_user: datetime | None
    last_user_any: datetime | None
    # The app was just opened after a long absence.
    returned: bool
    silence_after: timedelta
    min_interval: timedelta = MIN_INTERVAL


def choose_initiative(moment: Moment, log: InitiativeLog) -> InitiativeKind | None:
    now = moment.now
    if moment.last_user is None or log.count_on(now) >= MAX_PER_DAY:
        return None
    if log.last_at is not None and now - log.last_at < max(moment.min_interval, MIN_INTERVAL):
        return None
    unanswered = log.last_at is not None and (
        moment.last_user_any is None or moment.last_user_any <= log.last_at
    )
    if moment.returned and not (unanswered and log.last_kind is InitiativeKind.RETURN):
        # Coming back is a new visit: an ignored comment from the previous one does not
        # cancel the greeting, but an ignored greeting does cancel the next.
        return InitiativeKind.RETURN
    if unanswered:
        return None
    quiet = now - moment.last_user
    if (
        now.hour in NIGHT_HOURS
        and NIGHT_QUIET <= quiet <= NIGHT_RECENT_CHAT
        and log.night != now.date().isoformat()
    ):
        return InitiativeKind.NIGHT
    if moment.silence_after <= quiet <= SILENCE_STALE:
        return InitiativeKind.SILENCE
    return None
