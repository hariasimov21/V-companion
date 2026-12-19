"""Explicit "look it up" requests.

Left to itself, a local model in character rarely chooses to search: in tests qwen3 answered
"búscame cómo instalar los codecs en Arch" from (wrong) memory. When the user plainly asks
for a search, the app runs it with the user's own words instead of hoping the model asks.
"""

import re

# Spanish and English ways of asking for a search. Deliberately narrow: "¿qué buscas?" or
# "no sé qué buscar" are conversation, not requests.
_TRIGGER = re.compile(
    r"\b("
    r"b[uú]sca(me|lo|la|los|las)?"
    r"|b[uú]squ(e|es|eme|ues)"
    r"|(puedes|podr[ií]as|quiero que|necesito que)\s+(me\s+)?buscar(lo|la|me)?"
    r"|investiga(lo|la)?|inv[eé]stiga(me|lo)"
    r"|googl?ea(lo|la|me)?"
    r"|(mira|revisa|consulta|ve)\s+en\s+(internet|la\s+web|google)"
    r"|en\s+internet|en\s+la\s+web|en\s+google"
    r"|look\s+(it\s+)?up|search(\s+for)?|google\s+it"
    r")\b",
    re.IGNORECASE,
)
_FILLER = re.compile(r"\b(por\s+favor|porfa|please)\b", re.IGNORECASE)
MIN_QUERY_CHARS = 4
MAX_QUERY_CHARS = 200


def explicit_search_query(text: str) -> str | None:
    """The query to search for when the user asks for a search, else None."""
    if not _TRIGGER.search(text):
        return None
    query = _FILLER.sub(" ", _TRIGGER.sub(" ", text))
    query = re.sub(r"\s+", " ", query).strip(" \t\n¿?¡!.,:;-")
    if len(query) < MIN_QUERY_CHARS:
        return None  # "búscalo" alone: the model knows from context what "it" is
    return query[:MAX_QUERY_CHARS]
