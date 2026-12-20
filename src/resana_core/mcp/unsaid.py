"""What a call leaves out. A yes must cover what really happens, so before a person is asked, the
defaults of the tool's schema are written into the call, and the card marks them as not given."""

import re
from typing import Any

# what models write into a field they have nothing for
_NOTHING = re.compile(r"[?؟.…_\-–—]+|n/?a|null|none|nil|undefined", re.IGNORECASE)


def _parts(schema: dict[str, Any]) -> list[dict[str, Any]]:
    out = [schema]
    for part in (schema.get("anyOf") or []) + (schema.get("oneOf") or []):
        if isinstance(part, dict):
            out += _parts(part)
    return out


def _choices(schema: dict[str, Any]) -> list[Any]:
    return [
        c
        for part in _parts(schema)
        for c in [*(part.get("enum") or []), *([part["const"]] if "const" in part else [])]
    ]


def _may_be(schema: dict[str, Any], kind: str) -> bool:
    kinds = {k for p in _parts(schema) for k in _listed(p.get("type"))}
    return kind in kinds or not kinds


def _listed(kind: Any) -> list[str]:
    return list(kind) if isinstance(kind, list) else [kind] if kind else []


def _empties(name: str, schema: dict[str, Any]) -> bool:
    """Whether ``""`` can be meant in a change: it empties a free text the person has written."""
    strict = ("format", "pattern", "minLength", "enum", "const")
    return (
        _may_be(schema, "string")
        and not name.endswith(("_id", "_ref", "_at"))
        and not any(p.get(key) for p in _parts(schema) for key in strict)
    )


def _given(name: str, value: Any, field: dict[str, Any], *, needed: bool, change: bool) -> bool:
    if value is None:
        return needed or _may_be(field, "null")
    if not isinstance(value, str) or value in _choices(field):
        return True
    if not value.strip():
        return needed or (change and _empties(name, field))
    return not _NOTHING.fullmatch(value.strip())


def said(
    schema: dict[str, Any] | None, args: dict[str, Any], *, change: bool = True
) -> dict[str, Any]:
    """The arguments without fields that hold nothing: ``?``, ``"null"``, ``"none"``, ``""``, or
    null where the tool takes none. ``""`` stays where a change can mean "make it empty", so that
    nobody is told a text was removed when it was not."""
    properties = (schema or {}).get("properties") or {}
    required = (schema or {}).get("required") or []
    out = {}
    for name, value in args.items():
        field = properties.get(name)
        if not isinstance(field, dict):
            out[name] = value
        elif isinstance(value, dict) and field.get("properties"):
            out[name] = said(field, value, change=change)
        elif _given(name, value, field, needed=name in required, change=change):
            out[name] = value
    return out


def narrowing(schema: dict[str, Any] | None) -> tuple[str, ...]:
    """The inputs of a tool with which a caller can ask for less."""
    required = (schema or {}).get("required") or []
    names = list((schema or {}).get("properties") or {})
    return tuple([n for n in names if n not in required] or names)[:12]


def missing(schema: dict[str, Any] | None, args: dict[str, Any]) -> str:
    """What the call still needs before a person is asked about it, for the model to read."""
    names = [n for n in (schema or {}).get("required") or [] if args.get(n) is None]
    if not names:
        return ""
    return f"{', '.join(names)}: needed. Take it from what the person said, or ask them."


def filled(
    schema: dict[str, Any] | None, args: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The arguments with the schema's defaults for the fields left out, and those fields:
    ``known`` when the default is in the schema (and now in the arguments), else only the name."""
    out, left = dict(args), []
    for name, field in ((schema or {}).get("properties") or {}).items():
        if args.get(name) is not None or not isinstance(field, dict):
            continue
        if field.get("default") is not None:
            out[name] = field["default"]
            left.append({"field": name, "known": True})
        else:
            left.append({"field": name, "known": False})
    return out, left


# what changes an address when an identifier becomes a part of it
_TURNS = re.compile(r"[/\\?#%\s\x00-\x1f\x7f]")


def _named_id(name: str) -> bool:
    return name in ("id", "ids") or name.endswith(("_id", "_ids"))


def strange(schema: dict[str, Any] | None, args: dict[str, Any], where: str = "") -> str:
    """Why an identifier in the call is none, before anyone is asked about it: ``x/../y`` could
    make the product reach another route than the one that was approved. A field is an identifier
    when the schema names it ``id`` or ``…_id``; a ``pattern`` of its own then decides. Text is
    never looked at, and the product still checks what it builds an address from."""
    for name, field in ((schema or {}).get("properties") or {}).items():
        value = args.get(name)
        if value is None or not isinstance(field, dict):
            continue
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict):
                for part in _parts(field):
                    inner = part.get("items") if isinstance(value, list) else part
                    if isinstance(inner, dict) and (why := strange(inner, item, f"{where}{name}.")):
                        return why
            elif isinstance(item, str) and not _fits(name, item, field):
                return f"{where}{name}: this is not an identifier; use one a tool gave you"
    return ""


def _fits(name: str, value: str, field: dict[str, Any]) -> bool:
    if not _named_id(name):
        return True
    parts = _parts(field)
    parts += [p["items"] for p in parts if isinstance(p.get("items"), dict)]
    patterns = [p["pattern"] for p in parts if isinstance(p.get("pattern"), str)]
    if patterns:
        try:
            return "\n" not in value and any(re.search(p, value) for p in patterns)
        except re.error:  # written for another language's expressions: the product decides
            return True
    if any(p.get("enum") or p.get("format") for p in parts):
        return True
    return value not in ("", ".", "..") and not _TURNS.search(value)
