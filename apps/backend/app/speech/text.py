"""Turns a chat reply into text worth reading aloud."""

import re
import unicodedata

_ACTIONS = re.compile(r"\*[^*]{0,200}\*")  # *se ríe*: narrated actions are not spoken
_MARKDOWN = re.compile(r"[*_`#>~|]")
# "Jejeje...", "ja, ja", "haha": the voice model cannot laugh, it reads the letters aloud.
# One repeated consonant, so real words such as "hijo" or "hoja" are safe.
_LAUGHTER = re.compile(
    r"(?P<comma>,\s*)?\b[aeiou]?(?P<j>[jh])(?P<v>[aeiouáéíóú])"
    r"(?:(?P=j)[aeiouáéíóú]|[\s,-]+(?P=j)(?P=v)\b)+(?:(?P=j)|h)?\b(?P<tail>[\s,.…]*)",
    re.IGNORECASE,
)
_EMPTY_MARKS = re.compile(r"¡\s*!+|¿\s*\?+")
_LOOSE_SPACE = re.compile(r"\s+(?=[,.;:!?…])|(?<=[¡¿])\s+")
_SPACES = re.compile(r"\s+")


def speakable_text(text: str) -> str:
    text = _ACTIONS.sub(" ", text)
    text = "".join(ch for ch in text if not _is_symbol(ch))
    text = _MARKDOWN.sub(" ", text)
    text = _LAUGHTER.sub(_without_laugh, text)
    text = _LOOSE_SPACE.sub("", _EMPTY_MARKS.sub(" ", text))
    return _SPACES.sub(" ", text).strip()


def _without_laugh(match: re.Match[str]) -> str:
    """Opening a sentence, its punctuation goes too; inside one, the punctuation stays."""
    before = match.string[: match.start()].rstrip()
    opens_sentence = not before or before[-1] in '.!?…¡¿:;(«"'
    return " " if opens_sentence else match["tail"] or " "


def _is_symbol(ch: str) -> bool:
    # Emojis and pictographs ("So"), variation selectors and joiners used inside emojis.
    return unicodedata.category(ch) == "So" or ch in "️‍"
