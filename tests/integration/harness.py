"""Helpers for integration tests against the real Core: people, orgs and service tokens are made
the way users and products make them (sign-up form, e-mailed code, OAuth code flow, client
credentials)."""

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import boto3
import httpx
from aiokafka import AIOKafkaConsumer
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from sqlalchemy import select

from resana_core.models import OAuthClient
from resana_core.runtime import Runtime
from resana_core.services import comms

ROOT = Path(__file__).resolve().parents[2]
MIRROR = os.environ.get("MIRROR", "mirror.gcr.io")
INTERNAL = "dev-secret"
STAFF_EMAIL = "staff@resana.test"
SMS_CALLBACK_SECRET = secrets.token_urlsafe(24)
S3_BUCKET = "resana-files"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class Mailpit:
    smtp_host: str
    smtp_port: int
    api: str

    async def code_for(self, email: str) -> str:
        async with httpx.AsyncClient(base_url=self.api) as http:
            for _ in range(50):
                found = (await http.get("/api/v1/search", params={"query": f"to:{email}"})).json()
                for message in found.get("messages") or []:
                    body = (await http.get(f"/api/v1/message/{message['ID']}")).json()
                    match = re.search(r"\b(\d{6})\b", body.get("Text") or "")
                    if match:
                        return match.group(1)
                await asyncio.sleep(0.2)
        raise AssertionError(f"no code was mailed to {email}")

    @contextlib.asynccontextmanager
    async def refusing(self, code: int = 550) -> AsyncIterator[None]:
        """Mailpit's SMTP server refuses every recipient with ``code`` while inside (its Chaos
        triggers), as a mail server answers for an address it does not have."""
        async with httpx.AsyncClient(base_url=self.api) as http:
            chaos = {"Recipient": {"ErrorCode": code, "Probability": 100}}
            answer = await http.put("/api/v1/chaos", json=chaos)
            assert answer.status_code == 200, answer.text
            try:
                yield
            finally:
                await http.put("/api/v1/chaos", json={})

    async def texts_to(self, address: str, *, wait: bool = True) -> list[dict[str, Any]]:
        """Every message Mailpit caught for ``address``, newest first, with its plain text."""
        async with httpx.AsyncClient(base_url=self.api) as http:
            for _ in range(50 if wait else 1):
                found = (await http.get("/api/v1/search", params={"query": f"to:{address}"})).json()
                messages = found.get("messages") or []
                if messages:
                    return [(await http.get(f"/api/v1/message/{m['ID']}")).json() for m in messages]
                await asyncio.sleep(0.2)
        return []


@dataclass(frozen=True)
class IdpPerson:
    email: str
    password: str
    name: str


@dataclass
class Dex:
    """A real OpenID Connect provider (Dex) that Core's upstream sign-in talks to."""

    issuer: str
    client_id: str
    client_secret: str
    people: dict[str, IdpPerson]


@dataclass
class Core:
    base_url: str
    rt: Runtime
    http: httpx.AsyncClient
    mailpit: Mailpit
    tokens: dict[str, str] = field(default_factory=dict)

    async def service_token(self, client_id: str, scope: str = "platform") -> str:
        key = f"{client_id}:{scope}"
        if key not in self.tokens:
            response = await self.http.post(
                "/oauth/token",
                data={"grant_type": "client_credentials", "scope": scope},
                auth=(client_id, f"{client_id}-dev-secret"),
            )
            if response.status_code != 200:
                response = await self.http.post(
                    "/oauth/token",
                    data={"grant_type": "client_credentials", "scope": scope},
                    auth=(client_id, INTERNAL),
                )
            assert response.status_code == 200, response.text
            self.tokens[key] = response.json()["access_token"]
        return self.tokens[key]

    async def deliver_mail(self) -> None:
        await comms.dispatch_due(self.rt)


@dataclass
class Person:
    user_id: str
    email: str
    browser: httpx.AsyncClient
    token: str
    org_id: str | None = None

    def auth(self, org: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}"}
        if org or self.org_id:
            headers["X-Resana-Org"] = str(org or self.org_id)
        return headers


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "no csrf field in the page"
    return match.group(1)


STAFF_SCOPE = "openid profile email platform core.admin"


