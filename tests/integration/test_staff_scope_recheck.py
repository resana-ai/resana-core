"""A real demotion must narrow active and renewable product and Core tokens."""

from typing import Any

import pytest
from harness import STAFF_SCOPE, Core, Person, authorize_tokens
from sqlalchemy import update
from test_account_erasure import _introspect

from resana_core.models import User
from resana_core.services import oauth

OPS = {"tajrobe.ops:read", "tajrobe.ops:write"}
NORMAL = "tajrobe.mentors:read"


async def _renew(core: Core, tokens: dict[str, Any]) -> dict[str, Any]:
    response = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "tajrobe-web",
            "refresh_token": tokens["refresh_token"],
        },
    )
    assert response.status_code == 200
    return dict(response.json())


async def _set_staff(core: Core, staff: Person, enabled: bool) -> None:
    async with core.rt.sessionmaker.begin() as db:
        await db.execute(update(User).where(User.id == staff.user_id).values(is_staff=enabled))


async def test_staff_demotion_strips_scopes_on_product_introspection_and_renewal(
    core: Core, staff: Person
) -> None:
    scope = "openid profile offline_access " + " ".join(sorted(OPS | {NORMAL}))
    tokens = await authorize_tokens(core, staff.browser, "tajrobe-web", scope)
    current = await _introspect(core, "tajrobe-api", tokens["access_token"])
    assert current["active"]
    assert set(current["scope"].split()) >= OPS
    await _set_staff(core, staff, False)
    try:
        narrowed = await _introspect(core, "tajrobe-api", tokens["access_token"])
        assert narrowed["active"]
        assert NORMAL in narrowed["scope"].split()
        assert not OPS.intersection(narrowed["scope"].split())
        renewed = await _renew(core, tokens)
        assert NORMAL in renewed["scope"].split()
        assert not OPS.intersection(renewed["scope"].split())
        claims = await core.rt.keys.verify(renewed["access_token"])
        assert not OPS.intersection(claims["scope"].split())
    finally:
        await _set_staff(core, staff, True)
    # Restoring a role later never expands a reduced refresh grant on its own.
    assert not OPS.intersection((await _renew(core, renewed))["scope"].split())


async def test_demoted_core_staff_loses_admin_but_keeps_profile(core: Core, staff: Person) -> None:
    tokens = await authorize_tokens(core, staff.browser, "kadr-web", STAFF_SCOPE)
    before = await _introspect(core, "kadr-web", tokens["refresh_token"], "refresh_token")
    assert "core.admin" in before["scope"].split()
    await _set_staff(core, staff, False)
    try:
        for key in ("access_token", "refresh_token"):
            current = await _introspect(core, "kadr-web", tokens[key], key)
            assert current["active"]
            assert "profile" in current["scope"].split()
            assert "core.admin" not in current["scope"].split()
    finally:
        await _set_staff(core, staff, True)


async def test_demotion_limits_delegation_from_an_older_product_grant(
    core: Core, staff: Person
) -> None:
    tokens = await authorize_tokens(
        core, staff.browser, "tajrobe-web", "openid tajrobe.ops:read " + NORMAL
    )
    claims = await core.rt.keys.verify(tokens["access_token"])

    async def delegated(scope: str) -> set[str]:
        async with core.rt.sessionmaker() as session:
            token = await oauth.exchange(
                session, core.rt, subject=claims, audience="tajrobe", scope=scope, actor={}
            )
        return set((await core.rt.keys.verify(token))["scope"].split())

    assert await delegated("tajrobe.ops:read") == {"tajrobe.ops:read"}
    await _set_staff(core, staff, False)
    try:
        assert await delegated("tajrobe.ops:read " + NORMAL) == {NORMAL}
        with pytest.raises(oauth.OAuthError) as blocked:
            await delegated("tajrobe.ops:read")
        assert blocked.value.error == "invalid_scope"
    finally:
        await _set_staff(core, staff, True)
