"""Core as the one OAuth 2.1 / OpenID Connect server, end to end on the running service.

People sign up through the real pages and authorize clients with a browser-like HTTP client that
follows the real forms; tokens are checked against the published JWKS. Nothing here signs a token
or holds a key of its own.
"""

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from harness import Core, Person, authorize, new_org, sign_up

from resana_core.mcp.gateway import Principal
from resana_core.models import Product
from resana_core.services import oauth

pytestmark = pytest.mark.integration

EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS = "urn:ietf:params:oauth:token-type:access_token"
LOOPBACK = "http://127.0.0.1:7777/callback"


async def _jwks(core: Core) -> jwt.PyJWKSet:
    keys = (await core.http.get("/.well-known/jwks.json")).json()
    return jwt.PyJWKSet.from_dict(keys)


async def _claims(core: Core, token: str, audience: str | None = None) -> dict[str, Any]:
    kid = jwt.get_unverified_header(token)["kid"]
    key = (await _jwks(core))[kid]
    return dict(
        jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            issuer=core.base_url,
            audience=audience,
            options={"verify_aud": audience is not None},
        )
    )


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _field(html: str, name: str) -> str:
    found = re.search(rf'name="{name}" value="([^"]*)"', html)
    assert found, f"no {name} field on the page"
    return found.group(1).replace("&amp;", "&")


async def _authorize(
    person: Person, client_id: str, *, scope: str, resource: str | None = None
) -> tuple[httpx.Response, str]:
    """Run /oauth/authorize in the person's browser, pressing Allow on the consent page."""
    verifier, challenge = _pkce()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": LOOPBACK,
        "scope": scope,
        "state": "st-1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if resource:
        params["resource"] = resource
    page = await person.browser.get("/oauth/authorize", params=params)
    if page.status_code == 200 and 'action="/oauth/consent"' in page.text:
        page = await person.browser.post(
            "/oauth/consent",
            data={
                "csrf": _field(page.text, "csrf"),
                "query": _field(page.text, "query"),
                "decision": "allow",
            },
        )
    return page, verifier


async def _register_mcp_client(core: Core) -> str:
    made = await core.http.post(
        "/oauth/register",
        json={
            "client_name": "Desktop MCP client",
            "redirect_uris": [LOOPBACK],
            "token_endpoint_auth_method": "none",
        },
    )
    assert made.status_code == 201, made.text
    return str(made.json()["client_id"])


async def test_discovery_and_jwks(core: Core) -> None:
    meta = (await core.http.get("/.well-known/openid-configuration")).json()
    assert meta["issuer"] == core.base_url
    assert EXCHANGE in meta["grant_types_supported"]
    assert meta["code_challenge_methods_supported"] == ["S256"]
    for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        assert meta[key].startswith(core.base_url)
    same = (await core.http.get("/.well-known/oauth-authorization-server")).json()
    assert same["token_endpoint"] == meta["token_endpoint"]
    keys = (await core.http.get(meta["jwks_uri"].removeprefix(core.base_url))).json()["keys"]
    assert keys
    assert all(k["kty"] == "RSA" and k["kid"] for k in keys)
    assert all("d" not in k for k in keys)