async def sign_up(
    core: Core,
    name: str,
    *,
    client_id: str = "kadr-web",
    email: str | None = None,
    scope: str = "openid profile email",
) -> Person:
    """Sign up through the real web forms, confirm the mailed code and get an access token."""
    box = name.lower().replace(" ", ".")
    email = email or f"{box if box.isascii() else 'person'}.{secrets.token_hex(3)}@resana.test"
    browser = httpx.AsyncClient(base_url=core.base_url, follow_redirects=False)
    page = await browser.get("/signup")
    form = {
        "name": name,
        "email": email,
        "password": secrets.token_urlsafe(18) + "Aa1!",
        "csrf": _csrf(page.text),
        "accept": "yes",
    }
    sent = await browser.post("/signup", data=form)
    assert sent.status_code == 200, sent.text[:500]
    await core.deliver_mail()
    code = await core.mailpit.code_for(email)
    verified = await browser.post(
        "/signin/code/verify",
        data={"email": email, "code": code, "csrf": _csrf(sent.text), "purpose": "verify"},
    )
    assert verified.status_code in (302, 303), verified.text[:500]
    token = await authorize(core, browser, client_id, scope)
    me = (await browser.get("/platform/v1/me", headers={"Authorization": f"Bearer {token}"})).json()
    return Person(me["sub"] if "sub" in me else me["id"], email, browser, token)


async def authorize(
    core: Core,
    browser: httpx.AsyncClient,
    client_id: str,
    scope: str = "openid profile email",
    *,
    redirect: str | None = None,
) -> str:
    tokens = await authorize_tokens(core, browser, client_id, scope, redirect=redirect)
    return str(tokens["access_token"])


async def authorize_tokens(
    core: Core,
    browser: httpx.AsyncClient,
    client_id: str,
    scope: str = "openid profile email",
    *,
    redirect: str | None = None,
) -> dict[str, Any]:
    """The whole token answer of a code flow (access, id and, for web clients, refresh token).
    ``redirect`` for a client outside deploy/products (the test product's)."""
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    product = client_id.split("-")[0]
    spec = (
        {}
        if redirect
        else next(c for c in _manifest_clients(product) if c["client_id"] == client_id)
    )
    redirect = redirect or spec["redirect_uris"][0]
    public = spec.get("type") == "public" or client_id == core.rt.settings.copilot_client_id
    basic = None if public else (client_id, spec.get("dev_secret") or f"{client_id}-dev-secret")
    response = await browser.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "scope": scope,
            "state": "s",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert response.status_code in (302, 303), response.text[:500]
    code = parse_qs(urlparse(response.headers["location"]).query)["code"][0]
    token = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
            **({"client_id": client_id} if public else {}),
        },
        auth=basic if basic else httpx.USE_CLIENT_DEFAULT,
    )
    assert token.status_code == 200, token.text
    body: dict[str, Any] = token.json()
    return body


async def profile_auth(core: Core, browser: httpx.AsyncClient) -> dict[str, str]:
    """Personal profile editor with its own expressly granted test scope."""
    async with core.rt.sessionmaker() as session:
        client = await session.get_one(OAuthClient, "testprod-web")
    token = await authorize(
        core,
        browser,
        client.id,
        "openid profile email core.me:read core.network_profile:write",
        redirect=client.redirect_uris[0],
    )
    return {"Authorization": f"Bearer {token}"}


async def workspace_auth(core: Core, person: Person, org: str | None = None) -> dict[str, str]:
    """Headers of a token with the workspace scopes, which no Hire product's web client asks for:
    the test product's does, through the same sign-in and consent."""
    key = f"workspace:{person.user_id}"
    if key not in core.tokens:
        async with core.rt.sessionmaker() as session:
            client = await session.get_one(OAuthClient, "testprod-web")
        core.tokens[key] = await authorize(
            core,
            person.browser,
            client.id,
            "openid profile email core.me:read core.me:write core.jobs:read "
            "core.workspace:read core.workspace:write",
            redirect=client.redirect_uris[0],
        )
    return {**person.auth(org), "Authorization": f"Bearer {core.tokens[key]}"}


@dataclass
class StandIn:
    """Core's own bots on the stand-in Bot API (tests/stand_in_bot_api.py). Not the real ones."""

    base: str
    http: httpx.AsyncClient
    token: str

    async def says(self, provider: str, chat: int, text: str) -> None:
        """A person writes to Core's bot in their private chat."""
        await self.post(provider, {"message": {
            "message_id": 1, "chat": {"id": chat, "type": "private"},
            "from": {"id": chat, "is_bot": False, "first_name": "Sara"}, "text": text,
        }})  # fmt: skip

    async def post(self, provider: str, update: dict[str, Any]) -> None:
        body = {"provider": provider, "token": self.token, "update": update}
        (await self.http.post(f"{self.base}/_update", json=body)).raise_for_status()

    async def block(self, provider: str, chat: int, blocked: bool = True) -> None:
        body = {"provider": provider, "token": self.token, "chat_id": chat, "blocked": blocked}
        (await self.http.post(f"{self.base}/_block", json=body)).raise_for_status()

    async def sent(self, provider: str, chat: int) -> list[dict[str, Any]]:
        params = {"provider": provider, "token": self.token, "chat_id": str(chat)}
        return list((await self.http.get(f"{self.base}/_sent", params=params)).json()["result"])


