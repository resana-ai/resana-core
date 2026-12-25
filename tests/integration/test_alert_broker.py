"""Route an actual job publication and replayed product events through a disposable broker."""

import asyncio
import json
import os
import secrets
from collections import Counter

import httpx
import pytest
from harness import Core, Person, _csrf, service, sign_up
from pydantic import SecretStr
from sqlalchemy import select
from test_job_display import _verified_org

from resana_core import outbox
from resana_core.kit.bus import Consumer, ensure_topics
from resana_core.kit.events import CloudEvent, topic_for
from resana_core.models.integrations import AlertDelivery
from resana_core.services import alerts
from resana_core.workers import events
from resana_core.workers.runner import product_topics


async def test_job_publication_and_product_events_over_kafka(
    s3_core: Core, s3_staff: Person, redpanda: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = s3_core
    token = secrets.token_hex(7)
    owner = await sign_up(core, "Channel manager")
    org = await _verified_org(core, s3_staff, owner, "Event team " + token)
    slug = "workspace-" + token
    live = bool(os.getenv("RESANA_TEST_BROKER_ALERTS"))
    target = (
        f"ntfy://127.0.0.1:18186/{slug}?image=no" if live else f"ntfys://ntfy.example.test/{slug}"
    )
    monkeypatch.setattr(
        core.rt.settings, "alert_destinations", {org: {"events": SecretStr(target)}}
    )
    csrf = _csrf((await owner.browser.get(f"/orgs/{org}/products")).text)
    async with core.rt.sessionmaker() as session:
        groups = await alerts.groups(session, org)
    product_events = [
        name for product, names in groups.items() if product != "core" for name in names
    ]
    job_event = "core.job.published"
    names = [job_event, *product_events]
    assert len(product_events) > 0
    available = await product_topics(core.rt)
    assert {topic_for(name) for name in names} <= set(available)
    saved = await owner.browser.post(
        f"/orgs/{org}/destinations/events",
        data={"csrf": csrf, "action": "save", "revision": "0", "event": names},
    )
    assert saved.status_code == 303
    topics = sorted({topic_for(name) for name in names})
    await ensure_topics(redpanda, topics, partitions=1, replication=1)
    received: Counter[str] = Counter()
    done = asyncio.Event()

    async def consume(topic: str, event: CloudEvent) -> None:
        if event.tenantid != org or event.type not in names:
            return
        await events.handle(core.rt, topic, event)
        received[event.type] += 1
        if all(received[t] >= 2 for t in product_events) and received[job_event]:
            done.set()

    consumer = Consumer(
        bootstrap=redpanda, group_id="delivery-" + token, topics=topics, handler=consume
    )
    task = asyncio.create_task(consumer.run())
    try:
        published = await core.http.post(
            "/platform/v1/jobs",
            headers=await service(core, "fori-api", org),
            json={
                "external_id": "role-" + token,
                "title": "Barista " + token,
                "description_fa": "Make coffee and welcome guests during our morning shift in Tehran.",
                "city": "Tehran",
            },
        )
        assert published.status_code == 201, published.text
        while await outbox.relay_once(core.rt.sessionmaker, core.rt.publisher):
            pass
        for name in product_events:
            event = CloudEvent(
                source="resana/" + name.split(".")[0],
                type=name,
                tenantid=org,
                data={"marker": token},
            )
            for _ in range(2):
                await core.rt.publisher.publish(topic_for(name), org, event.to_bytes())
        await asyncio.wait_for(done.wait(), timeout=60)
    finally:
        consumer.stop()
        await asyncio.wait_for(task, timeout=20)
        await owner.browser.aclose()
    async with core.rt.sessionmaker() as session:
        queued = (
            await session.scalars(select(AlertDelivery).where(AlertDelivery.org_id == org))
        ).all()
    assert sorted(row.event for row in queued) == sorted(names)
    if live:
        assert await alerts.dispatch_due(core.rt, limit=len(names) + 1) == len(names)
        async with core.rt.sessionmaker() as session:
            sent = (
                await session.scalars(
                    select(AlertDelivery).where(
                        AlertDelivery.org_id == org, AlertDelivery.status == "sent"
                    )
                )
            ).all()
            assert len(sent) == len(names)
        async with httpx.AsyncClient() as client:
            response = await client.get(f"http://127.0.0.1:18186/{slug}/json?poll=1")
        assert response.is_success
        messages = [json.loads(line) for line in response.text.splitlines() if line]
        assert len(messages) == len(names)
        assert all(token not in msg["message"] for msg in messages)
        observed = Counter((msg["title"], msg["message"]) for msg in messages)
        expected = Counter(
            (
                "Resana · " + name.split(".")[0].title(),
                name.split(".", 1)[1].replace(".", " ").replace("_", " ").capitalize()
                + ". Open your Resana workspace to review.",
            )
            for name in names
        )
        assert observed == expected
        assert (
            sum(
                msg["title"] == "Resana · Core" and "Job published" in msg["message"]
                for msg in messages
            )
            == 1
        )
        print(
            f"Kafka to ntfy verified {len(messages)} notifications, {len(product_events)} duplicate deliveries suppressed"
        )
