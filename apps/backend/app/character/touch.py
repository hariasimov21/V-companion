"""How a character reacts to being touched on screen (optional characters/<id>/touch.yaml).

Reactions are written lines, not generated ones: a touch must be answered at once, and the
model would take a couple of seconds. They are not part of the conversation.
"""

import random
import time
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.errors import ConfigError
from app.models.avatar import Emotion, Gesture

TOUCH_FILE = "touch.yaml"
ZONE_ID_PATTERN = r"^[a-z][a-z0-9_-]{0,31}$"
# How long an upset character stays so, unless calmed, and how long it remembers each time
# a limit was crossed.
UPSET_SECONDS = 60.0
FORGET_SECONDS = 120.0


class TouchKind(StrEnum):
    TAP = "tap"
    STROKE = "stroke"  # press and hold, or caress


class _Strict(BaseModel):
    # A typo in a hand-written file should fail at startup, not be ignored.
    model_config = ConfigDict(extra="forbid", frozen=True)


class TouchArea(_Strict):
    """Rectangle in fractions (0..1) of the avatar image."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(gt=0.0, le=1.0)
    height: float = Field(gt=0.0, le=1.0)


class Reaction(_Strict):
    text: str = Field(min_length=1, max_length=300)
    emotion: Emotion = Emotion.HAPPY
    intensity: float = Field(default=0.7, ge=0.0, le=1.0)
    gesture: Gesture = Gesture.NONE


class ZoneConfig(_Strict):
    id: str = Field(pattern=ZONE_ID_PATTERN)
    areas: list[TouchArea] = Field(min_length=1)
    # A limit: its `tap` lines are used in order, and after the last one the character is upset.
    boundary: bool = False
    # Stroking here makes an upset character forgive.
    calms: bool = False
    tap: list[Reaction] = Field(min_length=1)
    stroke: list[Reaction] = Field(default_factory=list)  # empty: same as tap


class TouchConfig(_Strict):
    zones: list[ZoneConfig] = Field(min_length=1)
    upset: list[Reaction] = Field(default_factory=list)
    forgive: list[Reaction] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "TouchConfig":
        ids = [zone.id for zone in self.zones]
        if len(set(ids)) != len(ids):
            raise ValueError("zone ids must be unique")
        if any(zone.boundary for zone in self.zones) and not (self.upset and self.forgive):
            raise ValueError("a boundary zone needs `upset` and `forgive` reactions")
        return self


def load_touch_config(folder: Path) -> TouchConfig | None:
    path = folder / TOUCH_FILE
    if not path.is_file():
        return None
    try:
        return TouchConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"Invalid touch file {path}: {exc}") from exc


class TouchMood:
    """Picks one character's reactions, remembering for a while how it has been treated."""

    def __init__(self, config: TouchConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._zones = {zone.id: zone for zone in config.zones}
        self._clock = clock
        self._crossed = 0
        self._crossed_at = 0.0
        self._upset_until: float | None = None
        self._last: Reaction | None = None

    def react(self, zone_id: str, kind: TouchKind) -> Reaction | None:
        zone = self._zones.get(zone_id)
        if zone is None:
            return None
        now = self._clock()
        if self._upset_until is not None and now < self._upset_until:
            if zone.calms and kind is TouchKind.STROKE:
                self._upset_until = None
                self._crossed = 0
                return self._pick(self._config.forgive)
            if zone.boundary:
                self._upset_until = now + UPSET_SECONDS  # insisting does not help
            return self._pick(self._config.upset)
        self._upset_until = None
        if zone.boundary:
            return self._cross_limit(zone, now)
        return self._pick(zone.stroke if kind is TouchKind.STROKE and zone.stroke else zone.tap)

    def _cross_limit(self, zone: ZoneConfig, now: float) -> Reaction:
        if now - self._crossed_at > FORGET_SECONDS:
            self._crossed = 0
        reaction = zone.tap[min(self._crossed, len(zone.tap) - 1)]
        self._crossed += 1
        self._crossed_at = now
        if self._crossed >= len(zone.tap):
            self._crossed = 0
            self._upset_until = now + UPSET_SECONDS
        self._last = reaction
        return reaction

    def _pick(self, options: list[Reaction]) -> Reaction:
        """Random, but never the same line twice in a row if there is another."""
        fresh = [option for option in options if option != self._last]
        self._last = random.choice(fresh or options)
        return self._last
