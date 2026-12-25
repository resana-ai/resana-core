"""Exercise the packaged Hire catalogue on a fresh Core, including paid renewal boundaries."""

import asyncio
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from harness import Core, new_org, service, sign_up
from sqlalchemy import select

from resana_core.errors import ProblemError
from resana_core.models import OutboxEvent, Payment, Subscription, User
from resana_core.providers.payments import Zarinpal
from resana_core.services import billing

V1 = "/platform/v1"


async def test_kadr_existing_reservations_count_toward_upgraded_capacity(core: Core) -> None:
    owner = await sign_up(core, "Hiring desk")
    org = await new_org(core, owner, "Screening")
    auth = await service(core, "kadr", org)

    async def limits() -> dict[str, Any]:
        r = await core.http.get(V1 + "/entitlements", params={"org_id": org}, headers=auth)
        assert r.status_code == 200
        return dict(r.json())

    assert (await limits())["plan_id"] == "kadr-free"

    async def hold(key: str, quantity: int) -> int:
        res = await core.http.post(
            V1 + "/usage/reservations",
            headers={**auth, "Idempotency-Key": key},
            json={"org_id": org, "unit": "ai_screening", "quantity": quantity},
        )
        return res.status_code

    assert await hold("first", 99) == 201
    assert sorted(await asyncio.gather(*(hold("last" + str(i), 1) for i in range(5)))) == [
        201,
        402,
        402,
        402,
        402,
    ]
    assert (await limits())["reserved"]["ai_screening"] == 100
    async with core.rt.sessionmaker() as session, session.begin():
        await billing.change_plan(
            session,
            org_id=org,
            product="kadr",
            plan_id="kadr-team",
            actor={"type": "user", "id": owner.user_id},
        )
    assert (await limits())["limits"]["ai_screenings_month"] == 1000
    assert await hold("rest", 900) == 201
    assert await hold("over", 1) == 402
    await owner.browser.aclose()


async def test_packaged_catalogues_are_visible_and_ahanroba_expires_without_a_free_grant(
    core: Core,
) -> None:
    owner = await sign_up(core, "Plan administrator")
    org = await new_org(core, owner, "Compare plans")

    async def visible(name: str) -> dict[str, Any]:
        result = await core.http.get(V1 + "/plans", params={"product": name})
        assert result.status_code == 200
        return {it["id"]: it for it in result.json()["items"]}

    kadr = await visible("kadr")
    assert set(kadr) == {"kadr-free", "kadr-team", "kadr-growth"}
    assert kadr["kadr-team"]["price_year_irr"] == 374_400_000
    assert kadr["kadr-growth"]["price_year_irr"] == 950_400_000
    niroo = await visible("niroo")
    assert niroo["niroo-project"]["price_once_irr"] == 14_900_000
    assert niroo["niroo-extension"]["price_once_irr"] == 7_450_000
    assert niroo["niroo-plus"]["price_month_irr"] == 34_900_000
    assert niroo["niroo-plus"]["limits"]["concurrent_projects"] == 3
    aha = await visible("ahanroba")
    assert set(aha) == {"ahanroba-recruiter", "ahanroba-agency"}
    assert aha["ahanroba-agency"]["min_seats"] == 3
    assert aha["ahanroba-agency"]["price_year_irr"] == 758_400_000
    assert aha["ahanroba-recruiter"]["price_year_irr"] == 470_400_000
    auth = await service(core, "ahanroba-api", org)

    async def access() -> dict[str, Any]:
        r = await core.http.get(V1 + "/entitlements", params={"org_id": org}, headers=auth)
        assert r.status_code == 200
        return dict(r.json())

    original = await access()
    assert original["plan"] is None
    assert original["seats"] == 0
    assert all(value == 0 for value in original["entitlements"].values())
    async with core.rt.sessionmaker() as s, s.begin():
        await billing.change_plan(
            s,
            org_id=org,
            product="ahanroba",
            plan_id="ahanroba-agency",
            actor={"type": "user", "id": owner.user_id},
            seats=4,
            paid_until=datetime.now(UTC) + timedelta(days=10),
        )
    now = await access()
    assert (now["plan"], now["seats"]) == ("agency", 4)
    assert now["entitlements"]["ahanroba:network_views_per_month"] == 1000
    async with core.rt.sessionmaker() as s, s.begin():
        sub = await s.get_one(Subscription, (org, "ahanroba"))
        sub.current_period_end = datetime.now(UTC) - timedelta(minutes=5)
    ended = await access()
    assert ended["plan"] is None
    assert ended["status"] == "inactive"
    assert ended["entitlements"] == original["entitlements"]
    assert (await access())["seats"] == 0
    await owner.browser.aclose()