async def test_mcp_client_registers_gets_consent_and_a_resource_bound_token(core: Core) -> None:
    client_id = await _register_mcp_client(core)
    person = await sign_up(core, "Mcp User")
    mcp = f"{core.base_url}/mcp"
    answer, verifier = await _authorize(
        person, client_id, scope="openid offline_access kadr.*", resource=mcp
    )
    assert answer.status_code in (302, 303), answer.text[:400]
    back = parse_qs(urlparse(answer.headers["location"]).query)
    assert back["state"] == ["st-1"]
    assert back["iss"] == [core.base_url]
    issued = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": back["code"][0],
            "redirect_uri": LOOPBACK,
            "code_verifier": verifier,
            "client_id": client_id,
            "resource": mcp,
        },
    )
    assert issued.status_code == 200, issued.text
    tokens = issued.json()
    claims = await _claims(core, tokens["access_token"], audience=mcp)
    assert "resana" in claims["aud"]
    assert claims["sub"] == person.user_id
    assert claims["resana_actor"] == "agent"
    assert claims["act"]["sub"] == f"agt_{client_id}"
    me = await core.http.get(
        "/oauth/userinfo", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.json()["sub"] == person.user_id

    rotated = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert rotated.status_code == 200, rotated.text
    assert mcp in (await _claims(core, rotated.json()["access_token"], audience=mcp))["aud"]
    assert rotated.json()["refresh_token"] != tokens["refresh_token"]
    reused = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert reused.json()["error"] == "invalid_grant"
    family = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": rotated.json()["refresh_token"],
            "client_id": client_id,
        },
    )
    assert family.json()["error"] == "invalid_grant"  # reuse revoked the whole family

    replay = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": back["code"][0],
            "redirect_uri": LOOPBACK,
            "code_verifier": verifier,
            "client_id": client_id,
        },
    )
    assert replay.json()["error"] == "invalid_grant"  # and a replayed code revokes its tokens


async def test_unknown_resources_and_denied_consent_go_back_to_the_client(core: Core) -> None:
    client_id = await _register_mcp_client(core)
    person = await sign_up(core, "Careful User")
    answer, _ = await _authorize(
        person, client_id, scope="openid", resource="https://elsewhere.example/mcp"
    )
    assert answer.status_code in (302, 303)
    assert parse_qs(urlparse(answer.headers["location"]).query)["error"] == ["invalid_target"]

    verifier, challenge = _pkce()
    page = await person.browser.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": LOOPBACK,
            "scope": "openid",
            "state": "st-2",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert page.status_code == 200
    denied = await person.browser.post(
        "/oauth/consent",
        data={
            "csrf": _field(page.text, "csrf"),
            "query": _field(page.text, "query"),
            "decision": "deny",
        },
    )
    assert parse_qs(urlparse(denied.headers["location"]).query)["error"] == ["access_denied"]
    assert len(verifier) > 40


async def test_assistant_permissions_stay_private_during_client_consent(core: Core) -> None:
    """An outside MCP client can request ordinary reads but not private Copilot rights."""
    client_id = await _register_mcp_client(core)
    person = await sign_up(core, "Consent Review")
    resource = f"{core.base_url}/mcp"
    permitted = {"vitrin.resumes:read", "jooya.applications:read"}
    private = {
        "vitrin.facts:read",
        "vitrin.facts:write",
        "vitrin.imports:write",
        "jooya.applications:write",
        "jooya.settings:read",
        "jooya.settings:write",
    }
    info = (await core.http.get("/.well-known/oauth-protected-resource/mcp")).json()
    visible = set(info["scopes_supported"])
    assert permitted <= visible
    assert visible.isdisjoint(private)
    # The second request must still prompt after the first was rejected.
    for decision in ("deny", "allow"):
        verifier, challenge = _pkce()
        page = await person.browser.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": LOOPBACK,
                "scope": " ".join(["openid", *sorted(permitted | private)]),
                "state": decision,
                "resource": resource,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        assert page.status_code == 200
        assert "Desktop MCP client" in page.text
        assert "Read your résumés" in page.text or "دیدن رزومه‌های شما" in page.text
        assert (
            "See prepared and sent applications" in page.text
            or "دیدن درخواست‌های آماده" in page.text
        )
        result = await person.browser.post(
            "/oauth/consent",
            data={
                "query": _field(page.text, "query"),
                "csrf": _field(page.text, "csrf"),
                "decision": decision,
            },
        )
        assert result.status_code in (302, 303)
        back = parse_qs(urlparse(result.headers["location"]).query)
        assert back["state"] == [decision]
        if decision == "deny":
            assert back["error"] == ["access_denied"]
            assert "code" not in back
            continue
        issued = await core.http.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": back["code"][0],
                "redirect_uri": LOOPBACK,
                "code_verifier": verifier,
                "client_id": client_id,
                "resource": resource,
            },
        )
        assert issued.status_code == 200
        claims = await _claims(core, issued.json()["access_token"], audience=resource)
        assert claims["sub"] == person.user_id
        assert set(claims["scope"].split()) == {"openid", *permitted}


