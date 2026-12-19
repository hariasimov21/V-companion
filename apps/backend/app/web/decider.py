"""Decides whether a message needs a web search, before the character answers.

In character, with a ~6k-token persona, qwen3 almost never chose to search: it answered
"the latest Java is 21" from memory, or offered to look it up instead of doing it. The same
model asked plainly, without the persona, gets it right (versions, prices, trade data, how-to
commands: search; feelings, opinions, small talk: don't) in ~0.3 s.
"""

import asyncio
from collections.abc import Sequence

from app.ai.base import AIProvider, ChatContext, ChatMessage
from app.ai.response_parser import extract_json_object
from app.core.errors import AIProviderError
from app.core.logging import get_logger

log = get_logger("web")

DECIDER_PROMPT = (
    "You decide whether a chat assistant must search the web before answering the user's "
    "latest message.\n"
    "Search when the answer depends on facts that may be outdated, uncertain or very "
    "specific: software versions or release dates, current events, news, prices, "
    "statistics, trade or market data, schedules, exact commands or package names for a "
    "specific system, documentation details, or when the user asks to look something up "
    "(also when they accept an offer to look something up).\n"
    "Do not search for greetings, feelings, opinions, small talk, jokes, role-play, or "
    "general knowledge that never changes.\n"
    'Reply with JSON: {"search": "<short web query in English, or empty>"}'
)
DECIDER_SCHEMA = {
    "type": "object",
    "properties": {"search": {"type": "string"}},
    "required": ["search"],
}
DECIDER_TIMEOUT = 10.0
# Enough context for "yes, look it up" after an offer; more only slows the decision down.
CONTEXT_CHARS = 600
MAX_QUERY_CHARS = 200


class SearchDecider:
    def __init__(self, provider: AIProvider, timeout_seconds: float = DECIDER_TIMEOUT) -> None:
        self._provider = provider
        self._timeout = timeout_seconds

    async def decide(
        self, text: str, previous: Sequence[tuple[str, str]], system_prompt: str = ""
    ) -> str:
        """The query to search for, or "" (also when the decision itself fails)."""
        lines = [
            f"{'User' if role == 'user' else 'Assistant'}: {said[:CONTEXT_CHARS]}"
            for role, said in previous
        ]
        message = text
        if lines:
            message = "Recent conversation:\n" + "\n".join(lines) + f"\n\nLatest message: {text}"
        # With the character's own system prompt the model reuses its cached persona instead
        # of re-reading ~6k tokens on the next request; the task then rides in the message.
        if system_prompt:
            message = f"[Task from the app, not a chat message: {DECIDER_PROMPT}]\n\n{message}"
        context = ChatContext(
            system_prompt=system_prompt or DECIDER_PROMPT,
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
        query = data.get("search")
        return " ".join(query.split())[:MAX_QUERY_CHARS] if isinstance(query, str) else ""
