"""Orchestrates one conversational turn: state transitions, AI call, validation, publishing."""

import asyncio
import contextlib
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import ValidationError

from app.ai.base import AIProvider, ChatContext, ChatMessage, ChatResult
from app.ai.response_parser import parse_assistant_reply
from app.character.registry import Character
from app.character.state import CharacterStateStore
from app.character.touch import TouchKind, TouchMood
from app.conversation.context import (
    REPLY_TOKEN_RESERVE,
    HistoryFit,
    PromptBudget,
    TokenEstimator,
    fit_history,
    memory_budget,
    recap_budget,
    render_recap,
)
from app.core.errors import (
    AIProviderError,
    AITimeoutError,
    BusyError,
    MicrophoneDisabledError,
    UnknownModelError,
)
from app.core.logging import get_logger
from app.memory.long_term import (
    MemoryConsolidator,
    instructions,
    render_memory,
    request_text,
    summary_words_for,
)
from app.memory.store import ConversationStore, LongTermMemory, StoredMessage
from app.models.assistant import AssistantReply, WebSource, reply_schema
from app.models.avatar import Emotion
from app.models.protocol import (
    AssistantMessage,
    CharacterChanged,
    ConversationCleared,
    HistoryEntry,
    MemoryState,
    ModelChanged,
    ServerEvent,
    TouchReaction,
    TouchZone,
    UserTranscript,
    WebSearchStarted,
)
from app.models.state import AssistantPhase
from app.speech.service import SpeechService
from app.web.decider import SearchDecider
from app.web.intent import explicit_search_query
from app.web.search import WebFindings, WebSearch, WebSearchError, render_findings

log = get_logger("ai")

REPLY_SCHEMA = reply_schema()
# Past messages the search decider sees (for "yes, look it up" after an offer).
DECIDER_CONTEXT_MESSAGES = 2
# Whole look-up (engine + reading pages); the reply itself has its own timeout.
WEB_SEARCH_TIMEOUT = 15.0
# User messages the character is reminded of when it speaks first.
INITIATIVE_QUOTES = 2
# Links shown under a reply that used the web.
MAX_SOURCES = 3
SEARCH_FAILED_NOTE = (
    "The web search failed (the search service is not available). Answer with what you "
    "know and say honestly that you could not check it online."
)
# Long-term memory: a backlog (e.g. a first update over an old history) is folded in
# several calls of at most this many messages, each also fitted to the context window.
MAX_MESSAGES_PER_CONSOLIDATION = 60
# Room for the memory update's own JSON answer (40 facts + summary).
MEMORY_REPLY_RESERVE = 1500
# A single message longer than this is cut in the excerpt the memory update reads.
MAX_EXCERPT_MESSAGE_CHARS = 1500
# Messages folded slightly before they leave the prompt (one exchange of margin), so the
# model rarely sees a gap even while the update runs in the background.
LOOKAHEAD_MESSAGES = 2
# Most pending messages looked at per update decision.
MAX_PENDING_SCAN = 400
# Messages that left the prompt but are not in long-term memory yet that may be recapped.
RECAP_SCAN_MESSAGES = 40
# A failed memory update is retried after 30 s, 60 s, 120 s... up to 10 minutes. Nothing
# is lost meanwhile: the messages stay pending until an update succeeds.
RETRY_BASE_SECONDS = 30.0
RETRY_MAX_SECONDS = 600.0


@dataclass(frozen=True)
class _Turn:
    """The newest user turn as sent to the model. The per-turn instructions ride inside it
    (and are never stored): chat templates move system messages to the top (gpt-oss, qwen3)
    or drop them unless a user message comes last (mistral-nemo dropped the whole persona),
    so this is the only place every model reads them right before answering."""

    user_text: str
    web_note: str  # search results (or why there are none), bracketed; "" without a search
    instructions: str  # format reminder, or the note that replaces a user message

    @property
    def content(self) -> str:
        return "\n\n".join(p for p in (self.user_text, self.web_note, self.instructions) if p)


@dataclass(frozen=True)
class _Plan:
    """What the last prompt of a character had room for; used to foresee what the next
    one will leave out."""

    history_budget: int | None
    memory_tokens: int


