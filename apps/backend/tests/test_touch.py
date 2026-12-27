from itertools import pairwise
from pathlib import Path

import pytest

from app.ai.providers.mock import MockAIProvider
from app.character.config import load_character_config
from app.character.registry import Character
from app.character.service import CharacterService
from app.character.state import CharacterStateStore
from app.character.touch import (
    FORGET_SECONDS,
    UPSET_SECONDS,
    TouchConfig,
    TouchKind,
    TouchMood,
    load_touch_config,
)
from app.conversation.service import ConversationService
from app.core.errors import ConfigError
from app.memory.store import InMemoryConversationStore
from app.models.protocol import TouchReaction
from app.models.state import AssistantPhase
from tests.test_conversation import RecordingPublisher

TAP, STROKE = TouchKind.TAP, TouchKind.STROKE
TOUCH_YAML = """
zones:
  - id: head
    areas: [{ x: 0.3, y: 0.1, width: 0.2, height: 0.1 }]
    calms: true
    tap: [{ text: tap1 }, { text: tap2 }]
    stroke: [{ text: caress }]
  - id: skirt
    areas: [{ x: 0.2, y: 0.4, width: 0.5, height: 0.2 }]
    boundary: true
    tap:
      - { text: hey, emotion: surprised }
      - { text: stop, emotion: annoyed, gesture: shake_head }
upset: [{ text: leave me, emotion: annoyed }]
forgive: [{ text: fine }]
"""


@pytest.fixture
def config(tmp_path: Path) -> TouchConfig:
    (tmp_path / "touch.yaml").write_text(TOUCH_YAML, encoding="utf-8")
    loaded = load_touch_config(tmp_path)
    assert loaded is not None
    return loaded


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def said(mood: TouchMood, zone: str, kind: TouchKind = TAP) -> str | None:
    reaction = mood.react(zone, kind)
    return reaction.text if reaction else None


def test_lines_do_not_repeat_and_strokes_have_their_own(config: TouchConfig) -> None:
    mood = TouchMood(config)
    taps = [said(mood, "head") for _ in range(6)]
    assert all(a != b for a, b in pairwise(taps))
    assert said(mood, "head", STROKE) == "caress"
    assert said(mood, "nowhere") is None


def test_crossing_the_limit_escalates_until_upset_and_a_caress_calms(config: TouchConfig) -> None:
    mood = TouchMood(config, Clock())
    assert [said(mood, "skirt"), said(mood, "skirt")] == ["hey", "stop"]
    assert said(mood, "head") == "leave me"  # upset with everything...
    assert said(mood, "skirt") == "leave me"
    assert said(mood, "head", STROKE) == "fine"  # ...until comforted
    assert said(mood, "skirt") == "hey"


def test_anger_and_past_offences_fade_with_time(config: TouchConfig) -> None:
    clock = Clock()
    mood = TouchMood(config, clock)
    said(mood, "skirt")
    clock.now += FORGET_SECONDS + 1
    assert said(mood, "skirt") == "hey"
    assert said(mood, "skirt") == "stop"
    clock.now += UPSET_SECONDS + 1
    assert said(mood, "head", STROKE) == "caress"


def test_touch_file_is_optional_but_must_be_valid(tmp_path: Path) -> None:
    assert load_touch_config(tmp_path) is None
    path = tmp_path / "touch.yaml"
    path.write_text(TOUCH_YAML.replace("forgive:", "forgiven:"), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_touch_config(tmp_path)
    path.write_text(TOUCH_YAML.split("upset:")[0], encoding="utf-8")
    with pytest.raises(ConfigError, match="boundary"):
        load_touch_config(tmp_path)


@pytest.mark.anyio
async def test_a_reaction_is_spoken_but_never_stored(
    config: TouchConfig, character_file: Path
) -> None:
    character = Character("testy", CharacterService(load_character_config(character_file)), config)
    state, publisher = CharacterStateStore(), RecordingPublisher()
    service = ConversationService(
        provider=MockAIProvider(latency_seconds=0),
        character=character,
        store=InMemoryConversationStore(),
        state=state,
        publisher=publisher,
        timeout_seconds=5,
        context_messages=10,
    )
    await service.handle_touch("head", STROKE)
    await service.handle_touch("head", STROKE)  # still reacting: ignored
    reactions = [e for e in publisher.events if isinstance(e, TouchReaction)]
    assert [r.text for r in reactions] == ["caress"]
    assert state.phase == AssistantPhase.SPEAKING
    assert service.history() == []
    await service.finish_speaking()
    assert (await service.handle_user_message("hola")).speech
    assert [z.id for z in service.touch_zones()] == ["head", "skirt"]
