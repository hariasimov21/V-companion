"""Decides whether a message needs a web search, before the character answers.

In character, with a ~6k-token persona, qwen3 almost never chose to search: it answered
"the latest Java is 21" from memory, or offered to look it up instead of doing it. The same
model asked plainly, without the persona, gets it right (versions, prices, trade data, how-to
commands: search; feelings, opinions, small talk: don't) in ~0.3 s.
"""

import asyncio
import re
from collections.abc import Callable, Sequence
from datetime import date

from app.ai.base import AIProvider, ChatContext, ChatMessage
from app.ai.response_parser import extract_json_object
from app.core.errors import AIProviderError
from app.core.logging import get_logger

log = get_logger("web")

DECIDER_PROMPT = (
    "You decide whether a chat assistant must search the web before answering the user's "
    "latest message.\n"
    "First check: does the latest message ask a question or ask for information? If the "
    'user only says hello, shares a feeling, a plan or a wish ("I want to buy a car", '
    '"I\'m learning Rust"), do NOT search: the assistant will ask what they need first.\n'
    "When there is a question, search if the answer depends on facts that may be outdated, "
    "uncertain or very specific: software versions or release dates, current events, news, "
    "prices, statistics, trade or market data, schedules, exact commands or package names "
    "for a specific system, documentation details, or when the user asks to look something "
    "up (also when they accept an offer to look something up).\n"
    "Do not search for opinions, small talk, jokes, role-play, or general knowledge that "
    "never changes.\n"
    "Today is {today}. Your own knowledge is older: never put a past year in the query; "
    "when the user wants current information, use {year} or words like latest.\n"
    "Reply with JSON:\n"
    '{{"asks_for_information": <true or false>, '
    '"search": "<short web query in English, or empty>"}}'
)
DECIDER_SCHEMA = {
    "type": "object",
    # Answering the first check before the query keeps plans and wishes from being searched.
    "properties": {"asks_for_information": {"type": "boolean"}, "search": {"type": "string"}},
    "required": ["asks_for_information", "search"],
}
DECIDER_TIMEOUT = 10.0
# Enough context for "yes, look it up" after an offer; more only slows the decision down.
CONTEXT_CHARS = 600
MAX_QUERY_CHARS = 200
# A short "yes" right after the character offered to look something up. Told plainly, or the
# model reads "dale" as small talk; spelled out in code, a bare "dale" no longer needs the
# offer rule in the prompt, which made it search plain wishes again.
_AGREEMENT = re.compile(
    r"^(s[ií]|dale|ok|okay|vale|claro|bueno|ya|hazlo|yes|sure|por\s+favor|porfa)\b",
    re.IGNORECASE,
)
_OFFER = re.compile(r"busc|b[uú]sque|b[uú]squeda|investig|look\s+(it\s+)?up|search", re.IGNORECASE)
MAX_AGREEMENT_CHARS = 30


class SearchDecider:
    def __init__(
        self,
        provider: AIProvider,
        timeout_seconds: float = DECIDER_TIMEOUT,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._provider = provider
        self._timeout = timeout_seconds
        self._today = today

    async def decide(
        self, text: str, previous: Sequence[tuple[str, str]], system_prompt: str = ""
    ) -> str:
        """The query to search for, or "" (also when the decision itself fails)."""
        lines = [
            f"{'User' if role == 'user' else 'Assistant'}: {said[:CONTEXT_CHARS]}"
            for role, said in previous
        ]
        if _accepts_offer(text, previous):
            text = f"{text} (yes: look it up)"
        message = text
        if lines:
            message = "Recent conversation:\n" + "\n".join(lines) + f"\n\nLatest message: {text}"
        today = self._today()
        task = DECIDER_PROMPT.format(today=today.isoformat(), year=today.year)
        # With the character's own system prompt the model reuses its cached persona instead
        # of re-reading ~6k tokens on the next request; the task then rides in the message.
        if system_prompt:
            message = f"[Task from the app, not a chat message: {task}]\n\n{message}"
        context = ChatContext(
            system_prompt=system_prompt or task,
            messages=[ChatMessage(role="user", content=message)],
            response_schema=DECIDER_SCHEMA,
        )
        try:
            async with asyncio.timeout(self._timeout):
                raw = await self._provider.chat(context)
        except (AIProviderError, TimeoutError) as exc:
            log.warning("Search decision failed", extra={"fields": {"error": str(exc)[:200]}})
            return ""
        data = extract_json_object(raw) or {}
        if data.get("asks_for_information") is False:
            return ""
        query = data.get("search")
        return " ".join(query.split())[:MAX_QUERY_CHARS] if isinstance(query, str) else ""


def _accepts_offer(text: str, previous: Sequence[tuple[str, str]]) -> bool:
    said = text.strip(" \t\n¡!.,")
    if len(said) > MAX_AGREEMENT_CHARS or not _AGREEMENT.match(said):
        return False
    last = next((t for role, t in reversed(previous) if role == "assistant"), "")
    return bool(_OFFER.search(last))
