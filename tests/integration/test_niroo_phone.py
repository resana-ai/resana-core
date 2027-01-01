import secrets
from typing import Any

import pytest
from harness import Core, _csrf, _manifest_clients, authorize_tokens, sign_up

pytestmark = pytest.mark.integration

CLIENT = "niroo-web"
SCOPES = "openid profile phone offline_access niroo.hires:read"


async def _refresh(
    core: Core, tokens: dict[str, Any], *, scope: str | None = None
) -> dict[str, Any]:
    client = next(c for c in _manifest_clients("niroo") if c["client_id"] == CLIENT)
    data = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
    if scope:
        data["scope"] = scope
    response = await core.http.post("/oauth/token", data=data, auth=(CLIENT, client["dev_secret"]))
    assert response.status_code == 200
    return dict(response.json())


async def test_niroo_access_reports_phone_verification_only_with_phone_scope(core: Core) -> None:
    assert core.rt.settings.sms_provider == "smtp"
    owner = await sign_up(core, "Niroo Owner", client_id=CLIENT)
    browser = owner.browser
    try:
        tokens = await authorize_tokens(core, browser, CLIENT, SCOPES)
        before = await core.rt.keys.verify(tokens["access_token"])
        assert before["phone_number_verified"] is False
        assert "phone_number" not in before

        phone = f"0912{secrets.randbelow(10**7):07d}"
        page = await browser.get("/account/security")
        started = await browser.post(
            "/account/phone", data={"phone": phone, "csrf": _csrf(page.text)}
        )
        assert started.status_code in (302, 303)
        await core.deliver_mail()
        code = await core.mailpit.code_for(f"98{phone[1:]}@{core.rt.settings.sms_smtp_domain}")
        prompt = await browser.get("/account/security")
        confirmed = await browser.post(
            "/account/phone/verify", data={"code": code, "csrf": _csrf(prompt.text)}
        )
        assert confirmed.status_code in (302, 303)

        renewed = await _refresh(core, tokens)
        fresh = await authorize_tokens(core, browser, CLIENT, SCOPES)
        for issued in (renewed, fresh):
            claims = await core.rt.keys.verify(issued["access_token"])
            assert claims["sub"] == owner.user_id
            assert claims["phone_number_verified"] is True
            assert "phone_number" not in claims
            assert set(claims["scope"].split()) == set(before["scope"].split())

        narrowed = await _refresh(core, fresh, scope="openid profile")
        reduced = await core.rt.keys.verify(narrowed["access_token"])
        assert "phone" not in reduced["scope"].split()
        assert "phone_number_verified" not in reduced
        assert "phone_number" not in reduced

        profile = await browser.get("/account")
        cleared = await browser.post(
            "/account", data={"name": "Niroo Owner", "phone": "", "csrf": _csrf(profile.text)}
        )
        assert cleared.status_code in (302, 303)
        revoked = await _refresh(core, renewed)
        after = await core.rt.keys.verify(revoked["access_token"])
        assert after["phone_number_verified"] is False
    finally:
        await browser.aclose()
