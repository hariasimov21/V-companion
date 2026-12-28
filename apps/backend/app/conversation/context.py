"""How a turn's prompt is fitted into the model's context window.

Ollama has no tokenizer endpoint, so token counts here are *estimates* from text length.
After each reply Ollama reports the real templated prompt size (`prompt_eval_count`) and
the estimator calibrates its characters-per-token ratio from it, per model. Every budget
says whether its numbers are still the uncalibrated guess.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.ai.base import ChatMessage
from app.memory.store import StoredMessage

# Starting guess before any real measurement. Measured with qwen3 on the Spanish personas:
# 3.66-4.0 characters per token, so 3.5 overestimates a little (the safe side).
DEFAULT_CHARS_PER_TOKEN = 3.5
# Calibrated ratios are kept inside these bounds (bad readings must not run away).
MIN_CHARS_PER_TOKEN = 2.0
MAX_CHARS_PER_TOKEN = 5.0
# A calibrated ratio is shrunk by this factor, so estimates stay slightly high.
CALIBRATION_MARGIN = 0.95
# Weight of each new reading in the running calibration.
CALIBRATION_WEIGHT = 0.3
# Chat template tokens around each message (role markers, separators).
MESSAGE_OVERHEAD_TOKENS = 4
# Room left for the model's own reply: spoken JSON plus up to ~250 words of detailed help.
REPLY_TOKEN_RESERVE = 1200
# Older assistant turns are sent slimmed down: what was said, the emotion and the start of
# the detailed help. Sources and other fields only cost tokens; the store keeps everything.
OLD_CONTENT_CHARS = 200
# If even slimmed turns do not fit, the help text is dropped so this many messages remain.
MIN_HISTORY_MESSAGES = 6
# Long-term memory never takes more than this share of what persona, turn and reply leave,
# so some recent conversation always fits next to it...
MEMORY_SHARE = 0.4
# ...after keeping this much room for that recent conversation...
MIN_HISTORY_TOKENS = 600
# ...but it never shrinks below this (the user's name and a couple of facts).
MEMORY_FLOOR_TOKENS = 150
# Lines from messages that left the prompt but are not in long-term memory yet.
RECAP_MAX_TOKENS = 400
RECAP_HISTORY_SHARE = 0.25
RECAP_USER_CHARS = 220
RECAP_ASSISTANT_CHARS = 140
# Shorter than this, a recap line says too little to be worth its tokens.
RECAP_MIN_CHARS = 60


class TokenEstimator:
    """Text length -> tokens, calibrated with the real counts the model reports."""

    def __init__(self, chars_per_token: float = DEFAULT_CHARS_PER_TOKEN) -> None:
        self.chars_per_token = chars_per_token
        self.calibrated = False
        self._measured: float | None = None

    def count(self, text: str) -> int:
        """Tokens of a text sent as (part of) one message, template overhead included."""
        if not text:
            return 0
        return math.ceil(len(text) / self.chars_per_token) + MESSAGE_OVERHEAD_TOKENS

    def calibrate(self, chars: int, messages: int, prompt_tokens: int) -> None:
        """`chars` and `messages` of a prompt the model said was `prompt_tokens` long."""
        text_tokens = prompt_tokens - messages * MESSAGE_OVERHEAD_TOKENS
        if chars <= 0 or text_tokens <= 0:
            return
        reading = chars / text_tokens
        self._measured = (
            reading
            if self._measured is None
            else (1 - CALIBRATION_WEIGHT) * self._measured + CALIBRATION_WEIGHT * reading
        )
        self.chars_per_token = min(
            max(self._measured * CALIBRATION_MARGIN, MIN_CHARS_PER_TOKEN), MAX_CHARS_PER_TOKEN
        )
        self.calibrated = True


@dataclass(frozen=True)
class PromptBudget:
    """Estimated tokens of each part of one request (see `estimated`)."""

    window: int | None
    persona: int
    memory: int
    recap: int
    history: int
    user_text: int
    instructions: int  # format reminder, or the note that replaces a user message
    web: int
    reserve: int
    # True while the estimator has not been calibrated with a real count yet.
    estimated: bool
    chars_per_token: float

    @property
    def prompt(self) -> int:
        return (
            self.persona
            + self.memory
            + self.recap
            + self.history
            + self.user_text
            + self.instructions
            + self.web
        )

    @property
    def free(self) -> int | None:
        """Tokens left after prompt and reply reserve; negative means it does not fit."""
        return None if self.window is None else self.window - self.prompt - self.reserve

    def log_fields(self) -> dict[str, object]:
        return {
            "window": self.window,
            "persona": self.persona,
            "memory": self.memory,
            "recap": self.recap,
            "history": self.history,
            "user": self.user_text,
            "format": self.instructions,
            "web": self.web,
            "reserve": self.reserve,
            "free": self.free,
            "tokens": "estimated" if self.estimated else "calibrated",
            "chars_per_token": round(self.chars_per_token, 2),
        }


@dataclass(frozen=True)
class HistoryFit:
    """Which stored messages go to the model and in what form (ids from the store)."""

    messages: list[ChatMessage]
    included: list[int] = field(default_factory=list)  # sent exactly as stored
    compressed: list[int] = field(default_factory=list)  # sent slimmed down
    excluded: list[int] = field(default_factory=list)  # left out (oldest first)
    tokens: int = 0

    @property
    def first_sent_id(self) -> int | None:
        sent = self.included + self.compressed
        return min(sent) if sent else None


def memory_budget(window: int | None, persona: int, turn: int, reserve: int, ceiling: int) -> int:
    """Tokens long-term memory may take in this prompt, for this character and window."""
    if window is None:
        return ceiling
    room = window - persona - turn - reserve - MIN_HISTORY_TOKENS
    return max(MEMORY_FLOOR_TOKENS, min(ceiling, int(room * MEMORY_SHARE)))


def recap_budget(history_budget: int | None) -> int:
    if history_budget is None:
        return RECAP_MAX_TOKENS
    return max(0, min(RECAP_MAX_TOKENS, int(history_budget * RECAP_HISTORY_SHARE)))


def fit_history(
    stored: list[StoredMessage], budget: int | None, estimator: TokenEstimator
) -> HistoryFit:
    """Keeps the newest messages that fit in `budget` tokens (None: all of them).

    The latest assistant turn goes in full, older ones slimmed. If that leaves fewer than
    MIN_HISTORY_MESSAGES, every assistant turn is reduced to what was said instead, so the
    model still sees the thread of the conversation."""
    last_reply = max((i for i, m in enumerate(stored) if m.message.role == "assistant"), default=-1)
    slim = [for_prompt(m.message, i == last_reply) for i, m in enumerate(stored)]
    fit = _fit(stored, slim, budget, estimator)
    if len(fit.messages) < min(len(stored), MIN_HISTORY_MESSAGES):
        bare = [for_prompt(m.message, False, content_chars=0) for m in stored]
        fit = _fit(stored, bare, budget, estimator)
    return fit


def _fit(
    stored: list[StoredMessage],
    forms: list[ChatMessage],
    budget: int | None,
    estimator: TokenEstimator,
) -> HistoryFit:
    kept = 0
    tokens = 0
    for form in reversed(forms):
        cost = estimator.count(form.content)
        if budget is not None and tokens + cost > budget:
            break
        tokens += cost
        kept += 1
    first = len(stored) - kept
    included: list[int] = []
    compressed: list[int] = []
    for original, form in zip(stored[first:], forms[first:], strict=True):
        # "Compressed" means text was cut; dropping non-text fields (gesture, sources) is not.
        whole = for_prompt(original.message, True)
        (included if form.content == whole.content else compressed).append(original.id)
    return HistoryFit(
        messages=forms[first:],
        included=included,
        compressed=compressed,
        excluded=[m.id for m in stored[:first]],
        tokens=tokens,
    )


def for_prompt(
    message: ChatMessage, full: bool, content_chars: int = OLD_CONTENT_CHARS
) -> ChatMessage:
    """An assistant turn as the model needs to see it again (still JSON, which the models
    imitate): the full reply for the latest one, a slim one for older turns."""
    if message.role != "assistant":
        return message
    try:
        data = json.loads(message.content)
    except ValueError:
        return message
    if not isinstance(data, dict):
        return message
    slim: dict[str, object] = {"speech": data.get("speech", "")}
    content = data.get("content")
    if isinstance(content, str) and content:
        if full:
            slim["content"] = content
        elif content_chars > 0:
            clipped = content[:content_chars].rstrip()
            slim["content"] = clipped if len(content) <= content_chars else f"{clipped}…"
    if "emotion" in data:
        slim["emotion"] = data["emotion"]
    return ChatMessage(role="assistant", content=json.dumps(slim, ensure_ascii=False))


def render_recap(
    lines: Sequence[tuple[str, str]], name: str, budget: int, estimator: TokenEstimator
) -> str:
    """Messages that left the prompt before long-term memory caught up with them.

    `lines` are (role, text) pairs, oldest first; the newest ones that fit are kept, since
    they lead straight into the conversation the model sees."""
    header = (
        "# JUST BEFORE THE MESSAGES BELOW\n"
        "Earlier lines, not in your memory yet. Mind who said each one."
    )
    used = estimator.count(header)
    chosen: list[str] = []
    for role, text in reversed(lines):
        limit = RECAP_USER_CHARS if role == "user" else RECAP_ASSISTANT_CHARS
        speaker = "The user" if role == "user" else f"You ({name})"
        if not chosen:
            # The newest line matters most: shortened rather than left out.
            room_chars = int((budget - used) * estimator.chars_per_token) - len(speaker) - 6
            limit = min(limit, room_chars)
            if limit < RECAP_MIN_CHARS:
                break
        flat = " ".join(text.split())
        clipped = flat if len(flat) <= limit else f"{flat[:limit].rstrip()}…"
        line = f"- {speaker}: {clipped}"
        cost = math.ceil((len(line) + 1) / estimator.chars_per_token)
        if used + cost > budget:
            break
        used += cost
        chosen.append(line)
    if not chosen:
        return ""
    return "\n".join([header, *reversed(chosen)])
