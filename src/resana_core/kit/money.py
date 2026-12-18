"""Amounts written out ("۲۵ میلیون تومان"), so that a person approving a call sees a salary of 25
instead of 25,000,000 before it leaves."""

import re
from typing import Any

from resana_core.kit.text import to_ascii_digits, to_fa_digits

_MONEY = re.compile(
    r"(?:^|_)(?:toman|irt|irr|rial|salary|salaries|pay|wage|budget|price|amount|fee|cost|bonus"
    r"|compensation|allowance)(?:_|$)"
)
_NUMBER = re.compile(r"\d[\d,٬]*(?:\.\d+)?")
_SCALES = (
    (10**12, "هزار میلیارد", "trillion"),
    (10**9, "میلیارد", "billion"),
    (10**6, "میلیون", "million"),
    (10**3, "هزار", "thousand"),
)
_UNITS = {
    "toman": ("تومان", "toman"),
    "irt": ("تومان", "toman"),
    "tmn": ("تومان", "toman"),
    "rial": ("ریال", "rial"),
    "irr": ("ریال", "rial"),
    "usd": ("دلار", "US dollars"),
    "eur": ("یورو", "euros"),
}
MOST = 12  # lines on one card


def spoken(amount: int, locale: str) -> str:
    """25500000 as ``۲۵ میلیون و ۵۰۰ هزار`` or ``25 million 500 thousand``."""
    fa = locale == "fa"
    parts = []
    rest = abs(amount)
    for size, name_fa, name_en in _SCALES:
        count, rest = divmod(rest, size)
        if count:
            parts.append(f"{count} {name_fa if fa else name_en}")
    if rest or not parts:
        parts.append(str(rest))
    text = (" و " if fa else " ").join(parts)
    text = to_fa_digits(text) if fa else text
    return text if amount >= 0 else f"{'منفی' if fa else 'minus'} {text}"


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _unit(name: str, beside: dict[str, Any]) -> tuple[str, str] | None:
    for word in reversed(_snake(name).split("_")):
        if word in _UNITS:
            return _UNITS[word]
    for key in ("currency", "unit", "salary_currency", "pay_currency"):
        value = str(beside.get(key) or "").strip().lower()
        if value in _UNITS:
            return _UNITS[value]
    return None


def _number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return int(value) if value == int(value) else None
    text = to_ascii_digits(str(value)).strip()
    if isinstance(value, str) and _NUMBER.fullmatch(text) and "." not in text:
        return int(re.sub(r"[,٬]", "", text))
    return None


def amounts(payload: Any) -> list[dict[str, str]]:
    """Every amount of money in a call's values: ``field`` (the top one), ``name`` (the full
    path) and the amount in words with its unit, in ``fa`` and ``en``."""
    out: list[dict[str, str]] = []

    def walk(value: Any, path: list[str], money: bool, beside: dict[str, Any]) -> None:
        if len(out) >= MOST or len(path) > 6:
            return
        if isinstance(value, dict):
            for key, inner in value.items():
                named = bool(_MONEY.search(_snake(str(key))))
                # inside "salary": {"min": …} every bound is money; a "currency" is text anyway
                walk(inner, [*path, str(key)], named or money, {**beside, **value})
        elif isinstance(value, list):
            for inner in value:
                walk(inner, path, money, beside)
        elif money and path and (number := _number(value)) is not None:
            unit = next((u for name in reversed(path) if (u := _unit(name, {}))), None)
            unit = unit or _unit("", beside)
            fa, en = unit or ("(واحد پول نوشته نشده)", "(no currency given)")
            out.append(
                {
                    "field": path[0],
                    "name": ".".join(path),
                    "fa": f"{spoken(number, 'fa')} {fa}",
                    "en": f"{spoken(number, 'en')} {en}",
                }
            )

    if isinstance(payload, dict):
        walk(payload, [], False, {})
    return out
