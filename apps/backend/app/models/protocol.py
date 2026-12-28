"""WebSocket protocol. Mirrored in apps/desktop/src/renderer/src/protocol/types.ts.

Both sides validate the shared examples in shared/protocol-fixtures/ in their tests,
so any drift between the TypeScript and Python definitions breaks a test.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, TypeAdapter

from app.character.registry import CHARACTER_ID_PATTERN
from app.character.touch import ZONE_ID_PATTERN, TouchArea, TouchKind
from app.config.settings import PrivacySettings
from app.core.errors import ErrorCode
from app.memory.long_term import MAX_FACT_CHARS, MAX_FACTS, MAX_SUMMARY_CHARS
from app.models.assistant import WebSource
from app.models.avatar import Emotion, Gesture
from app.models.state import AssistantPhase

PROTOCOL_VERSION = 12
# Model names, e.g. "qwen3:14b", "hf.co/user/repo:Q4_K_M" or "claude-sonnet-5-6".
MODEL_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$"

# --- Client -> Server -------------------------------------------------------


class UserMessage(BaseModel):
    type: Literal["user_message"] = "user_message"
    text: str = Field(min_length=1, max_length=4000)


class SpeechFinished(BaseModel):
    """Sent by the client when it finished presenting the assistant's speech."""

    type: Literal["speech_finished"] = "speech_finished"


class SelectCharacter(BaseModel):
    """Switches the active character; its own saved conversation is resumed."""

    type: Literal["select_character"] = "select_character"
    character_id: str = Field(pattern=CHARACTER_ID_PATTERN)


class ClearConversation(BaseModel):
    """Forgets the active character's whole conversation (cannot be undone)."""

    type: Literal["clear_conversation"] = "clear_conversation"


class SelectModel(BaseModel):
    """Switches the AI model for every character. Only installed local models."""

    type: Literal["select_model"] = "select_model"
    model: str = Field(pattern=MODEL_NAME_PATTERN)


class SetVoice(BaseModel):
    """Turns the character's spoken voice on or off (remembered across restarts)."""

    type: Literal["set_voice"] = "set_voice"
    enabled: StrictBool


class SetInitiative(BaseModel):
    """Lets the character speak first, or not (remembered across restarts)."""

    type: Literal["set_initiative"] = "set_initiative"
    enabled: StrictBool


class UserActivity(BaseModel):
    """Whether the user is typing or recording, so the character does not speak over them."""

    type: Literal["user_activity"] = "user_activity"
    active: StrictBool


class Touch(BaseModel):
    """The user touched the avatar. Ignored unless the character is free to react."""

    type: Literal["touch"] = "touch"
    zone: str = Field(pattern=ZONE_ID_PATTERN)
    kind: TouchKind


class UserAudio(BaseModel):
    """A push-to-talk recording (base64 of the browser's MediaRecorder output, e.g.
    webm/opus). Transcribed locally and then handled like a typed message."""

    type: Literal["user_audio"] = "user_audio"
    mime: str = Field(max_length=60, pattern=r"^audio/[a-z0-9.+-]+(;\s*codecs=[a-z0-9.,-]+)?$")
    # ~2 MB of audio once decoded: about a minute of opus.
    audio: str = Field(min_length=4, max_length=2_700_000)


class GetMemory(BaseModel):
    """Asks what the active character remembers about the user (answered with `memory`)."""

    type: Literal["get_memory"] = "get_memory"


class EditMemory(BaseModel):
    """Replaces what the active character remembers: the user corrected, removed or added
    facts, or edited the summary. The conversation itself is untouched."""

    type: Literal["edit_memory"] = "edit_memory"
    facts: list[Annotated[str, Field(max_length=MAX_FACT_CHARS)]] = Field(max_length=MAX_FACTS)
    summary: str = Field(max_length=MAX_SUMMARY_CHARS)


ClientEvent = Annotated[
    UserMessage
    | SpeechFinished
    | SelectCharacter
    | ClearConversation
    | SelectModel
    | SetVoice
    | SetInitiative
    | UserActivity
    | Touch
    | UserAudio
    | GetMemory
    | EditMemory,
    Field(discriminator="type"),
]
client_event_adapter: TypeAdapter[ClientEvent] = TypeAdapter(ClientEvent)

# --- Server -> Client -------------------------------------------------------


class CharacterSummary(BaseModel):
    id: str
    name: str


class TouchZone(BaseModel):
    """A part of the avatar that reacts to touch; the first matching zone wins."""

    id: str
    areas: list[TouchArea]


class HistoryEntry(BaseModel):
    """A past chat message, so the client can show a resumed conversation."""

    role: Literal["user", "assistant"]
    text: str
    emotion: Emotion | None = None
    gesture: Gesture | None = None
    # Detailed help (Markdown) attached to an assistant message; empty otherwise.
    content: str = ""
    # Web pages the reply was based on (after a web search).
    sources: list[WebSource] = Field(default_factory=list)