async def test_token_exchange_delegates_to_a_product(core: Core) -> None:
    person = await sign_up(core, "Delegating User")
    subject = person.token  # issued to kadr-web through the code flow
    exchanged = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": EXCHANGE,
            "subject_token": subject,
            "subject_token_type": ACCESS,
            "audience": "kadr",
        },
        auth=("kadr-web", "kadr-web-dev-secret"),
    )
    assert exchanged.status_code == 200, exchanged.text
    body = exchanged.json()
    assert body["issued_token_type"] == ACCESS
    claims = await _claims(core, body["access_token"], audience="kadr")
    assert claims["aud"] == ["kadr"]
    assert claims["sub"] == person.user_id
    assert claims["client_id"] == "resana-core"
    assert claims["azp"] == "kadr-web"
    assert claims["act"]["sub"] == "resana-core"
    assert claims["token_type"] == "exchanged"
    assert claims["exp"] - claims["iat"] == core.rt.settings.mcp_delegated_token_ttl

    again = await core.http.post(
        "/oauth/token",
        data={"grant_type": EXCHANGE, "subject_token": body["access_token"], "audience": "kadr"},
        auth=("kadr-web", "kadr-web-dev-secret"),
    )
    assert again.json()["error"] == "invalid_grant"
    stranger = await core.http.post(
        "/oauth/token",
        data={"grant_type": EXCHANGE, "subject_token": subject, "audience": "kadr"},
        auth=("fori-api", "fori-api-dev-secret"),
    )
    assert stranger.json()["error"] == "unauthorized_client"
    nowhere = await core.http.post(
        "/oauth/token",
        data={"grant_type": EXCHANGE, "subject_token": subject, "audience": "nowhere"},
        auth=("kadr-web", "kadr-web-dev-secret"),
    )
    assert nowhere.json()["error"] == "invalid_target"

    async with core.rt.sessionmaker() as session:
        inner = await oauth.exchange(
            session,
            core.rt,
            subject={"sub": person.user_id, "scope": "", "org_id": None, "act": {"sub": "agt_x"}},
            audience="kadr",
            scope=None,
            actor={"run": "run_1", "agent": "screener"},
        )
    nested = await _claims(core, inner, audience="kadr")
    assert nested["act"] == {
        "sub": "resana-core",
        "run": "run_1",
        "agent": "screener",
        "act": {"sub": "agt_x"},
    }
    assert nested["resana_actor"] == "agent"


async def _outside_token(core: Core, person: Person, scope: str) -> tuple[str, str]:
    """An app that registered itself, and the token the person allowed it: ``(client_id, token)``."""
    client_id = await _register_mcp_client(core)
    mcp = f"{core.base_url}/mcp"
    answer, verifier = await _authorize(person, client_id, scope=scope, resource=mcp)
    issued = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": parse_qs(urlparse(answer.headers["location"]).query)["code"][0],
            "redirect_uri": LOOPBACK,
            "code_verifier": verifier,
            "client_id": client_id,
            "resource": mcp,
        },
    )
    assert issued.status_code == 200, issued.text
    return client_id, str(issued.json()["access_token"])


