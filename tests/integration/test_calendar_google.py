"""Browser, consent, encrypted storage and service dispatch. Replace only Google's HTTPS peer."""

import json
import os
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from harness import Core, _csrf, authorize, new_org, service, sign_up
from playwright.async_api import async_playwright
from pydantic import SecretStr

from resana_core.models import Connection
from resana_core.services.google_links import BUSY, CALLBACK, LIFETIME, WRITE

pytestmark = pytest.mark.integration
LINKS = "/platform/v1/connections"
CALL = "/platform/v1/connectors/google/"
TIME = {"start": "2027-02-08T10:00:00+00:00", "end": "2027-02-08T10:30:00+00:00"}


async def test_expired_google_consent_returns_an_actionable_status(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await sign_up(core, "Iris")
    await new_org(core, person, "Orchid")
    headers = {
        **person.auth(),
        "Authorization": "Bearer " + await authorize(core, person.browser, "vaght-web"),
    }
    monkeypatch.setattr(core.rt.settings, "google_calendar_client_id", "test-client")
    monkeypatch.setattr(
        core.rt.settings, "google_calendar_client_secret", SecretStr("unit test only")
    )
    payload = {"provider": "google", "kind": "google_calendar", "scopes": [BUSY]}
    started = await core.http.post(LINKS, json=payload, headers=headers)
    assert started.status_code == 201
    link = started.json()
    assert link["status"] == "pending"
    async with core.rt.sessionmaker() as session, session.begin():
        record = await session.get(Connection, link["id"])
        assert record
        record.created_at -= LIFETIME
    result = await core.http.get(LINKS + "?kind=google_calendar", headers=headers)
    assert result.status_code == 200
    assert [(row["id"], row["status"]) for row in result.json()["items"]] == [
        (link["id"], "expired")
    ]
    assert (await person.browser.get(link["authorize_url"])).status_code == 422
    retry = await core.http.post(LINKS, json=payload, headers=headers)
    assert retry.status_code == 201
    assert retry.json()["status"] == "pending"
    assert retry.json()["id"] != link["id"]


async def test_personal_calendar(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    person = await sign_up(core, "Ava")
    org = await new_org(core, person, "Atlas")
    other = await sign_up(core, "Other")
    headers = {
        **person.auth(),
        "Authorization": "Bearer " + await authorize(core, person.browser, "vaght-web"),
    }
    vaght = await service(core, "vaght-api", org)
    payload = {
        "provider": "google",
        "kind": "google_calendar",
        "scopes": [BUSY, WRITE],
        "return_to": "/fa/app/calendars",
    }
    assert (await core.http.post(LINKS, json=payload, headers=headers)).status_code == 503
    monkeypatch.setattr(core.rt.settings, "google_calendar_client_id", "test-client")
    monkeypatch.setattr(
        core.rt.settings, "google_calendar_client_secret", SecretStr("unit test only")
    )
    events: list[dict[str, Any]] = []
    refreshes = 0
    deleted = 0
    auth_scope = [BUSY, WRITE]

    def reply(req: httpx.Request) -> httpx.Response:
        nonlocal refreshes, deleted
        if req.url.host == "oauth2.googleapis.com":
            params = parse_qs(req.content.decode())
            if "refresh_token" in params:
                refreshes += 1
                assert params["refresh_token"] == ["rt-for-checks"]
                return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})
            assert len(params["code_verifier"][0]) >= 43
            return httpx.Response(
                200,
                json={
                    "access_token": "old",
                    "refresh_token": "rt-for-checks",
                    "expires_in": 3600,
                    "scope": " ".join(auth_scope),
                },
            )
        assert req.url.host == "www.googleapis.com"
        if req.headers["authorization"] == "Bearer old":
            return httpx.Response(401)
        assert req.headers["authorization"] == "Bearer new"
        if req.url.path.endswith("/freeBusy"):
            return httpx.Response(
                200, json={"calendars": {"primary": {"busy": [{**TIME, "summary": "hidden"}]}}}
            )
        if req.method == "POST":
            body = json.loads(req.content)
            assert req.url.params["conferenceDataVersion"] == "1"
            assert "attendees" not in body
            body.update(
                status="confirmed",
                etag='"one"',
                conferenceData={
                    "createRequest": {"status": {"statusCode": "success"}},
                    "conferenceSolution": {"key": {"type": "hangoutsMeet"}},
                    "entryPoints": [
                        {"entryPointType": "video", "uri": "https://meet.google.com/abc-defg-hij"}
                    ],
                },
            )
            events.append(body)
            return httpx.Response(200, json=body)
        assert req.url.path.endswith(events[0]["id"])
        if req.method == "GET":
            return httpx.Response(200, json=events[0])
        assert req.method == "DELETE"
        deleted += 1
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as external:
        monkeypatch.setattr(core.rt, "http", external)
        for change in (
            {"return_to": "https://outside.invalid/app/calendars"},
            {"scopes": ["not-calendar"]},
        ):
            assert (
                await core.http.post(LINKS, json={**payload, **change}, headers=headers)
            ).status_code == 422

        async def begin() -> tuple[str, dict[str, str]]:
            response = await core.http.post(
                LINKS, json={**payload, "scopes": auth_scope}, headers=headers
            )
            assert response.status_code == 201, response.text[:200]
            link = response.json()
            assert link["status"] == "pending"
            url = link["authorize_url"]
            assert (await other.browser.get(url)).status_code == 404
            html = await person.browser.get(url)
            assert html.status_code == 200
            assert (await person.browser.post(url, data={"csrf": "wrong"})).status_code == 403
            redirect = await person.browser.post(url, data={"csrf": _csrf(html.text)})
            assert redirect.status_code == 303
            target = urlsplit(redirect.headers["location"])
            assert target.netloc == "accounts.google.com"
            qs = parse_qs(target.query)
            assert qs["code_challenge_method"] == ["S256"]
            assert qs["access_type"] == ["offline"]
            assert qs["scope"] == [" ".join(auth_scope)]
            assert qs["redirect_uri"] == [core.base_url + CALLBACK]
            if os.getenv("CALENDAR_CAPTURE") and len(auth_scope) == 2:
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch()
                    ctx = await browser.new_context()
                    await ctx.add_cookies(
                        [
                            {"name": k, "value": v, "url": core.base_url}
                            for k, v in person.browser.cookies.items()
                        ]
                    )
                    pg = await ctx.new_page()
                    for suffix, lang, width in [
                        ("", "fa", 1440),
                        ("-mobile", "fa", 390),
                        ("-en", "en", 1440),
                    ]:
                        await pg.set_viewport_size({"width": width, "height": 900})
                        r = await pg.goto(url + "?lang=" + lang)
                        assert r
                        assert r.ok
                        await pg.evaluate("document.fonts.ready")
                        await pg.wait_for_timeout(300)
                        assert await pg.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        )
                        await pg.screenshot(
                            path=os.environ["CALENDAR_CAPTURE"] + "/core-google" + suffix + ".png",
                            animations="disabled",
                        )
                    await pg.goto(f"{core.base_url}/orgs/{org}/integrations?lang=fa")
                    for brand in ("telegram", "bale", "eitaa"):
                        await pg.locator("#provider").select_option(brand)
                        image = pg.locator(".provider-pick img:visible")
                        assert await image.get_attribute("data-messenger") == brand
                        await image.evaluate("img=>img.decode()")
                    assert await pg.locator("#bot_token").get_attribute("type") == "password"
                    for size, suffix in [(1440, ""), (390, "-mobile")]:
                        await pg.set_viewport_size({"width": size, "height": 960})
                        assert await pg.locator(".calendar-entry h2").first.evaluate(
                            "el=>el.getBoundingClientRect().width>230"
                        )
                        assert await pg.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        )
                        await pg.screenshot(
                            path=os.environ["CALENDAR_CAPTURE"]
                            + "/core-integrations"
                            + suffix
                            + ".png",
                            full_page=True,
                            animations="disabled",
                        )
                    await browser.close()
            return link["id"], {"state": qs["state"][0], "code": "synthetic"}

        key, params = await begin()
        args = {**TIME, "connection_id": key, "user_id": person.user_id, "calendar_id": "primary"}

        async def busy() -> httpx.Response:
            return await core.http.post(CALL + "free_busy", json=args, headers=vaght)

        before = await busy()
        assert before.status_code == 409, before.text[:200]
        bad = await person.browser.get(
            CALLBACK, params={**params, "state": params["state"] + "bad"}
        )
        assert bad.status_code == 422
        assert (await other.browser.get(CALLBACK, params=params)).status_code == 404
        done = await person.browser.get(CALLBACK, params=params)
        assert done.status_code == 303, done.text[:300]
        assert done.headers["location"].endswith("/fa/app/calendars")
        assert (await person.browser.get(CALLBACK, params=params)).status_code == 422
        read = await busy()
        assert read.status_code == 200, read.text[:300]
        assert "hidden" not in read.text
        assert refreshes == 1
        assert (await busy()).status_code == 200
        assert refreshes == 1
        views = await core.http.get(LINKS + "?kind=google_calendar", headers=headers)
        assert views.json()["items"][0]["status"] == "active"
        assert "rt-for-checks" not in views.text
        assert key not in (await core.http.get(LINKS, headers=headers)).text
        async with core.rt.sessionmaker() as session:
            record = await session.get(Connection, key)
            assert record
            assert record.secret_sealed
            assert "rt-for-checks" not in record.secret_sealed
        assert (
            await core.http.post(
                CALL + "free_busy", json={**args, "user_id": other.user_id}, headers=vaght
            )
        ).status_code == 404
        post = {**args, "summary": "Hiring panel", "request_id": "meet-one", "meet": True}
        writes = {**vaght, "Idempotency-Key": "first-meeting"}
        assert (
            await core.http.post(CALL + "create_event", json=post, headers=vaght)
        ).status_code == 422
        for _ in range(2):
            result = await core.http.post(CALL + "create_event", json=post, headers=writes)
            assert result.status_code == 200, result.text[:180]
            assert result.json()["meet_link"] == "https://meet.google.com/abc-defg-hij"
        assert len(events) == 1
        cancel = await core.http.post(
            CALL + "cancel_event",
            json={**args, "event_id": events[0]["id"]},
            headers={**writes, "Idempotency-Key": "cancel-one"},
        )
        assert cancel.status_code == 200, cancel.text[:190]
        assert deleted == 1
        assert (await core.http.delete(LINKS + "/" + key, headers=headers)).status_code == 204
        assert (await busy()).status_code == 404
        assert (
            await core.http.post(CALL + "create_event", json=post, headers=writes)
        ).status_code == 404
        auth_scope.pop()
        key, params = await begin()
        assert (await person.browser.get(CALLBACK, params=params)).status_code == 303
        args["connection_id"] = key
        assert (await busy()).status_code == 200
        assert (
            await core.http.post(
                CALL + "create_event", json={**post, "connection_id": key}, headers=writes
            )
        ).status_code == 403
        assert len(events) == 1
        assert (
            await core.http.delete(f"/platform/v1/orgs/{org}/products/vaght", headers=person.auth())
        ).is_success
        assert (await busy()).status_code == 403
        async with core.rt.sessionmaker() as session:
            record = await session.get(Connection, key)
            assert record
            assert record.secret_sealed is None
