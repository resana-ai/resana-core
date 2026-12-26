"""Exercise real OAuth, tenant, PostgreSQL and connector routes, replacing Zoom HTTPS only."""

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from harness import Core, new_org, service, sign_up
from pydantic import SecretStr
from sqlalchemy import select

from resana_core.models.system import ZoomBooking
from resana_core.settings import ZoomAccount

pytestmark = pytest.mark.integration
API = "/platform/v1/connectors/zoom/"


async def test_managed_booking(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    host = await sign_up(core, "Ella")
    org = await new_org(core, host, "Scout")
    tenant = await new_org(core, host, "Other")
    headers = await service(core, "vaght-api", org)
    other = await service(core, "vaght-api", tenant)
    other_product = await service(core, "pazira-api", org)
    who = {"user_id": host.user_id}

    async def enabled() -> bool:
        r = await core.http.post(API + "availability", headers=headers, json=who)
        assert r.status_code == 200, r.text[:170]
        return bool(r.json()["enabled"])

    assert not await enabled()
    account = ZoomAccount(
        account_id="customer",
        client_id="app",
        client_secret=SecretStr("only for the transport"),
        hosts={host.user_id: "zoom_host"},
    )
    monkeypatch.setattr(core.rt.settings, "zoom_accounts", {org: account})
    assert await enabled()
    assert (
        await core.http.post(API + "availability", headers=other_product, json=who)
    ).status_code == 403
    assert not (await core.http.post(API + "availability", headers=other, json=who)).json()[
        "enabled"
    ]
    records: list[dict[str, Any]] = []
    deleted = []
    lose = False

    async def external(req: httpx.Request) -> httpx.Response:
        nonlocal lose
        if req.url.host == "zoom.us":
            assert req.url.path == "/oauth/token"
            assert req.headers["authorization"].startswith("Basic ")
            assert parse_qs(req.content.decode()) == {
                "grant_type": ["account_credentials"],
                "account_id": ["customer"],
            }
            return httpx.Response(200, json={"access_token": "provider-grant"})
        assert req.url.host == "api.zoom.us"
        assert req.headers["authorization"] == "Bearer provider-grant"
        if req.method == "POST":
            assert req.url.path == "/v2/users/zoom_host/meetings"
            body = json.loads(req.content)
            assert host.user_id not in str(body)
            assert host.email not in str(body)
            assert body["start_time"] == "2028-07-16T09:00:00Z"
            assert body["duration"] == 30
            assert body["settings"]["waiting_room"]
            assert not body["settings"]["join_before_host"]
            number = 9012345678 + len(records)
            event = {
                **body,
                "id": number,
                "host_id": "zoom_host",
                "join_url": f"https://us04web.zoom.us/j/{number}?pwd=onlytest",
                "start_url": "private-never-store",
            }
            records.append(event)
            await asyncio.sleep(0.04)
            if lose:
                lose = False
                raise httpx.ReadTimeout("test interruption")
            return httpx.Response(201, json=event)
        if req.method == "DELETE":
            deleted.append(req.url.path)
            return httpx.Response(204)
        assert req.method == "GET"
        if req.url.path.endswith("/meetings"):
            return httpx.Response(200, json={"meetings": records})
        assert req.url.path.endswith("/" + str(records[-1]["id"]))
        return httpx.Response(200, json=records[-1])

    async with httpx.AsyncClient(transport=httpx.MockTransport(external)) as http:
        monkeypatch.setattr(core.rt, "http", http)
        create = API + "create_meeting"
        cancel = API + "cancel_meeting"
        data = {
            **who,
            "request_id": "booking-one",
            "start": "2028-07-16T12:30:00+03:30",
            "end": "2028-07-16T09:30:00Z",
        }
        auth = {**headers, "Idempotency-Key": "booking-one"}
        assert (await core.http.post(create, headers=headers, json=data)).status_code == 422
        for invalid in (
            {"user_id": "nobody"},
            {"attendees": ["unknown"]},
            {"end": data["start"]},
            {"start": "2028-07-16T09:00"},
        ):
            assert (
                await core.http.post(create, headers=auth, json={**data, **invalid})
            ).status_code in (403, 422)
        first = await core.http.post(create, headers=auth, json=data)
        assert first.status_code == 200, first.text[:180]
        assert first.json() == {
            "meeting_id": str(records[0]["id"]),
            "join_url": records[0]["join_url"],
        }
        assert "private-never-store" not in first.text
        async with core.rt.sessionmaker() as session:
            row = await session.scalar(select(ZoomBooking).where(ZoomBooking.org_id == org))
            assert row
            assert row.sealed
            assert "onlytest" not in row.sealed
        assert (await core.http.post(create, headers=auth, json=data)).json() == first.json()
        assert (
            await core.http.post(create, headers=auth, json={**data, "end": "2028-07-16T09:31:00Z"})
        ).status_code == 409
        assert (
            await core.http.post(create, headers=auth, json={**data, "request_id": "changed"})
        ).status_code == 409
        assert len(records) == 1
        delete_auth = {**headers, "Idempotency-Key": "cancel-one"}
        remove = {**who, "request_id": "booking-one", "meeting_id": "1111222233"}
        assert (await core.http.post(cancel, headers=delete_auth, json=remove)).status_code == 409
        assert not deleted
        remove["meeting_id"] = first.json()["meeting_id"]
        for _ in range(2):
            assert (await core.http.post(cancel, headers=delete_auth, json=remove)).json() == {
                "cancelled": True
            }
        assert deleted == ["/v2/meetings/9012345678"]
        assert (await core.http.post(create, headers=auth, json=data)).status_code == 409
        lose = True
        auth["Idempotency-Key"] = "booking-two"
        data["request_id"] = "booking-two"
        assert (await core.http.post(create, headers=auth, json=data)).status_code == 503
        recovered = await core.http.post(create, headers=auth, json=data)
        assert recovered.status_code == 200, recovered.text[:180]
        assert recovered.json()["meeting_id"] == "9012345679"
        assert len(records) == 2
        assert (
            await core.http.post(
                cancel,
                headers={**headers, "Idempotency-Key": "cancel-two"},
                json={**who, "request_id": "booking-two"},
            )
        ).status_code == 200
        assert deleted[-1].endswith("/9012345679")
        assert (
            await core.http.delete(
                f"/platform/v1/orgs/{org}/products/vaght", headers=host.auth(org)
            )
        ).is_success
        assert (await core.http.post(create, headers=auth, json=data)).status_code == 403
        async with core.rt.sessionmaker() as session:
            assert (
                await session.scalar(select(ZoomBooking).where(ZoomBooking.org_id == org)) is None
            )