async def link_chat(core: Core, bots: StandIn, person: Person, provider: str, chat: int) -> None:
    """Link a chat as a person does: the button on the page, then Start in the bot."""
    from resana_core.models import User
    from resana_core.services import comms, person_chats

    async with core.rt.sessionmaker() as session, session.begin():
        (await session.get_one(User, person.user_id)).locale = "en"  # the words tests look for
    csrf = _csrf((await person.browser.get("/account/notifications")).text)
    page = await person.browser.post(f"/account/chats/{provider}/link", data={"csrf": csrf})
    assert page.status_code == 200, page.text
    code = re.search(r"\?start=([\w-]+)", page.text)
    assert code
    await bots.says(provider, chat, f"/start {code[1]}")
    await person_chats.poll(core.rt)
    await comms.dispatch_due(core.rt)


def _manifest_clients(product: str) -> list[dict[str, Any]]:
    from resana_core import registry

    manifest = registry.load_file(ROOT / "deploy" / "products" / f"{product}.yaml")
    return [c.model_dump() for c in manifest.oidc_clients]


async def accept_invitation(core: Core, person: Person) -> None:
    """Open the invitation link Core mailed to ``person`` and press Accept on the real page."""
    await core.deliver_mail()
    for message in await core.mailpit.texts_to(person.email):
        found = re.search(
            r"https?://[^\s\]\)\"'<>]+/invitations/([A-Za-z0-9_-]+)", message.get("Text") or ""
        )
        if found:
            break
    else:
        raise AssertionError(f"no invitation was mailed to {person.email}")
    path = f"/invitations/{found.group(1)}"
    page = await person.browser.get(path)
    assert page.status_code == 200, page.text[:500]
    accepted = await person.browser.post(f"{path}/accept", data={"csrf": _csrf(page.text)})
    assert accepted.status_code in (302, 303), accepted.text[:500]


async def service(core: Core, client_id: str, org: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {await core.service_token(client_id)}"}
    if org:
        headers["X-Resana-Org"] = org
    return headers


async def new_org(core: Core, person: Person, name: str, *, install: bool = True) -> str:
    """An org created through the person's client (which installs that client's product). With
    ``install`` the owner then installs every registered product, so any product's service token
    may act in it; tests of installation itself pass ``install=False``."""
    response = await core.http.post("/platform/v1/orgs", json={"name": name}, headers=person.auth())
    assert response.status_code == 201, response.text
    person.org_id = str(response.json()["id"])
    if install:
        listed = await core.http.get("/platform/v1/products", headers=person.auth())
        assert listed.status_code == 200, listed.text
        for item in listed.json()["items"]:
            done = await core.http.put(
                f"/platform/v1/orgs/{person.org_id}/products/{item['id']}", headers=person.auth()
            )
            assert done.status_code in (200, 201), done.text
    return person.org_id


def blob_exists(minio: dict[str, str], key: str) -> bool:
    """Whether object storage (the MinIO fixture) still holds ``key``, asked of MinIO itself."""
    client = boto3.client(
        "s3",
        endpoint_url=minio["endpoint"],
        region_name="us-east-1",
        aws_access_key_id=minio["access_key"],
        aws_secret_access_key=minio["secret_key"],
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    try:
        client.head_object(Bucket=S3_BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey"):
            return False
        raise
    return True


async def answer_dsr(core: Core, dsr_id: str, products: list[str]) -> None:
    """Every product reports its part of a data request with its own service client, as products
    do (``POST /platform/v1/dsr/{id}/result``)."""
    for product in products:
        async with core.rt.sessionmaker() as session:
            clients = (
                await session.scalars(select(OAuthClient).where(OAuthClient.product == product))
            ).all()
        client = next(c for c in clients if c.secret_hash and c.kind == "service")
        token = await core.service_token(client.id)
        answered = await core.http.post(
            f"/platform/v1/dsr/{dsr_id}/result",
            json={"status": "completed", "summary": {"records": 0}},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert answered.status_code == 202, answered.text


async def kafka_event(
    bootstrap: str, topic: str, kind: str, match: dict[str, Any]
) -> dict[str, Any]:
    """The first CloudEvent of type ``kind`` on the Kafka ``topic`` whose data has ``match``."""
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap,
        group_id=f"test-{secrets.token_hex(4)}",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    await consumer.start()
    try:
        async with asyncio.timeout(60):
            async for record in consumer:
                event = json.loads(record.value or b"{}")
                data = event.get("data") or {}
                if event.get("type") == kind and all(data.get(k) == v for k, v in match.items()):
                    return dict(event)
    finally:
        await consumer.stop()
    raise AssertionError(f"no {kind} on {topic}")