async def test_an_outside_app_gets_only_the_products_it_was_allowed(core: Core) -> None:
    person = await sign_up(core, "Outside App User")
    await new_org(core, person, "Outside App Org")
    client_id, token = await _outside_token(core, person, "openid testprod.jobs:read")

    async def ask(audience: str, **form: str) -> httpx.Response:
        return await core.http.post(
            "/oauth/token",
            data={
                "grant_type": EXCHANGE,
                "client_id": client_id,
                "subject_token": token,
                "audience": audience,
                **form,
            },
        )

    held = await ask("testprod")
    assert held.status_code == 200, held.text
    assert held.json()["scope"] == "testprod.jobs:read"
    cases: list[tuple[str, dict[str, str]]] = [
        ("kadr", {}),
        ("kadr", {"scope": "kadr.jobs:read"}),
        ("testprod", {"scope": "testprod.offers:send"}),
    ]
    for audience, form in cases:
        refused = await ask(audience, **form)
        assert (refused.status_code, refused.json()["error"]) == (400, "invalid_scope"), audience
    _, bare = await _outside_token(core, person, "openid")
    async with core.rt.sessionmaker() as session:
        subject = await core.rt.keys.verify(bare)
        for scope in (None, "testprod.jobs:read"):  # a token without scopes is not a master key
            with pytest.raises(oauth.OAuthError) as none:
                await oauth.exchange(
                    session, core.rt, subject=subject, audience="testprod", scope=scope, actor={}
                )
            assert none.value.error == "invalid_scope"


async def test_cores_own_mcp_keeps_an_outside_app_to_its_products(
    core: Core, testprod: str
) -> None:
    person = await sign_up(core, "Outside Tool User")
    org = await new_org(core, person, "Outside Tool Org")
    client_id, _ = await _outside_token(core, person, "openid testprod.jobs:read")

    def caller(client: str, scope: str) -> Principal:
        return Principal(
            user_id=person.user_id, org_id=org, agent="agt_out", client_id=client, scope=scope
        )

    gateway = core.rt.ai.tools
    ours = {t.name for t in await gateway.tools(caller("kadr-web", ""))}
    assert "testprod.list_jobs" in ours  # and from here the list of tools is cached
    for outside in (caller(client_id, "openid"), caller("api-key:key_1", "core.workspace:read")):
        assert not [t.name for t in await gateway.tools(outside) if t.name.startswith("testprod.")]
        refused = await gateway.call(outside, "testprod.list_jobs", {})
        assert refused.status == "error"
        assert "no tool named" in str(refused.message)
    allowed = caller(client_id, "openid testprod.jobs:read")
    assert "testprod.list_jobs" in {t.name for t in await gateway.tools(allowed)}
    answer = await gateway.call(allowed, "testprod.list_jobs", {})
    assert answer.status == "ok", answer
    assert answer.result["token"]["scope"] == "testprod.jobs:read"  # not every agent scope

    # a tool whose scope the token lacks is not named, and the product still refuses the call
    assert "testprod.list_offers" in ours
    assert "testprod.list_offers" not in {t.name for t in await gateway.tools(allowed)}
    beyond = await gateway.call(allowed, "testprod.list_offers", {})
    assert beyond.status == "error"
    assert "insufficient_scope" in str(beyond.message or beyond.result)
    both = caller(client_id, "openid testprod.jobs:read testprod.offers:send")
    assert "testprod.list_offers" in {t.name for t in await gateway.tools(both)}
    assert (await gateway.call(both, "testprod.list_offers", {})).status == "ok"


async def test_our_own_web_app_gets_what_it_asks_for_and_no_more(core: Core) -> None:
    person = await sign_up(core, "Handover User")
    token = await authorize(core, person.browser, "separ-web")

    async def ask(audience: str, **form: str) -> httpx.Response:
        return await core.http.post(
            "/oauth/token",
            data={
                "grant_type": EXCHANGE,
                "client_id": "separ-web",
                "subject_token": token,
                "audience": audience,
                **form,
            },
        )

    one = await ask("jaryan", scope="jaryan.tracker:read")
    assert one.status_code == 200, one.text
    assert one.json()["scope"] == "jaryan.tracker:read"
    unknown = await ask("jaryan", scope="jaryan.everything:write")
    assert (unknown.status_code, unknown.json()["error"]) == (400, "invalid_scope")
    async with core.rt.sessionmaker() as session:
        vaght = await session.get_one(Product, "vaght")
    whole = await ask("vaght")  # our pages may name no scope: the agent scopes
    assert whole.status_code == 200, whole.text
    assert set(whole.json()["scope"].split()) == set(vaght.agent_scopes)