class EventPublisher(Protocol):
    async def publish(self, event: ServerEvent) -> None: ...


class ConversationService:
    def __init__(
        self,
        provider: AIProvider,
        character: Character,
        store: ConversationStore,
        state: CharacterStateStore,
        publisher: EventPublisher,
        timeout_seconds: float,
        context_messages: int,
        history_messages: int = 100,
        consolidator: MemoryConsolidator | None = None,
        memory_batch: int = 6,
        memory_max_tokens: int = 1000,
        speech: SpeechService | None = None,
        web_search: WebSearch | None = None,
    ) -> None:
        self._provider = provider
        self._character = character
        self._store = store
        self._context_messages = context_messages
        self._history_messages = history_messages
        self._state = state
        self._publisher = publisher
        self._timeout_seconds = timeout_seconds
        self._turn_lock = asyncio.Lock()
        self._consolidator = consolidator
        self._memory_batch = memory_batch
        self._memory_max_tokens = memory_max_tokens
        self._consolidation: asyncio.Task[None] | None = None
        # Token counting is calibrated separately for each model (tokenizers differ).
        self._estimators: dict[str, TokenEstimator] = {}
        self._plans: dict[str, _Plan] = {}
        self._memory_failures: defaultdict[str, int] = defaultdict(int)
        self._memory_retry_at: dict[str, float] = {}
        # The last prompt's budget and history fit, for logs and diagnostics.
        self.last_budget: PromptBudget | None = None
        self.last_fit: HistoryFit | None = None
        # Bumped when a conversation is forgotten, so an in-flight update is discarded.
        self._memory_generation: defaultdict[str, int] = defaultdict(int)
        self._model_loading = False
        self._speech = speech
        # None = the privacy switch is off: the model is not even told it could search.
        self._web_search = web_search
        self._decider = SearchDecider(provider) if web_search is not None else None
        # The line being prepared when the character speaks first. Anything the user does
        # cancels it.
        self._initiative: asyncio.Task[AssistantReply] | None = None
        self._transcribing = False
        self._touch_moods: dict[str, TouchMood] = {}

    async def handle_user_message(self, text: str) -> AssistantReply:
        if self._model_loading:
            raise BusyError("The model is still loading")
        if self._turn_lock.locked():
            raise BusyError("Still thinking about the previous message")
        self.cancel_initiative()
        if self._speech is not None:
            await self._speech.cancel()  # the user talking interrupts the character
        async with self._turn_lock:
            character = self._character
            self._state.mark_interaction()
            await self._state.transition_to(AssistantPhase.THINKING)
            try:
                reply = await self._ask_provider(character, text)
            except AIProviderError:
                await self._state.transition_to(AssistantPhase.ERROR)
                raise
            await self._deliver(character, reply)
        self._maybe_consolidate(character)
        return reply

    async def handle_user_audio(self, recording: bytes) -> AssistantReply | None:
        """Push-to-talk: transcribe locally, show the user what was understood, then answer
        it exactly like a typed message. Nothing is answered if nothing was understood."""
        if self._speech is None or not self._speech.mic_available():
            raise MicrophoneDisabledError("The microphone is disabled or not ready")
        if self._model_loading or self._turn_lock.locked():
            raise BusyError("Still thinking about the previous message")
        self.cancel_initiative()
        self._transcribing = True
        try:
            await self._speech.cancel()  # talking over the character interrupts it
            text = await self._speech.transcribe(self._character, recording)
        finally:
            self._transcribing = False
        await self._publisher.publish(UserTranscript(text=text))
        if not text:
            await self.finish_speaking()  # it was cut off to listen: do not stay "speaking"
            return None
        return await self.handle_user_message(text)

    async def handle_touch(self, zone: str, kind: TouchKind) -> None:
        """Reacts at once with one of the character's written lines. Silently ignored while
        it is busy: touches are play, not requests that deserve a "busy" error."""
        character = self._character
        if (
            character.touch is None
            or self._model_loading
            or self._transcribing
            or self._turn_lock.locked()
            or self._state.phase not in (AssistantPhase.IDLE, AssistantPhase.ERROR)
        ):
            return
        mood = self._touch_moods.setdefault(character.id, TouchMood(character.touch))
        reaction = mood.react(zone, kind)
        if reaction is None:
            return
        self.cancel_initiative()
        async with self._turn_lock:
            await self._state.transition_to(AssistantPhase.SPEAKING)
            speech = self._speech
            voice = speech is not None and speech.will_speak(character)
            utterance_id = speech.next_utterance_id() if speech is not None else 0
            await self._publisher.publish(
                TouchReaction(
                    text=reaction.text,
                    emotion=reaction.emotion,
                    emotion_intensity=reaction.intensity,
                    gesture=reaction.gesture,
                    utterance_id=utterance_id,
                    voice=voice,
                )
            )
            if voice and speech is not None:
                speech.start(character, reaction.text, utterance_id)

    def touch_zones(self) -> list[TouchZone]:
        touch = self._character.touch
        return [TouchZone(id=z.id, areas=z.areas) for z in touch.zones] if touch else []

    def can_take_initiative(self) -> bool:
        return (
            not self._model_loading
            and not self._transcribing
            and not self._turn_lock.locked()
            and self._initiative is None
            and self._state.phase in (AssistantPhase.IDLE, AssistantPhase.ERROR)
        )

    def cancel_initiative(self) -> None:
        if self._initiative is not None:
            self._initiative.cancel()

    async def take_initiative(
        self, situation: str, still_welcome: Callable[[], bool]
    ) -> bool | None:
        """The character speaks first. Prepared without taking the turn or showing
        "thinking", so the user can write meanwhile and always wins.

        True if it was said, False if the user got there first, None if the model failed."""
        if not self.can_take_initiative():
            return False
        character = self._character
        task = asyncio.create_task(self._prepare_initiative(character, situation))
        self._initiative = task
        try:
            await asyncio.wait([task])
        finally:
            task.cancel()  # no-op when finished; stops it if this call itself is cancelled
            self._initiative = None
        if task.cancelled():
            return False
        error = task.exception()
        if isinstance(error, AIProviderError):
            return None  # already logged; the user asked for nothing, so no error is shown
        if error is not None:
            raise error
        reply = task.result()
        if not self.can_take_initiative() or not still_welcome():
            return False
        async with self._turn_lock:
            await self._state.transition_to(AssistantPhase.THINKING)
            self._store.add(
                character.id, [ChatMessage(role="assistant", content=reply.model_dump_json())]
            )
            await self._deliver(character, reply)
        self._maybe_consolidate(character)
        return True

    async def _prepare_initiative(self, character: Character, situation: str) -> AssistantReply:
        recent = self._store.recent(character.id, self._context_messages)
        last_said = [m.content for m in recent if m.role == "user"][-INITIATIVE_QUOTES:]
        note = character.service.build_initiative(situation, last_said)
        reply = await self._request(character, _Turn("", "", note))
        return reply.model_copy(update={"content": ""})

    @property
    def character(self) -> Character:
        return self._character

    def history(self) -> list[HistoryEntry]:
        """The active character's recent conversation, for the client to display."""
        return [
            _to_history_entry(m)
            for m in self._store.recent(self._character.id, self._history_messages)
        ]

    async def switch_character(self, character: Character) -> None:
        """Changes who the user talks to. Each character has its own conversation, so the
        new one resumes where it was left and never sees (or answers as) the previous one."""
        if self._model_loading or self._turn_lock.locked():
            raise BusyError("Wait for the current answer before switching characters")
        self.cancel_initiative()
        async with self._turn_lock:
            if self._speech is not None:
                await self._speech.cancel()  # the previous character stops mid-sentence
            if character.id != self._character.id:
                self._character = character
                self._store.set_active_character(character.id)
                log.info("Character switched", extra={"fields": {"character": character.id}})
            await self._settle_avatar()
            await self._publisher.publish(
                CharacterChanged(
                    character_id=character.id,
                    character_name=character.name,
                    history=self.history(),
                    touch_zones=self.touch_zones(),
                )
            )
            if self._speech is not None:
                await self._speech.set_character(character)  # announces its voice, if any

    async def clear_conversation(self) -> None:
        """Forgets everything said with the active character, on disk too."""
        if self._model_loading or self._turn_lock.locked():
            raise BusyError("Wait for the current answer before clearing the conversation")
        self.cancel_initiative()
        async with self._turn_lock:
            character = self._character
            self._memory_generation[character.id] += 1
            self._store.clear(character.id)
            self._plans.pop(character.id, None)
            self._memory_failures.pop(character.id, None)
            self._memory_retry_at.pop(character.id, None)
            if self._speech is not None:
                await self._speech.cancel()
            log.info("Conversation cleared", extra={"fields": {"character": character.id}})
            await self._settle_avatar()
            await self._publisher.publish(ConversationCleared(character_id=character.id))

    @property
    def model(self) -> str | None:
        return self._provider.model

    @property
    def model_loading(self) -> bool:
        return self._model_loading

    async def available_models(self) -> list[str]:
        try:
            return await self._provider.list_models()
        except AIProviderError as exc:
            log.warning("Could not list models", extra={"fields": {"error": exc.message}})
            return []

    async def restore_model(self) -> None:
        """At startup: go back to the model chosen last time (if still installed) and load
        it into memory, so the first reply does not pay for the cold start."""
        if self._provider.model is None:  # e.g. the mock: nothing to choose or load
            await self._provider.warm_up()
            return
        async with self._turn_lock:
            preferred = self._store.get_preferred_model()
            if preferred and preferred != self._provider.model:
                if preferred in await self.available_models():
                    await self._provider.set_model(preferred)
                else:
                    log.warning(
                        "Saved model is not installed; using the configured one",
                        extra={"fields": {"model": preferred}},
                    )
            await self._load_model(previous=None)

    async def switch_model(self, model: str) -> None:
        """Changes the model for every character. Conversations and memories are plain text
        in the store, so the new model simply reads them on its next turn."""
        if self._model_loading or self._turn_lock.locked():
            raise BusyError("Wait for the current answer before switching models")
        self.cancel_initiative()
        async with self._turn_lock:
            if model not in await self.available_models():
                raise UnknownModelError(f"Model not installed: {model}")
            previous = self._provider.model
            if model == previous:
                await self._publish_model()
                return
            if self._consolidation is not None and not self._consolidation.done():
                await asyncio.wait([self._consolidation])  # finish it with the old model
            await self._provider.set_model(model)
            self._store.set_preferred_model(model)
            await self._load_model(previous)

    async def _load_model(self, previous: str | None) -> None:
        """Frees the previous model (two rarely fit in VRAM) and loads the current one."""
        self._model_loading = True
        await self._publish_model()
        try:
            if previous and previous != self._provider.model:
                await self._provider.unload(previous)
            await self._provider.warm_up()
        finally:
            self._model_loading = False
            await self._publish_model()

    async def _publish_model(self) -> None:
        if self._provider.model is not None:
            await self._publisher.publish(
                ModelChanged(
                    model=self._provider.model,
                    loading=self._model_loading,
                    provider=self._provider.name,
                    remote=self._provider.is_remote,
                )
            )

    def long_term_memory(self) -> LongTermMemory:
        return self._store.get_long_term(self._character.id)

    def memory_state(self) -> MemoryState:
        """What the active character remembers, as shown in the "what I remember" panel."""
        return self._memory_state(self._character.id)

    async def edit_memory(self, facts: list[str], summary: str) -> None:
        """The user corrected what the active character remembers. Only facts and summary
        change: the conversation stays, and so does which messages are already folded in."""
        character = self._character
        cleaned = list(dict.fromkeys(f.strip() for f in facts if f.strip()))
        current = self._store.get_long_term(character.id)
        # An update running now started from the old memory and would bring back what the
        # user removed: it is discarded, and its messages stay pending for the next one.
        self._memory_generation[character.id] += 1
        self._store.save_long_term(
            character.id,
            LongTermMemory(
                facts=cleaned, summary=summary.strip(), covered_until=current.covered_until
            ),
        )
        log.info(
            "Long-term memory edited by the user",
            extra={"fields": {"character": character.id, "facts": len(cleaned)}},
        )
        await self._publisher.publish(self._memory_state(character.id))

    def _memory_state(self, character_id: str) -> MemoryState:
        memory = self._store.get_long_term(character_id)
        return MemoryState(
            character_id=character_id,
            facts=memory.facts,
            summary=memory.summary,
            enabled=self._consolidator is not None,
        )

    async def aclose(self) -> None:
        if self._consolidation is not None:
            self._consolidation.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._consolidation

    async def finish_speaking(self) -> None:
        if self._state.phase == AssistantPhase.SPEAKING:
            await self._state.transition_to(AssistantPhase.IDLE)

    async def _settle_avatar(self) -> None:
        """Back to a calm idle state, e.g. after a switch or a cleared conversation."""
        if self._state.phase in (AssistantPhase.SPEAKING, AssistantPhase.ERROR):
            await self._state.transition_to(AssistantPhase.IDLE)
        self._state.set_emotion(Emotion.NEUTRAL)

    def _estimator(self) -> TokenEstimator:
        return self._estimators.setdefault(self._provider.model or "", TokenEstimator())

    def _memory_ceiling(self, character: Character) -> int:
        return character.service.config.memory.max_tokens or self._memory_max_tokens

    def _system_prompt(self, character: Character) -> str:
        """Persona plus long-term memory, for side requests such as the search decider."""
        prompt = character.service.build_system_prompt(web_search=self._web_search is not None)
        memory = self._store.get_long_term(character.id)
        if memory.is_empty:
            return prompt
        estimator = self._estimator()
        return (
            f"{prompt}\n\n{render_memory(memory, self._memory_ceiling(character), estimator.count)}"
        )

    async def _ask_provider(self, character: Character, text: str) -> AssistantReply:
        web = self._web_search
        reminder = f"[{character.service.build_reminder()}]"
        web_note = ""
        sources: list[WebSource] = []
        query = ""
        if web is not None:
            recent = self._store.recent(character.id, DECIDER_CONTEXT_MESSAGES)
            query = await self._search_query(text, recent, self._system_prompt(character))
        if query and web is not None:
            findings = await self._look_up(web, query)
            note = render_findings(findings) if findings is not None else SEARCH_FAILED_NOTE
            web_note = f"[{note}]"
            if findings is not None:
                sources = [WebSource(title=r.title, url=r.url) for r in findings.results]
        reply = await self._request(character, _Turn(text, web_note, reminder))
        if sources:
            reply = reply.model_copy(update={"sources": sources[:MAX_SOURCES]})

        # Only store the turn once it succeeded, so failed turns don't pollute context.
        # The assistant turn is stored as the full JSON reply: models imitate the history,
        # and plain-text past turns made gpt-oss return empty answers under a JSON schema.
        user_message = ChatMessage(role="user", content=text)
        assistant_message = ChatMessage(role="assistant", content=reply.model_dump_json())
        self._store.add(character.id, [user_message, assistant_message])
        return reply

    async def _request(self, character: Character, turn: _Turn) -> AssistantReply:
        context, budget = self._build_prompt(character, turn)
        log.info("Request started", extra={"fields": {"provider": self._provider.name}})
        result = await self._call_with_timeout(context)
        self._measure(context, budget, result)
        reply = parse_assistant_reply(result.text)
        log.info("Response received", extra={"fields": {"emotion": reply.emotion}})
        return reply

    def _build_prompt(self, character: Character, turn: _Turn) -> tuple[ChatContext, PromptBudget]:
        """Static parts first (persona, then memory, which changes rarely) so the model can
        reuse its cache; then what changes every turn. Recent history gets what is left."""
        estimator = self._estimator()
        window = self._provider.context_window
        persona = character.service.build_system_prompt(web_search=self._web_search is not None)
        persona_tokens = estimator.count(persona)
        user_tokens = estimator.count(turn.user_text)
        web_tokens = estimator.count(turn.web_note)
        instruction_tokens = estimator.count(turn.instructions)
        turn_tokens = user_tokens + web_tokens + instruction_tokens

        memory = self._store.get_long_term(character.id)
        memory_tokens_allowed = memory_budget(
            window,
            persona_tokens,
            turn_tokens,
            REPLY_TOKEN_RESERVE,
            self._memory_ceiling(character),
        )
        memory_text = (
            "" if memory.is_empty else render_memory(memory, memory_tokens_allowed, estimator.count)
        )
        memory_tokens = estimator.count(memory_text)
        history_budget = (
            None
            if window is None
            else window - persona_tokens - memory_tokens - turn_tokens - REPLY_TOKEN_RESERVE
        )
        candidates = self._store.recent_stored(character.id, self._context_messages)
        fit = fit_history(candidates, history_budget, estimator)

        # Messages that left the prompt before long-term memory caught up with them get a
        # short recap, taken from the history's share, so nothing falls in between.
        recap = ""
        blind = self._blind_spot(character.id, memory.covered_until, fit)
        if blind:
            room = recap_budget(history_budget)
            recap = render_recap(_lines(blind), character.name, room, estimator)
            if recap and history_budget is not None:
                # Its room comes out of the history (only when at least one line fits),
                # which may leave out one more message: recap again with that one in it.
                fit = fit_history(candidates, history_budget - room, estimator)
                blind = self._blind_spot(character.id, memory.covered_until, fit)
                recap = render_recap(_lines(blind), character.name, room, estimator)

        self._plans[character.id] = _Plan(history_budget, memory_tokens_allowed)
        budget = PromptBudget(
            window=window,
            persona=persona_tokens,
            memory=memory_tokens,
            recap=estimator.count(recap),
            history=fit.tokens,
            user_text=user_tokens,
            instructions=instruction_tokens,
            web=web_tokens,
            reserve=REPLY_TOKEN_RESERVE,
            estimated=not estimator.calibrated,
            chars_per_token=estimator.chars_per_token,
        )
        self.last_budget, self.last_fit = budget, fit
        log.info(
            "Prompt budget",
            extra={
                "fields": {
                    **budget.log_fields(),
                    "sent": len(fit.included),
                    "compressed": len(fit.compressed),
                    "excluded": len(fit.excluded),
                    "unremembered": len(blind),
                }
            },
        )
        if budget.free is not None and budget.free < 0:
            log.warning(
                "Prompt does not fit the context window",
                extra={"fields": {"over": -budget.free, "num_ctx": window}},
            )
        system_prompt = "\n\n".join(p for p in (persona, memory_text, recap) if p)
        latest = ChatMessage(role="user", content=turn.content)
        context = ChatContext(
            system_prompt=system_prompt,
            messages=[*fit.messages, latest],
            response_schema=REPLY_SCHEMA,
        )
        return context, budget

    def _blind_spot(
        self, character_id: str, covered_until: int, fit: HistoryFit
    ) -> list[StoredMessage]:
        """Messages neither in the prompt nor in long-term memory (newest ones, oldest first)."""
        return self._store.between(
            character_id, covered_until, fit.first_sent_id, RECAP_SCAN_MESSAGES, newest=True
        )

    def _measure(self, context: ChatContext, budget: PromptBudget, result: ChatResult) -> None:
        """Compares the estimate with the real prompt size and calibrates the estimator."""
        if result.prompt_tokens is None:
            return
        window = budget.window
        log.info(
            "Prompt measured",
            extra={"fields": {"estimated": budget.prompt, "real": result.prompt_tokens}},
        )
        if window is not None and result.prompt_tokens >= window - 32:
            # At the limit Ollama cuts the prompt: the count says nothing about the ratio.
            log.warning(
                "Prompt reached the context window and may have been cut",
                extra={"fields": {"real": result.prompt_tokens, "num_ctx": window}},
            )
            return
        chars = len(context.system_prompt) + sum(len(m.content) for m in context.messages)
        self._estimator().calibrate(chars, 1 + len(context.messages), result.prompt_tokens)

    async def _search_query(self, text: str, recent: list[ChatMessage], system_prompt: str) -> str:
        """ "Búscame..." is searched with the user's own words; anything else goes through
        the decider (the character itself almost never chose to search)."""
        explicit = explicit_search_query(text)
        if explicit is not None or self._decider is None:
            return explicit or ""
        previous = [
            (entry.role, entry.text)
            for entry in map(_to_history_entry, recent[-DECIDER_CONTEXT_MESSAGES:])
        ]
        return await self._decider.decide(text, previous, system_prompt)

    async def _look_up(self, web: WebSearch, query: str) -> WebFindings | None:
        """Runs the model's web query; None if the search engine is unavailable."""
        await self._publisher.publish(WebSearchStarted(query=query))
        log.info("Web search requested", extra={"fields": {"chars": len(query)}})
        try:
            async with asyncio.timeout(WEB_SEARCH_TIMEOUT):
                return await web.search(query)
        except (WebSearchError, TimeoutError) as exc:
            log.warning("Web search failed", extra={"fields": {"error": str(exc)[:200]}})
        except Exception:
            log.exception("Unexpected web search failure")
        return None

    def _maybe_consolidate(self, character: Character) -> None:
        """Folds into long-term memory what the next prompt will leave out (with one exchange
        of margin), in the background so the user never waits for it. Driven by the real
        token budget, not by a fixed number of messages. Until it lands, those messages are
        recapped in the prompt (see _build_prompt)."""
        if self._consolidator is None:
            return
        if self._consolidation is not None and not self._consolidation.done():
            return  # one at a time: the next turn picks up whatever is still pending
        if time.monotonic() < self._memory_retry_at.get(character.id, 0.0):
            return
        memory = self._store.get_long_term(character.id)
        pending = self._store.between(
            character.id,
            memory.covered_until,
            self._next_first_sent_id(character),
            MAX_PENDING_SCAN,
        )
        if len(pending) < self._memory_batch:
            return
        # Captured now, not when the task starts: a "forget" may run before that.
        generation = self._memory_generation[character.id]
        self._consolidation = asyncio.create_task(
            self._consolidate(character, memory, pending, generation)
        )

    def _next_first_sent_id(self, character: Character) -> int | None:
        """Oldest message the next prompt is expected to keep, under a little more pressure
        than the last one (one more exchange in it). None: nothing stored."""
        estimator = self._estimator()
        candidates = self._store.recent_stored(
            character.id, max(self._context_messages - LOOKAHEAD_MESSAGES, 1)
        )
        if not candidates:
            return None
        plan = self._plans.get(character.id)
        budget = None
        if plan is not None and plan.history_budget is not None:
            margin = fit_history(candidates[-LOOKAHEAD_MESSAGES:], None, estimator).tokens
            budget = plan.history_budget - margin
        first = fit_history(candidates, budget, estimator).first_sent_id
        return first if first is not None else candidates[-1].id + 1

    async def _consolidate(
        self,
        character: Character,
        memory: LongTermMemory,
        pending: list[StoredMessage],
        generation: int,
    ) -> None:
        assert self._consolidator is not None
        plan = self._plans.get(character.id)
        words = summary_words_for(
            plan.memory_tokens if plan is not None else self._memory_ceiling(character)
        )
        while pending:
            chunk = self._next_chunk(character, memory, pending)
            pending = pending[len(chunk) :]
            try:
                updated = await self._consolidator.consolidate(
                    character.name,
                    character.service.config.character.language,
                    memory,
                    _excerpt(chunk),
                    covered_until=chunk[-1].id,
                    summary_words=words,
                )
            except AIProviderError as exc:
                self._memory_update_failed(character, chunk, exc.message)
                return
            except Exception as exc:
                log.exception("Unexpected memory update failure")
                self._memory_update_failed(character, chunk, type(exc).__name__)
                return
            if self._memory_generation[character.id] != generation:
                return  # The conversation was forgotten, or the user edited the memory.
            if not self._store.commit_consolidation(
                character.id, updated, memory.covered_until, chunk[0].id
            ):
                log.warning(
                    "Long-term memory changed meanwhile; update discarded",
                    extra={"fields": {"character": character.id}},
                )
                return
            memory = updated
            await self._publisher.publish(self._memory_state(character.id))
            self._memory_failures.pop(character.id, None)
            self._memory_retry_at.pop(character.id, None)
            log.info(
                "Long-term memory updated",
                extra={
                    "fields": {
                        "character": character.id,
                        "facts": len(updated.facts),
                        "messages": len(chunk),
                        "covered_until": updated.covered_until,
                    }
                },
            )

    def _next_chunk(
        self, character: Character, memory: LongTermMemory, pending: list[StoredMessage]
    ) -> list[StoredMessage]:
        """The oldest pending messages whose memory update request fits the window."""
        chunk = pending[:MAX_MESSAGES_PER_CONSOLIDATION]
        window = self._provider.context_window
        if window is None:
            return chunk
        estimator = self._estimator()
        language = character.service.config.character.language
        fixed = (
            estimator.count(instructions(character.name, language))
            + estimator.count(request_text(character.name, memory, []))
            + MEMORY_REPLY_RESERVE
        )
        room = window - fixed
        size = 0
        used = 0
        for _role, text in _excerpt(chunk):
            used += estimator.count(f"{character.name}: {text}") - 3  # one message, many lines
            if used > room and size > 0:
                break
            size += 1
        return chunk[: max(size, 1)]

    def _memory_update_failed(
        self, character: Character, chunk: list[StoredMessage], error: str
    ) -> None:
        """The messages stay pending (the watermark did not move) and are retried later."""
        failures = self._memory_failures[character.id] = self._memory_failures[character.id] + 1
        delay = min(RETRY_BASE_SECONDS * 2 ** (failures - 1), RETRY_MAX_SECONDS)
        self._memory_retry_at[character.id] = time.monotonic() + delay
        self._store.record_consolidation_failure(character.id, chunk[0].id, chunk[-1].id, error)
        log.warning(
            "Memory update failed",
            extra={"fields": {"error": error[:200], "retry_in_s": delay, "failures": failures}},
        )

    async def _call_with_timeout(self, context: ChatContext) -> ChatResult:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await self._provider.chat_with_usage(context)
        except TimeoutError as exc:
            log.warning("Request timed out", extra={"fields": {"after_s": self._timeout_seconds}})
            raise AITimeoutError("The AI took too long to answer") from exc
        except AIProviderError as exc:
            log.warning("Provider error", extra={"fields": {"error": exc.message}})
            raise
        except Exception as exc:
            log.exception("Unexpected provider failure")
            raise AIProviderError("Unexpected AI error") from exc

    async def _deliver(self, character: Character, reply: AssistantReply) -> None:
        self._state.set_emotion(reply.emotion)
        speech = self._speech
        voice = speech is not None and speech.will_speak(character)
        utterance_id = speech.next_utterance_id() if speech is not None else 0
        await self._publisher.publish(
            AssistantMessage(
                text=reply.speech,
                content=reply.content,
                sources=reply.sources,
                emotion=reply.emotion,
                emotion_intensity=reply.emotion_intensity,
                gesture=reply.gesture,
                look_at_user=reply.look_at_user,
                utterance_id=utterance_id,
                voice=voice,
            )
        )
        await self._state.transition_to(AssistantPhase.SPEAKING)
        if voice and speech is not None:
            speech.start(character, reply.speech, utterance_id)


def _lines(messages: list[StoredMessage]) -> list[tuple[str, str]]:
    return [(e.role, e.text) for e in (_to_history_entry(m.message) for m in messages)]


def _excerpt(messages: list[StoredMessage]) -> list[tuple[str, str]]:
    """(role, text) lines for a memory update: what was said, very long ones cut."""
    lines: list[tuple[str, str]] = []
    for entry in (_to_history_entry(m.message) for m in messages):
        text = entry.text
        if len(text) > MAX_EXCERPT_MESSAGE_CHARS:
            text = f"{text[:MAX_EXCERPT_MESSAGE_CHARS].rstrip()}…"
        lines.append((entry.role, text))
    return lines


def _to_history_entry(message: ChatMessage) -> HistoryEntry:
    if message.role == "user":
        return HistoryEntry(role="user", text=message.content)
    try:
        reply = AssistantReply.model_validate_json(message.content)
    except ValidationError:
        return HistoryEntry(role="assistant", text=message.content)
    return HistoryEntry(
        role="assistant",
        text=reply.speech,
        emotion=reply.emotion,
        gesture=reply.gesture,
        content=reply.content,
        sources=reply.sources,
    )
