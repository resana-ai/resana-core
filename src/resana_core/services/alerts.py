"""Opt-in event notices. No event body, actor, candidate, or external URL goes in a notice."""

import asyncio
import hashlib
import importlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.kit.events import CloudEvent, topic_for
from resana_core.kit.ids import new_id
from resana_core.models import Org, Product
from resana_core.models.integrations import AlertDelivery, AlertRoute
from resana_core.runtime import Runtime
from resana_core.services import installs

TEST = "resana.delivery.test"
CORE_EVENTS = (
    "core.job.published",
    "core.job.closed",
    "core.job.updated",
    "core.application.created",
    "core.application.withdrawn",
    "core.application.status_changed",
    "core.hire.recorded",
    "core.handoff.created",
    "core.approval.requested",
    "core.approval.decided",
    "core.agent.run_completed",
    "core.ai.budget_exceeded",
    "core.connection.failed",
    "core.message.failed",
    "core.calendar.changed",
    "core.document.parsed",
    "core.invoice.paid",
    "core.messenger.update_dead_lettered",
)
LOCAL_SCHEMES = {"ntfy": "ntfys", "gotify": "gotifys", "mailto": "mailtos", "json": "jsons"}


@lru_cache(maxsize=1)
def directory() -> list[dict[str, Any]]:
    # Apprise may log request URLs on failures. Keep adapter logging out of Core.
    logger = logging.getLogger("apprise")
    logger.propagate = False
    logger.addHandler(logging.NullHandler())
    apprise = importlib.import_module("apprise")
    items = []
    verified = set(json.loads(Path(__file__).with_name("alert-providers.json").read_text()))
    for service in apprise.Apprise().details()["schemas"]:
        name = str(service["service_name"])
        secure = service.get("secure_protocols")
        docs = str(service.get("setup_url"))
        if not secure or not docs.startswith("https://") or name not in verified:
            continue
        items.append({"name": name, "docs": docs, "schemes": sorted(secure)})
    return sorted(items, key=lambda entry: entry["name"].casefold())


def configured(rt: Runtime, org: str) -> dict[str, dict[str, str]]:
    providers = {scheme: entry["name"] for entry in directory() for scheme in entry["schemes"]}
    targets = {}
    for key, secret in rt.settings.alert_destinations.get(org, {}).items():
        url = secret.get_secret_value().strip()
        scheme, sep, rest = url.partition("://")
        if (
            not sep
            or not rest
            or not re.fullmatch("[a-z][a-z0-9_-]{0,47}", key)
            or re.search(r"\s|,|;|\|", url)
            or "://" in rest
        ):
            continue
        if rt.settings.env in ("test", "e2e", "dev") and rest.startswith("127.0.0.1:"):
            scheme = LOCAL_SCHEMES.get(scheme, scheme)
        if scheme in providers:
            targets[key] = {
                "id": key,
                "title": key.replace("-", " ").replace("_", " ").title(),
                "provider": providers[scheme],
                "binding": hashlib.sha256(url.encode()).hexdigest(),
            }
    return targets


async def groups(session: AsyncSession, org: str) -> dict[str, list[str]]:
    installed = await installs.products_of(session, org)
    result = {"core": list(CORE_EVENTS)}
    for product in await session.scalars(
        select(Product).where(Product.id.in_(installed)).order_by(Product.id)
    ):
        if product.id == "core":
            continue
        names = sorted(
            {
                e
                for e in product.manifest.get("events", {}).get("publishes", [])
                if e.startswith(product.id + ".")
                and len(e) <= 140
                and re.fullmatch("[A-Za-z0-9_.-]+", e)
            }
        )
        if names:
            result[product.id] = names
    return result


def test_delivery(
    session: AsyncSession, org: str, target: str, binding: str, revision: int
) -> None:
    now = datetime.now(UTC)
    session.add(
        AlertDelivery(
            org_id=org,
            target=target,
            event_id=new_id("evt"),
            event=TEST,
            binding=binding,
            revision=revision,
            attempts=0,
            status="pending",
            created_at=now,
            next_attempt_at=now,
        )
    )