class SessionReady(BaseModel):
    type: Literal["session_ready"] = "session_ready"
    protocol_version: int = PROTOCOL_VERSION
    character_id: str
    character_name: str
    characters: list[CharacterSummary]
    history: list[HistoryEntry]
    touch_zones: list[TouchZone] = Field(default_factory=list)
    ai_provider: str
    ai_is_remote: bool
    # Model in use and the ones the user can switch to (empty = not switchable).
    ai_model: str | None
    ai_models: list[str]
    ai_model_loading: bool
    # Voice: `available` = TTS service ready and the active character has a voice.
    voice_available: bool
    voice_enabled: bool
    # Push-to-talk: microphone allowed in privacy settings and speech-to-text loaded.
    mic_available: bool
    # The character may speak first (see app/behavior).
    initiative_enabled: bool
    privacy: PrivacySettings
    state: AssistantPhase


class CharacterChanged(BaseModel):
    """Broadcast after a switch; clients replace the chat with `history` and swap the avatar."""

    type: Literal["character_changed"] = "character_changed"
    character_id: str
    character_name: str
    history: list[HistoryEntry]
    touch_zones: list[TouchZone] = Field(default_factory=list)


class ConversationCleared(BaseModel):
    """Broadcast after a character's conversation was forgotten; clients empty the chat."""

    type: Literal["conversation_cleared"] = "conversation_cleared"
    character_id: str


class ModelChanged(BaseModel):
    """Broadcast when the model changes: first while it loads, then once it is ready."""

    type: Literal["model_changed"] = "model_changed"
    model: str
    loading: bool
    # Who reads the messages now (e.g. "ollama", or "anthropic" for a cloud model).
    provider: str = ""
    remote: bool = False


class SpeechAudio(BaseModel):
    """A piece of the spoken reply: base64 PCM, 16-bit little-endian, mono."""

    type: Literal["speech_audio"] = "speech_audio"
    utterance_id: int
    seq: int = Field(ge=0)
    sample_rate: int = Field(gt=0)
    pcm: str


class SpeechEnd(BaseModel):
    """No more audio for this utterance (`ok` false: it failed or was cut short)."""

    type: Literal["speech_end"] = "speech_end"
    utterance_id: int
    ok: bool


class VoiceChanged(BaseModel):
    type: Literal["voice_changed"] = "voice_changed"
    available: bool
    enabled: bool
    mic_available: bool


class InitiativeChanged(BaseModel):
    type: Literal["initiative_changed"] = "initiative_changed"
    enabled: bool


class UserTranscript(BaseModel):
    """What the user said in a recording (empty: nothing intelligible). Broadcast so every
    client shows it in the chat; a non-empty transcript is then answered like text."""

    type: Literal["user_transcript"] = "user_transcript"
    text: str


class WebSearchStarted(BaseModel):
    """The character is looking something up on the internet (privacy indicator). The
    answer follows as a normal assistant_message with its `sources`."""

    type: Literal["web_search"] = "web_search"
    query: str


class StateChanged(BaseModel):
    type: Literal["state_changed"] = "state_changed"
    state: AssistantPhase


class AssistantMessage(BaseModel):
    type: Literal["assistant_message"] = "assistant_message"
    text: str
    # Detailed help in Markdown (steps, commands, code): shown in the chat, never spoken.
    content: str = ""
    # Web pages the reply was based on, when the character searched the internet.
    sources: list[WebSource] = Field(default_factory=list)
    emotion: Emotion
    emotion_intensity: float = Field(ge=0.0, le=1.0)
    gesture: Gesture
    look_at_user: bool
    # When `voice` is true, speech_audio chunks for `utterance_id` follow, then speech_end.
    utterance_id: int
    voice: bool


class TouchReaction(BaseModel):
    """What the character says when touched: a bubble over the avatar, not a chat message.
    Voiced like an assistant_message."""

    type: Literal["touch_reaction"] = "touch_reaction"
    text: str
    emotion: Emotion
    emotion_intensity: float = Field(ge=0.0, le=1.0)
    gesture: Gesture
    utterance_id: int
    voice: bool


class MemoryState(BaseModel):
    """What a character remembers about the user, after a request, an edit or an automatic
    memory update."""

    type: Literal["memory"] = "memory"
    character_id: str
    facts: list[str]
    summary: str
    # Long-term memory may be turned off in .env: then nothing new is learned.
    enabled: bool


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: ErrorCode
    message: str


ServerEvent = Annotated[
    SessionReady
    | CharacterChanged
    | ConversationCleared
    | ModelChanged
    | SpeechAudio
    | SpeechEnd
    | VoiceChanged
    | TouchReaction
    | InitiativeChanged
    | UserTranscript
    | WebSearchStarted
    | StateChanged
    | AssistantMessage
    | MemoryState
    | ErrorEvent,
    Field(discriminator="type"),
]
server_event_adapter: TypeAdapter[ServerEvent] = TypeAdapter(ServerEvent)