async def test_client_credentials_revocation_and_end_session(core: Core) -> None:
    mcp = f"{core.base_url}/mcp"
    service = await core.http.post(
        "/oauth/token",
        data={"grant_type": "client_credentials", "scope": "platform", "resource": mcp},
        auth=("kadr", "kadr-dev-secret"),
    )
    assert service.status_code == 200, service.text
    claims = await _claims(core, service.json()["access_token"], audience=mcp)
    assert claims["token_type"] == "service"
    assert "kadr" in claims["aud"]
    wrong = await core.http.post(
        "/oauth/token",
        data={"grant_type": "client_credentials", "resource": "https://elsewhere.example/api"},
        auth=("kadr", "kadr-dev-secret"),
    )
    assert wrong.json()["error"] == "invalid_target"
    bad_secret = await core.http.post(
        "/oauth/token", data={"grant_type": "client_credentials"}, auth=("kadr", "nope")
    )
    assert bad_secret.status_code == 401

    client_id = await _register_mcp_client(core)
    person = await sign_up(core, "Leaving User")
    answer, verifier = await _authorize(person, client_id, scope="openid offline_access")
    code = parse_qs(urlparse(answer.headers["location"]).query)["code"][0]
    tokens = (
        await core.http.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": LOOPBACK,
                "code_verifier": verifier,
                "client_id": client_id,
            },
        )
    ).json()
    revoked = await core.http.post(
        "/oauth/revoke", data={"token": tokens["refresh_token"], "client_id": client_id}
    )
    assert revoked.status_code == 200
    after = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": client_id,
        },
    )
    assert after.json()["error"] == "invalid_grant"

    out = await person.browser.get(
        "/oauth/logout",
        params={"post_logout_redirect_uri": LOOPBACK, "client_id": client_id, "state": "bye"},
    )
    assert out.status_code in (302, 303)
    assert out.headers["location"] == f"{LOOPBACK}?state=bye"
    signed_out = await person.browser.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": LOOPBACK,
            "scope": "openid",
            "code_challenge": _pkce()[1],
            "code_challenge_method": "S256",
        },
    )
    assert signed_out.headers["location"].startswith("/signin")


async def test_signing_keys_rotate_without_breaking_live_tokens(core: Core) -> None:
    person = await sign_up(core, "Rotating User")
    before = jwt.get_unverified_header(person.token)["kid"]
    kid = await core.rt.keys.rotate(
        grace=timedelta(minutes=30)
    )  # what `resana-core rotate-keys` runs
    assert kid != before
    published = {k["kid"] for k in (await core.http.get("/.well-known/jwks.json")).json()["keys"]}
    assert {before, kid} <= published
    still = await core.http.get("/platform/v1/me", headers=person.auth())
    assert still.status_code == 200, still.text
    fresh = await sign_up(core, "After Rotation")
    assert jwt.get_unverified_header(fresh.token)["kid"] == kid
    assert json.loads(base64.urlsafe_b64decode(fresh.token.split(".")[1] + "==")).get("sub")


