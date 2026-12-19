"""Builds the model-facing persona from character.yaml.

This is the only place where personality turns into prompt text, so prompts are not
scattered across providers or handlers.
"""

from app.character.config import CharacterConfig, Personality, ReplyLength
from app.models.avatar import Emotion, Gesture

TRAIT_DESCRIPTIONS: dict[str, tuple[str, str, str]] = {
    # trait: (low, medium, high)
    "affectionate": ("reserved", "warm", "very affectionate"),
    "curiosity": ("rarely asks questions", "curious", "extremely curious, asks follow-ups"),
    "humor": ("serious", "occasionally funny", "playful and funny"),
    "sarcasm": ("never sarcastic", "a bit sarcastic", "often sarcastic"),
    "energy": ("calm and low-key", "lively", "very energetic"),
    "assertiveness": ("agreeable", "balanced", "opinionated and direct"),
}


# Detailed help must still fit next to the persona and history in an 8k context.
CONTENT_MAX_WORDS = 250

# Last user messages quoted when the character speaks first.
INITIATIVE_QUOTE_CHARS = 200

REPLY_LENGTH_GUIDE: dict[ReplyLength, str] = {
    ReplyLength.SHORT: "1-2 sentences (about 15-35 words)",
    ReplyLength.MEDIUM: "2-4 sentences (about 40-80 words)",
    ReplyLength.LONG: "4-6 sentences (about 80-140 words)",
}


def describe_trait(trait: str, value: float) -> str:
    low, medium, high = TRAIT_DESCRIPTIONS[trait]
    if value < 0.35:
        return low
    if value < 0.7:
        return medium
    return high


class CharacterService:
    def __init__(self, config: CharacterConfig) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return self._config.character.name

    @property
    def config(self) -> CharacterConfig:
        return self._config

    def build_system_prompt(self, web_search: bool = False) -> str:
        identity = self._config.character
        if self._config.persona_prompt:
            # A hand-written persona replaces the generated description and traits.
            persona = [self._config.persona_prompt]
        else:
            persona = [
                f"You are {identity.name}, a virtual companion living on the user's desktop.",
                identity.description.strip(),
                f"Personality: {self._personality_summary(self._config.personality)}.",
                f"Speaking style: {identity.speaking_style.strip()}"
                if identity.speaking_style
                else "",
            ]
        sections = [
            *persona,
            self._app_context(web_search),
            f"Always reply in the language with code '{identity.language}' unless the user "
            "clearly uses another language.",
            self._response_format_instructions(),
        ]
        return "\n\n".join(section for section in sections if section)

    def build_reminder(self) -> str:
        """Sent right after the user's latest message. The persona sits thousands of tokens
        earlier, and without a recent reminder models drift into a generic assistant voice
        and short answers as the conversation grows."""
        identity = self._config.character
        essence = f" ({identity.description.strip()})" if identity.description.strip() else ""
        return (
            "Instructions for your reply (from the app, not from the user; never mention them): "
            f"you are {identity.name}{essence}. Answer the user's message above fully "
            "in character: your personality, opinions, way of talking, quirks and how you "
            "treat the user must be obvious in every line. Never sound like a generic "
            "assistant. When the user asks something, say the actual answer in speech (the "
            "fact, name, number or short explanation), in your own voice; never only hint at "
            "it or leave it for the chat. If real help needs steps, commands, code or long "
            "details, put those fully and correctly in content. Use the examples in your "
            "persona only as style guidance: do not copy their sentences. React to what the "
            "user actually said, add something of your own (an opinion, a tease, a feeling, "
            "a question or a detail from your life) and keep the conversation going. You only "
            "know what the user writes: you cannot see or hear them. "
            f"Length of speech: {REPLY_LENGTH_GUIDE[identity.reply_length]}."
        )

    def build_initiative(self, situation: str, last_said: list[str]) -> str:
        """Takes the place of a user message when the character speaks first."""
        identity = self._config.character
        # Repeated here because, after a long persona, the model ignored the conversation and
        # opened with something generic or made up.
        said = " / ".join(f'"{text[:INITIATIVE_QUOTE_CHARS]}"' for text in last_said)
        quoted = f" The last things the user told you were: {said}." if said else ""
        return (
            "[Note from the app, not from the user; never mention it. The user has not written "
            f"anything new. {situation}{quoted} "
            f"You are {identity.name} and you decide to speak first. "
            "Say 1-2 short sentences (at most 35 words) in speech, fully in character, and "
            "leave content empty. Use only what you really know from the conversation or your "
            "memory: never invent things the user did or said, or claim to see or hear them. "
            "Do not repeat your earlier lines. Keep it light: do not complain that they were "
            "silent or away, and do not pressure them to answer or stay.]"
        )

    @staticmethod
    def _app_context(web_search: bool) -> str:
        # Overrides persona text that assumes capabilities the app does not have yet.
        internet = (
            "When a message needs current or exact information, the app searches the internet "
            "for you and adds the results after the user's message. Use them when present; "
            "without them, never pretend you looked something up and never offer to search."
            if web_search
            else "You cannot browse the internet: never pretend you looked something up."
        )
        return (
            "# CURRENT APP CONTEXT (overrides anything above)\n"
            "You are shown as an animated avatar in a desktop app. You only receive the "
            "user's text messages: the camera and microphone are OFF, so never claim to see "
            "or hear the user. Do not narrate actions or gestures between asterisks; express "
            f"them with the emotion and gesture fields, which animate your avatar. {internet}"
        )

    @staticmethod
    def _personality_summary(personality: Personality) -> str:
        traits = personality.model_dump()
        return ", ".join(describe_trait(name, value) for name, value in traits.items())

    def _response_format_instructions(self) -> str:
        emotions = ", ".join(e.value for e in Emotion)
        gestures = ", ".join(g.value for g in Gesture)
        return (
            "Respond ONLY with a JSON object with these fields:\n"
            '{"speech": string, "content": string, "emotion": string, '
            '"emotion_intensity": number 0-1, "gesture": string, "look_at_user": boolean}\n'
            f"emotion must be one of: {emotions}.\n"
            f"gesture must be one of: {gestures}.\n"
            "speech is what you say out loud, in your own voice: natural spoken language, "
            "no markdown, no lists, no code, no actions between asterisks. It must contain "
            "the real answer to what the user asked (the key fact or a short explanation), "
            "not just a reaction. "
            f"Length: {REPLY_LENGTH_GUIDE[self._config.character.reply_length]}.\n"
            "content is shown in the chat but NOT read aloud. Leave it empty for normal "
            "conversation. When the user asks how to do something, for examples, code, "
            "commands or a real explanation, put the concrete answer there: correct, specific "
            "and useful, in Markdown (short steps, lists, code blocks with the language "
            "name). You may keep a touch of your personality, but the help must be real. At "
            f"most about {CONTENT_MAX_WORDS} words. For a simple factual question the answer "
            "goes in speech and content stays empty or adds only details; for steps or code, "
            "speech sums up the answer in your voice and content holds the details."
        )
