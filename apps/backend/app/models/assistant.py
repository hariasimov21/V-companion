from typing import Any

from pydantic import BaseModel, Field

from app.models.avatar import Emotion, Gesture


class WebSource(BaseModel):
    """A web page the reply was based on (shown as a link under the help)."""

    title: str
    url: str


class AssistantReply(BaseModel):
    """Validated, semantic reply produced by the AI layer. Never sent raw from the model."""

    speech: str = Field(min_length=1)
    # Detailed help shown in the chat but never read aloud: steps, commands, code (Markdown).
    # Empty for normal conversation.
    content: str = ""
    emotion: Emotion = Emotion.NEUTRAL
    emotion_intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    gesture: Gesture = Gesture.NONE
    look_at_user: bool = True
    # Pages behind the reply. Filled by the backend after a search, never by the model.
    sources: list[WebSource] = Field(default_factory=list)


def reply_schema() -> dict[str, Any]:
    """JSON schema the model must follow: `sources` is never the model's to write."""
    schema = AssistantReply.model_json_schema()
    schema.get("$defs", {}).pop("WebSource", None)
    schema["properties"].pop("sources")
    return schema
