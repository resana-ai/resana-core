"""Product registration only grants its default to active orgs without a subscription."""

import secrets
from datetime import UTC, datetime

import pytest
from harness import Core
from sqlalchemy import select

from resana_core import registry
from resana_core.errors import ProblemError
from resana_core.models import Org, Plan, Subscription
from resana_core.services import billing

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_bulk_registration_preserves_purchases_and_ignores_closed_orgs(core: Core) -> None:
    async with core.rt.sessionmaker() as session:
        key = secrets.token_hex(5)
        teams = [
            Org(
                id=f"org_{key}{i}",
                slug=f"org-{key}-{i}",
                name="Design studio",
                created_by="usr_test",
            )
            for i in range(250)
        ]
        teams[-1].deleted_at = datetime.now(UTC)
        starter = Plan(
            id=f"start-{key}", product=key, name_fa="آغاز", name_en="Start", is_default=True
        )
        paid = Plan(id=f"paid-{key}", product=key, name_fa="حرفه‌ای", name_en="Pro")
        session.add_all([starter, paid, *teams])
        await session.flush()
        session.add(
            Subscription(
                org_id=teams[0].id, product=key, plan_id=paid.id, status="active", period="year"
            )
        )
        await session.flush()
        for _ in range(2):
            await billing.seed_product_subscriptions(session, key)
        saved = {
            s.org_id: (s.plan_id, s.period)
            for s in await session.scalars(select(Subscription).where(Subscription.product == key))
        }
        assert saved[teams[0].id] == (paid.id, "year")
        assert teams[-1].id not in saved
        assert all(saved[o.id] == (starter.id, "month") for o in teams[1:-1])


async def test_replacing_an_omitted_default_only_changes_future_grants(core: Core) -> None:
    key = f"seed{secrets.token_hex(5)}"
    other = f"{key}other"

    def team(n: int) -> Org:
        return Org(
            id=f"org_{key}{n}", slug=f"org-{key}-{n}", name="Design studio", created_by="usr_test"
        )

    async with core.rt.sessionmaker() as session:
        paid, original, fresh, later = (team(n) for n in range(4))
        session.add_all([paid, original])
        await session.flush()

        async def register(product: str, default: str) -> None:
            manifest = registry.parse_manifest(
                {
                    "id": product,
                    "name": {"fa": "آزمون", "en": "Test"},
                    "plans": [
                        {"id": f"{product}-{default}", "default": True},
                        {"id": f"{product}-pro", "price_year_irr": 100_000},
                    ],
                }
            )
            await registry.apply(
                session, manifest, core.rt.settings, source="api", sync_clients=False
            )

        await register(key, "old")
        await register(other, "free")
        purchase = await session.get_one(Subscription, (paid.id, key))
        purchase.plan_id, purchase.period = f"{key}-pro", "year"
        session.add(fresh)
        await session.flush()

        await register(key, "new")
        await register(key, "new")
        defaults = await session.scalars(
            select(Plan.id).where(Plan.product == key, Plan.is_default.is_(True))
        )
        assert list(defaults) == [f"{key}-new"]
        assert (await session.get_one(Plan, f"{other}-free")).is_default
        assert await session.get(Subscription, (fresh.id, other)) is None

        session.add(later)
        await session.flush()
        await billing.ensure_default_subscriptions(session, later.id)
        await session.refresh(purchase)
        assert (purchase.plan_id, purchase.period) == (f"{key}-pro", "year")
        assert (await session.get_one(Subscription, (original.id, key))).plan_id == f"{key}-old"
        for org in (fresh, later):
            assert (await session.get_one(Subscription, (org.id, key))).plan_id == f"{key}-new"
        assert (await session.get_one(Subscription, (later.id, other))).plan_id == f"{other}-free"


async def test_api_registered_limits_survive_every_operator_sync(core: Core) -> None:
    """A restart must never turn a monthly cap into unlimited access."""
    product = f"quota{secrets.token_hex(5)}"
    org = Org(id=f"org_{product}", slug=product, name="Design studio", created_by="usr_test")
    unit = "ai_screening"
    limit = "ai_screenings_month"
    base = {"id": product, "name": {"fa": "آزمون", "en": "Test"}}
    async with core.rt.sessionmaker() as session:
        session.add(org)
        await session.flush()
        for quantity in (100, 120):
            registered = registry.parse_manifest(
                {
                    **base,
                    "limits": {limit: {"kind": "count", "unit": unit}},
                    "plans": [
                        {"id": f"{product}-free", "default": True, "limits": {limit: quantity}}
                    ],
                }
            )
            await registry.apply(
                session, registered, core.rt.settings, source="api", sync_clients=False
            )
            for n in range(3):
                url = f"https://example.org/console/{n}"
                configured = registry.parse_manifest({**base, "public_url": url})
                current = await registry.apply(
                    session, configured, core.rt.settings, source="file", sync_clients=False
                )
                assert current.app_url == url
                assert await billing.unit_cap(session, org.id, product, unit) == quantity
                with pytest.raises(ProblemError) as refused:
                    await billing.reserve(
                        session,
                        org_id=org.id,
                        product=product,
                        unit=unit,
                        quantity=quantity + 1,
                        seconds=60,
                        key=f"too-much-{quantity}-{n}",
                    )
                assert (refused.value.status, refused.value.code) == (402, "quota_exceeded")
        held = await billing.reserve(
            session,
            org_id=org.id,
            product=product,
            unit=unit,
            quantity=120,
            seconds=60,
            key="at-cap",
        )
        assert held["remaining"] == 0
