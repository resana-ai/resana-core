"""Web addresses people and products give us, before we store them or make them a link, and
identifiers that become a part of an address."""

import re
from typing import Any
from urllib.parse import urlsplit

from resana_core.errors import invalid

MOST = 500
_PART = re.compile(r"[A-Za-z0-9_.:-]{1,200}")
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_BAD = re.compile(r"[\s\\\x00-\x1f\x7f<>\"'`]")


def path_id(value: Any, field: str) -> str:
    """An identifier as one part of an address. ``x/../y`` or ``x?y=1`` would reach another route,
    and quoting does not help: a server may read ``%2F`` as ``/`` again."""
    text = value if isinstance(value, str) else str(value)
    if not _PART.fullmatch(text) or text in (".", ".."):
        raise invalid(f"{field}: this is not an identifier; use one a tool gave you", field=field)
    return text


def web_url(value: Any) -> str | None:
    """``value`` as an http(s) address with a host name, or None when it is not one.

    ``example.com`` becomes ``https://example.com``. Everything a browser could read as something
    else (``javascript:``, ``data:``, ``//host``, a name and password before the host) is None.
    """
    text = str(value or "").strip()
    if not text or len(text) > MOST or _BAD.search(text) or text.startswith("/"):
        return None
    bare = not _SCHEME.match(text)
    if bare:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        _ = parts.port  # ValueError for "javascript:alert(1)" read as a host and a port
        if ":" not in host:  # an IPv6 address has no name to check
            host.encode("idna")
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    if bare and "." not in host.strip("."):
        return None
    return text


def web_address(value: Any, field: str) -> str | None:
    """The address to store for ``field``; empty is None, anything we may not link to is 422."""
    if not str(value or "").strip():
        return None
    url = web_url(value)
    if url is None:
        raise invalid("enter a web address like https://example.com", field=field)
    return url