async def route(session: AsyncSession, rt: Runtime, topic: str, event: CloudEvent) -> None:
    org = event.tenantid
    if (
        not org
        or org not in rt.settings.alert_destinations
        or not event.id
        or len(event.id) > 80
        or event.time.tzinfo is None
        or event.type.count(".") < 2
        or topic_for(event.type) != topic
    ):
        return
    routes = (
        await session.scalars(
            select(AlertRoute).where(
                AlertRoute.org_id == org,
                AlertRoute.enabled.is_(True),
                AlertRoute.configured_at <= event.time,
                AlertRoute.events.contains([event.type]),
            )
        )
    ).all()
    if not routes:
        return
    product = event.type.split(".")[0]
    if event.type not in (await groups(session, org)).get(product, []):
        return
    targets = configured(rt, org)
    now = datetime.now(UTC)
    for dest in routes:
        if targets.get(dest.target, {}).get("binding") != dest.binding:
            continue
        await session.execute(
            insert(AlertDelivery)
            .values(
                org_id=org,
                target=dest.target,
                event_id=event.id,
                event=event.type,
                binding=dest.binding,
                revision=dest.revision,
                status="pending",
                attempts=0,
                created_at=now,
                next_attempt_at=now,
            )
            .on_conflict_do_nothing()
        )


def send(url: str, provider: str, event: str) -> bool:
    """Only an operator's secret URL is accepted. Never resolve user-provided destinations."""
    try:
        apprise = importlib.import_module("apprise")
        client = apprise.Apprise()
        if not client.add(url) or len(client) != 1 or str(client[0].service_name) != provider:
            return False
        title = "Resana · " + ("Connection check" if event == TEST else event.split(".")[0].title())
        body = (
            "Your notification route is working."
            if event == TEST
            else event.split(".", 1)[1].replace(".", " ").replace("_", " ").capitalize()
            + ". Open your Resana workspace to review."
        )
        return bool(client.notify(title=title, body=body, timeout=15))
    except Exception:
        # Reject malformed credentials or a provider failure without leaking secrets to logs.
        return False


async def dispatch_due(rt: Runtime, *, limit: int = 8) -> int:
    if not rt.settings.alert_destinations:
        return 0
    count = 0
    for _ in range(limit):
        now = datetime.now(UTC)
        async with rt.sessionmaker() as session, session.begin():
            item = await session.scalar(
                select(AlertDelivery)
                .where(
                    AlertDelivery.status.in_(("pending", "retrying")),
                    AlertDelivery.next_attempt_at <= now,
                )
                .order_by(AlertDelivery.next_attempt_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if not item:
                break
            count += 1
            owner = await session.get(Org, item.org_id)
            target = configured(rt, item.org_id).get(item.target)
            route = await session.get(AlertRoute, (item.org_id, item.target))
            if (
                not owner
                or owner.deleted_at
                or not target
                or target["binding"] != item.binding
                or item.created_at < now - timedelta(hours=12)
                or (item.revision != (route.revision if route else 0))
            ):
                item.status = "cancelled"
                continue
            if item.event != TEST and (
                not route
                or not route.enabled
                or item.event not in route.events
                or route.binding != item.binding
                or item.event
                not in (await groups(session, item.org_id)).get(item.event.split(".")[0], [])
            ):
                item.status = "cancelled"
                continue
            secret = (
                rt.settings.alert_destinations[item.org_id][item.target].get_secret_value().strip()
            )
            item.attempts += 1
            if await asyncio.to_thread(send, secret, target["provider"], item.event):
                item.status = "sent"
            elif item.attempts >= 3:
                item.status = "failed"
            else:
                item.status = "retrying"
                item.next_attempt_at = now + timedelta(seconds=60 * item.attempts)
    return count
