"""How a search compares words: in the database, over every row, the same for both ways to write
a Persian letter, a digit, a capital or a half-space."""

from typing import Any

from sqlalchemy import ColumnElement, and_, false, func, or_

from resana_core.kit.text import fold, search_key

WORDS = 6


def folded(column: Any) -> ColumnElement[str]:
    return func.platform.fold(column)


def words(q: str) -> list[str]:
    return [w for w in (fold(part) for part in search_key(q).split()) if w][:WORDS]


def has(q: str, *columns: Any) -> ColumnElement[bool]:
    """Every word of ``q`` stands in one of the columns, as a whole or as a part of a word."""
    terms = words(q)
    if not terms or not columns:
        return false()
    return and_(
        *(or_(*(folded(c).contains(word, autoescape=True) for c in columns)) for word in terms)
    )