async def test_verified_item_and_seat_receipts_replay_and_renew(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the merchant socket is intercepted, so this exercises Core without charging anyone."""
    person = await sign_up(core, "Finance administrator")
    org = await new_org(core, person, "Hiring projects")
    quoted: dict[str, int] = {}
    verified: list[str] = []

    def payment_server(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.host == "sandbox.zarinpal.com"
        if request.url.path.endswith("/request.json"):
            authority = secrets.token_hex(18)
            quoted[authority] = body["amount"]
            return httpx.Response(200, json={"data": {"code": 100, "authority": authority}})
        authority = body["authority"]
        assert body["amount"] == quoted[authority]
        verified.append(authority)
        return httpx.Response(200, json={"data": {"code": 100, "ref_id": len(verified)}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(payment_server)) as client:
        monkeypatch.setattr(core.rt, "payments", Zarinpal(client, "trial", sandbox=True))

        async def checkout(name: str, amount: int) -> tuple[str, str]:
            async with core.rt.sessionmaker() as s, s.begin():
                receipt = await billing.start_item_checkout(
                    s,
                    core.rt,
                    org_id=org,
                    product="niroo",
                    item=name,
                    amount_irr=amount,
                    return_url="http://localhost:8080/settings/billing",
                    created_by=person.user_id,
                )
                assert receipt.authority
                return receipt.id, receipt.authority

        for item, amount in (("project", 1), ("other", 34900000), ("extension", 14900000)):
            with pytest.raises(ProblemError) as denied:
                await checkout(item, amount)
            assert denied.value.status == 422
        assert not quoted

        async def pay(receipt: tuple[str, str]) -> None:
            async with core.rt.sessionmaker() as s, s.begin():
                paid = await billing.finish_checkout(
                    s, core.rt, payment_id=receipt[0], authority=receipt[1], status="OK"
                )
                assert paid.status == "paid"
                assert paid.verified_at

        async def terms(product: str) -> dict[str, Any]:
            async with core.rt.sessionmaker() as s:
                return await billing.entitlements(s, org, product)

        assert (await terms("niroo"))["limits"]["screened_candidates"] == 20
        for item, amount in (("project", 14900000), ("extension", 7450000)):
            await pay(await checkout(item, amount))
            assert (await terms("niroo"))["plan"] == "free"
        first = await checkout("plus", 34900000)
        second = await checkout("plus", 34900000)
        await asyncio.gather(pay(first), pay(first), pay(second))
        assert len(verified) == 4
        plus = await terms("niroo")
        assert plus["plan"] == "plus"
        assert plus["billing_period"] == "month"
        until = datetime.fromisoformat(plus["current_period_end"])
        assert timedelta(days=59) < until - datetime.now(UTC) <= timedelta(days=60)
        async with core.rt.sessionmaker() as s:
            events = await s.scalars(select(OutboxEvent).where(OutboxEvent.key == org + ":niroo"))
            receipts = [
                ev.payload["data"]
                for ev in events
                if ev.payload["data"].get("reason") == "purchase"
            ]
            assert len(receipts) == 4
            assert sorted(r["amount_irr"] for r in receipts) == [
                7450000,
                14900000,
                34900000,
                34900000,
            ]
            assert (
                max(r["current_period_end"] for r in receipts if r["item"] == "plus")
                == plus["current_period_end"]
            )

        async def buy(seats: int) -> tuple[str, str]:
            async with core.rt.sessionmaker() as s, s.begin():
                account = await s.get_one(User, person.user_id)
                url = await billing.start_checkout(
                    s,
                    core.rt,
                    org_id=org,
                    product="ahanroba",
                    plan_id="ahanroba-agency",
                    period="year",
                    seats=seats,
                    user=account,
                )
                authority = url.rsplit("/", 1)[-1]
                payment = await s.scalar(select(Payment).where(Payment.authority == authority))
                assert payment
                assert payment.seats == seats
                assert payment.amount_irr == seats * 758400000
                return payment.id, authority

        for n in (0, -1, 1, 2, 2**33):
            with pytest.raises(ProblemError):
                await buy(n)
        assert len(quoted) == 4
        booked = await buy(4)
        assert (await terms("ahanroba"))["status"] == "inactive"
        await pay(booked)
        await pay(booked)
        agency = await terms("ahanroba")
        assert agency["seats"] == 4
        assert agency["billing_period"] == "year"
        await pay(await buy(4))
        renewed = await terms("ahanroba")
        assert datetime.fromisoformat(renewed["current_period_end"]) - datetime.fromisoformat(
            agency["current_period_end"]
        ) == timedelta(days=365)
        assert len(verified) == 6
        for lang in ("en", "fa"):
            path = f"/orgs/{org}/billing?lang={lang}&product="
            panel = await person.browser.get(path + "ahanroba")
            assert panel.status_code == 200
            assert "data-seat-total" in panel.text
            assert 'min="3"' in panel.text
            assert 'data-irr="758400000"' in panel.text
            panel = await person.browser.get(path + "niroo")
            assert panel.status_code == 200
            assert f"/{lang}/settings/billing" in panel.text
            assert 'name="plan_id" value="niroo-extension"' not in panel.text
    await person.browser.aclose()
