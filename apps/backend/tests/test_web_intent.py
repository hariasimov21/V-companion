import pytest

from app.web.intent import explicit_search_query


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("Búscame cómo instalar codecs en Arch", "cómo instalar codecs en Arch"),
        ("busca en internet el precio de la RTX 5080 por favor", "el precio de la RTX 5080"),
        ("¿Puedes buscar cuándo sale Python 3.16?", "cuándo sale Python 3.16"),
        ("investiga qué es SearXNG", "qué es SearXNG"),
        ("look up the weather in Madrid", "the weather in Madrid"),
    ],
)
def test_explicit_requests_become_queries(text: str, query: str) -> None:
    assert explicit_search_query(text) == query


@pytest.mark.parametrize(
    "text",
    ["¿Qué buscas en la vida?", "no sé qué buscar", "Hola", "búscalo", "¿Cómo instalo docker?"],
)
def test_conversation_is_not_a_search_request(text: str) -> None:
    assert explicit_search_query(text) is None
