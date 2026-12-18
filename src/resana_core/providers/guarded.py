"""Reading a public web address that a source or a person gave, without becoming a way into the
private network.

- https only, on port 443, without credentials in the address;
- every hop is resolved here and must point to public addresses only; the connection then goes to
  the address that was checked, so a second answer of the name server changes nothing;
- redirects are refused unless the caller allows them, and each one is checked like the first;
- the answer stops at a size and a time limit.
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

AGENT = "resana-core/2 (job search)"
TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests answer here instead of the network


class FetchError(Exception):
    """``code``: ``address`` (refused before connecting), ``redirect``, ``too_large``, ``slow``,
    ``busy`` (429), ``missing`` (404 or 410), ``denied`` (401 or 403) or ``unavailable``."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    status: int
    body: bytes
    etag: str | None
    type: str


async def resolve(host: str) -> list[str]:
    infos = await asyncio.to_thread(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return inner.is_global and not inner.is_multicast
    return ip.is_global and not ip.is_multicast


def check_address(url: str) -> str:
    """The host of an address that may be read; ``FetchError("address")`` otherwise."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FetchError("address", "not a web address") from exc
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme != "https" or not host or "\\" in url or any(ord(c) <= 32 for c in url):
        raise FetchError("address", "only https addresses can be read")
    if parts.username is not None or parts.password is not None or port not in (None, 443):
        raise FetchError("address", "no credentials or other ports in the address")
    return host


def _literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


async def _checked(host: str) -> str:
    try:
        async with asyncio.timeout(5):
            found = [host] if _literal(host) else await resolve(host)
    except TimeoutError as exc:
        raise FetchError("slow", "the name did not resolve in time") from exc
    except (OSError, UnicodeError) as exc:
        raise FetchError("address", "the name does not resolve") from exc
    if not found or not all(is_public(a) for a in found):
        raise FetchError("address", "the address is not public")
    return found[0]


async def fetch(
    url: str,
    *,
    hosts: frozenset[str] | None = None,
    params: dict[str, str] | None = None,
    etag: str | None = None,
    accept: str = "application/json",
    most: int = 2_000_000,
    seconds: float = 12,
    hops: int = 0,
) -> Page:
    """Read ``url``. ``hosts`` names the only hosts allowed; ``hops`` allows that many redirects."""
    if params:
        url = str(httpx.URL(url, params=params))
    try:
        async with asyncio.timeout(seconds):
            while True:
                host = check_address(url)
                if hosts is not None and host not in hosts:
                    raise FetchError("address", "not one of the source's hosts")
                page, onward = await _one(url, host, etag, accept, most, seconds)
                if page is not None:
                    return page
                if hops <= 0 or not onward:
                    raise FetchError("redirect", "the address sends to another one")
                hops -= 1
                url = urljoin(url, onward)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise FetchError("slow", "no complete answer in time") from exc
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise FetchError("unavailable", type(exc).__name__) from exc


async def _one(
    url: str, host: str, etag: str | None, accept: str, most: int, seconds: float
) -> tuple[Page | None, str | None]:
    address = await _checked(host)
    pinned = httpx.URL(url).copy_with(host=address)
    headers = {"Host": host, "User-Agent": AGENT, "Accept": accept}
    if etag:
        headers["If-None-Match"] = etag
    async with (
        httpx.AsyncClient(
            transport=TRANSPORT, timeout=seconds, follow_redirects=False, trust_env=False
        ) as client,
        client.stream("GET", pinned, headers=headers, extensions={"sni_hostname": host}) as answer,
    ):
        if answer.status_code in (301, 302, 303, 307, 308):
            return None, answer.headers.get("location")
        if answer.status_code == 304:
            return Page(url, 304, b"", etag, ""), None
        if answer.status_code != 200:
            codes = {404: "missing", 410: "missing", 429: "busy", 401: "denied", 403: "denied"}
            code = codes.get(answer.status_code, "unavailable")
            raise FetchError(code, f"HTTP {answer.status_code}")
        body = bytearray()
        async for piece in answer.aiter_bytes():
            body += piece
            if len(body) > most:
                raise FetchError("too_large", f"more than {most} bytes")
        kind = answer.headers.get("content-type", "")
        return Page(url, 200, bytes(body), answer.headers.get("etag"), kind), None