@pytest.mark.anyio  # said here: the mark conftest.py adds comes too late for parameters
@pytest.mark.parametrize("method", ["none", "client_secret_post"])
async def test_an_outside_app_never_gets_a_scope_kept_for_our_assistant(
    core: Core, method: str
) -> None:
    """``tik.checks:write`` is ours alone, ``tik.credentials:read`` is open to outside apps."""
    kept, free = "tik.checks:write", "tik.credentials:read"
    made = await core.http.post(
        "/oauth/register",
        json={
            "client_name": "Outside app",
            "redirect_uris": [LOOPBACK],
            "token_endpoint_auth_method": method,
            "scope": f"openid {kept} {free} tik.no_such:thing",
        },
    )
    assert made.status_code == 201, made.text
    assert made.json()["scope"] == f"openid {free}"
    client = {k: made.json()[k] for k in ("client_id", "client_secret") if k in made.json()}
    person = await sign_up(core, "Outside User")
    wanted = f"openid offline_access {kept} tik.*"
    page = await person.browser.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client["client_id"],
            "redirect_uri": LOOPBACK,
            "scope": wanted,
            "code_challenge": _pkce()[1],
            "code_challenge_method": "S256",
        },
    )
    async with core.rt.sessionmaker() as session:
        tik = await session.get(Product, "tik")
    assert tik is not None
    told = {s["name"]: s["description_en"] for s in tik.scopes}
    assert told[free] in page.text
    assert told[kept] not in page.text
    answer, verifier = await _authorize(person, client["client_id"], scope=wanted)
    code = parse_qs(urlparse(answer.headers["location"]).query)["code"][0]
    issued = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": LOOPBACK,
            "code_verifier": verifier,
            **client,
        },
    )
    assert issued.status_code == 200, issued.text
    tokens = issued.json()
    assert free in tokens["scope"].split()
    assert kept not in tokens["scope"].split()
    again = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "scope": f"openid {free} {kept}",
            **client,
        },
    )
    assert again.status_code == 200, again.text
    assert kept not in again.json()["scope"].split()
    swapped = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": EXCHANGE,
            "subject_token": again.json()["access_token"],
            "audience": "tik",
            "scope": kept,
            **client,
        },
    )
    assert swapped.status_code == 400, swapped.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("saved", "requested", "expected"),
    [("fa", "de en-GB fa", "en"), ("en", "fa-IR en", "fa"), ("en", "de", "en")],
)
async def test_product_language_follows_sign_in_without_resetting_core_preferences(
    core: Core, saved: str, requested: str, expected: str
) -> None:
    _, challenge = _pkce()
    params = {
        "response_type": "code",
        "client_id": core.rt.settings.copilot_client_id,
        "redirect_uri": f"{core.base_url}/copilot/callback",
        "scope": "openid profile email",
        "state": "language+test/1",
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "ui_locales": requested,
    }
    async with httpx.AsyncClient(base_url=core.base_url) as browser:
        saved_page = await browser.get("/signin", params={"lang": saved})
        assert saved_page.status_code == 200
        assert browser.cookies["resana_locale"] == saved
        start = await browser.get("/oauth/authorize", params=params)
        assert start.status_code == 303
        assert "/signin?" in start.headers["location"]
        signin = await browser.get(start.headers["location"])
        assert signin.status_code == 200
        assert f'<html lang="{expected}"' in signin.text
        assert browser.cookies["resana_locale"] == saved
        target = _field(signin.text, "next")
        assert parse_qs(urlparse(target).query)["state"] == [params["state"]]
        signup = await browser.get("/signup", params={"next": target})
        assert signup.status_code == 200
        assert f'<html lang="{expected}"' in signup.text
        assert browser.cookies["resana_locale"] == saved
        # An explicit language switch takes priority through the rest of this
        # client round trip without dropping state or the original PKCE challenge.
        choice = "fa" if expected == "en" else "en"
        links = re.findall(r'href="(/signin\?[^"]+)"', signin.text)
        chosen = next(href.replace("&amp;", "&") for href in links if f"lang={choice}" in href)
        changed = await browser.get(chosen)
        assert f'<html lang="{choice}"' in changed.text
        switched = parse_qs(urlparse(_field(changed.text, "next")).query)
        assert switched == {k: [v] for k, v in {**params, "ui_locales": choice}.items()}
        assert browser.cookies["resana_locale"] == choice
