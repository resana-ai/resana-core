"""Manager workflows through the real HTTP server, scheduler and a local HTTP receiver."""

import asyncio
import json
import re
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, _csrf, new_org, sign_up
from sqlalchemy import select

from resana_core.kit.events import CloudEvent
from resana_core.models import (
    Automation,
    AutomationRun,
    Membership,
    Notification,
    User,
    WebhookDelivery,
)
from resana_core.services import automations, webhooks

pytestmark = pytest.mark.integration


async def test_review_departing_owner_before_transfer_and_pause(core: Core) -> None:
    manager = await sign_up(core, "New owner")
    org = await new_org(core, manager, f"Team {secrets.token_hex(6)}", install=False)
    partner = await sign_up(core, "Departing admin")
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(
            Membership(
                org_id=org, user_id=partner.user_id, role="admin", created_at=datetime.now(UTC)
            )
        )
        await session.flush()
        actor = await session.get(User, partner.user_id)
        assert actor
        rules = []
        for name in ("Hiring review", "Weekly offers"):
            spec = {
                "name": name,
                "trigger": {"type": "schedule", "days": ["sat", "mon"], "at": "09:00"},
                "actions": [{"type": "notify", "to": "owner", "text": "Review today"}],
            }
            rule = await automations.save(
                session, core.rt, org_id=org, actor=actor, raw=spec, active=True
            )
            rules.append(rule.id)
        first, second = rules
    url = f"/orgs/{org}/members/{partner.user_id}/remove"
    page = await manager.browser.get(f"/orgs/{org}/members")
    review = await manager.browser.post(url, data={"csrf": _csrf(page.text)})
    assert review.status_code == 200
    assert "Hiring review" in review.text
    assert "Weekly offers" in review.text
    assert review.text.count("data-next-run=") == 2

    def decisions(html: str) -> dict[str, str]:
        fields = dict(re.findall(r'name="(rule_[^"]+)" value="([^"]+)"', html))
        assert len(fields) == 2
        return {
            "csrf": _csrf(html),
            "sure": "yes",
            **fields,
            f"owner_{first}": manager.user_id,
            f"owner_{second}": "pause",
        }

    data = decisions(review.text)
    bad = await manager.browser.post(url, data={**data, f"owner_{first}": partner.user_id})
    assert bad.status_code in (403, 409, 422)
    async with core.rt.sessionmaker() as session, session.begin():
        assert await session.get(Membership, (org, partner.user_id))
        row = await session.get(Automation, first)
        assert row
        assert row.owner_id == partner.user_id
        row.revision += 1
    assert (await manager.browser.post(url, data=data)).status_code == 409
    review = await manager.browser.post(url, data={"csrf": _csrf(page.text)})
    removed = await manager.browser.post(url, data=decisions(review.text))
    assert removed.status_code in (302, 303)
    async with core.rt.sessionmaker() as session, session.begin():
        assert not await session.get(Membership, (org, partner.user_id))
        moved = await session.get(Automation, first)
        paused = await session.get(Automation, second)
        assert moved
        assert moved.owner_id == manager.user_id
        assert moved.next_run_at
        assert paused
        assert paused.status == "paused"
        assert not paused.next_run_at
        moved.next_run_at = datetime.now(UTC) - timedelta(seconds=1)
    await asyncio.gather(automations.tick(core.rt), automations.tick(core.rt))
    async with core.rt.sessionmaker() as session:
        runs = await session.scalars(select(AutomationRun).where(AutomationRun.org_id == org))
        assert [(r.automation_id, r.status) for r in runs] == [(first, "done")]
        people = await session.scalars(
            select(Notification.user_id).where(
                Notification.org_id == org, Notification.kind == "automation"
            )
        )
        assert list(people) == [manager.user_id]


async def test_retry_after_receiver_persisted_before_timeout(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(core, "Delivery admin")
    org = await new_org(core, owner, f"Receiver {secrets.token_hex(5)}", install=False)
    received: dict[str, bytes] = {}
    requests: list[tuple[str, str]] = []

    async def receive(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = (await reader.readuntil(b"\r\n\r\n")).decode()
            headers = dict(line.split(": ", 1) for line in raw.split("\r\n")[1:] if line)
            body = await reader.readexactly(int(headers["Content-Length"]))
            stamp = int(headers["Resana-Timestamp"])
            assert webhooks.signature(secret, stamp, body) == headers["Resana-Signature"]
            event_id = json.loads(body)["id"]
            requests.append((event_id, headers["Resana-Delivery"]))
            assert received.setdefault(event_id, body) == body
            if len(requests) == 1:
                await reader.read()
            else:
                writer.write(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
                await writer.drain()
        finally:
            writer.close()

    monkeypatch.setattr(core.rt.settings, "webhook_timeout_seconds", 0.65)
    async with await asyncio.start_server(receive, "127.0.0.1", 0) as server:
        destination = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/intake"
        async with core.rt.sessionmaker() as session, session.begin():
            sub, secret = await webhooks.create(
                session,
                core.rt,
                org_id=org,
                product="core",
                url=destination,
                events=["core.job.closed"],
                actor={"type": "user", "id": owner.user_id},
            )
            url = f"/orgs/{org}/webhooks/{sub.id}"
            for state in ("pending", "retrying", "succeeded"):
                event = CloudEvent(
                    source="resana/core",
                    type="core.job.closed",
                    subject=state,
                    tenantid=org,
                    data={},
                )
                assert await webhooks.route(session, event) == 1
                await session.flush()
                row = await session.scalar(
                    select(WebhookDelivery).where(WebhookDelivery.event_id == event.id)
                )
                assert row
                if state == "pending":
                    row.created_at -= timedelta(days=365)
                    target = row.id
                    original = event.id
                else:
                    row.status = state
                    row.next_attempt_at = (
                        datetime.now(UTC) + timedelta(hours=1) if state == "retrying" else None
                    )
        await webhooks.dispatch_due(core.rt)
        assert requests == [(original, target)]
        page = await owner.browser.get(url)
        assert original in page.text
        assert destination in page.text
        assert page.text.count('name="do" value="retry"') == 1
        assert "data-next-attempt=" in page.text
        version = re.search(r'name="attempts" value="(\d+)"', page.text)
        assert version
        data = {
            "csrf": _csrf(page.text),
            "delivery_id": target,
            "do": "retry",
            "attempts": version[1],
        }
        replies = await asyncio.gather(*(owner.browser.post(url, data=data) for _ in range(2)))
        assert sorted(r.status_code for r in replies) == [303, 409]
        await asyncio.gather(webhooks.dispatch_due(core.rt), webhooks.dispatch_due(core.rt))
        assert requests == [(original, target)] * 2
        assert list(received) == [original]
        assert (await owner.browser.post(url, data=data)).status_code == 409
        async with core.rt.sessionmaker() as session:
            delivered = await session.get(WebhookDelivery, target)
            assert delivered
            assert delivered.status == "succeeded"
            assert delivered.attempts == 2
            assert delivered.next_attempt_at is None


async def test_compare_ai_guide_before_restore_preserves_approved_text(core: Core) -> None:
    from resana_core.agents import approvals
    from resana_core.models import Approval
    from resana_core.services import ai_guide

    person = await sign_up(core, "Guide editor")
    org = await new_org(core, person, f"Benefits {secrets.token_hex(5)}", install=False)
    url = f"/orgs/{org}/ai"
    message = "We offer 25 days of annual leave."
    async with core.rt.sessionmaker() as session, session.begin():
        for version, facts, wording in [
            (0, "20 days of leave", ""),
            (1, "25 days of leave", "Flexible hours"),
        ]:
            await ai_guide.save(
                session,
                org_id=org,
                actor_id=person.user_id,
                body={"voice": "Use plain language", "facts": [facts], "wording": [wording]},
                version=version,
            )
            await session.flush()
        item, _ = await approvals.create(
            session,
            core.rt.settings,
            approvals.ApprovalRequest(
                org_id=org,
                product="kadr",
                action="kadr.offer.send",
                tool_class="outward",
                title="Send the offer",
                payload={"body": message},
                requested_by="agent:kadr",
            ),
        )
        await approvals.decide(
            session,
            core.rt.settings,
            approval_id=item.id,
            user_id=person.user_id,
            decision="approve",
            edits=None,
            note=None,
            via="web",
        )
        approval_id = item.id
    page = await person.browser.get(url)
    assert "?compare=1" in page.text
    preview = await person.browser.get(url + "?compare=1")
    assert preview.status_code == 200
    assert "<del>25 days of leave</del>" in preview.text
    assert "<ins>20 days of leave</ins>" in preview.text
    assert "<del>Flexible hours</del>" in preview.text
    assert "<del>Use plain language</del>" not in preview.text
    assert "data-guide-cancel" in preview.text
    cancel = await person.browser.get(url)
    assert 'name="version" value="2"' in cancel.text
    assert (await person.browser.get(url + "?compare=9")).status_code == 404
    restore = {"csrf": _csrf(preview.text), "version": "2", "restore": "1", "do": "restore"}
    assert (await person.browser.post(url, data=restore)).status_code == 303
    assert (await person.browser.post(url, data=restore)).status_code == 409
    async with core.rt.sessionmaker() as session:
        versions = await ai_guide.history(session, org)
        assert [v.version for v in versions] == [3, 2, 1]
        assert versions[0].body == versions[2].body
        assert "20 days of leave" in await ai_guide.for_prompt(session, org)
        approved = await session.get(Approval, approval_id)
        assert approved
        assert approved.status == "approved"
        assert (approved.edited_payload or approved.payload)["body"] == message


async def test_ai_warning_is_atomic_across_products_and_resets_monthly(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    from resana_core.ai import gateway
    from resana_core.ai.router import Usage
    from resana_core.errors import ProblemError
    from resana_core.services import ai_usage

    owner = await sign_up(core, "Usage owner")
    org = await new_org(core, owner, f"Allowance {secrets.token_hex(5)}", install=False)
    chosen = await sign_up(core, "Budget manager")
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(
            Membership(
                org_id=org, user_id=chosen.user_id, role="admin", created_at=datetime.now(UTC)
            )
        )
    url = f"/orgs/{org}/ai/usage"
    page = await owner.browser.get(url)
    assert 'name="warning_percent"' in page.text
    opts = {
        "csrf": _csrf(page.text),
        "monthly_tokens": "1000",
        "warning_percent": "80",
        "warning_recipient": chosen.user_id,
    }
    for bad in (
        {"warning_recipient": "usr_other"},
        {"warning_percent": "0"},
        {"monthly_tokens": ""},
    ):
        response = await owner.browser.post(url, data={**opts, **bad})
        assert response.status_code == 422
    assert (await owner.browser.post(url, data=opts)).status_code == 303
    assert 'value="80" selected' in (await owner.browser.get(url)).text

    async def log(product: str, amount: int, *, cached: bool = False, status: str = "ok") -> None:
        await core.rt.ai.gateway._log(
            request=None,
            product=product,
            org_id=org,
            operation="prompt",
            status=status,
            usage=Usage(input_tokens=amount),
            cached=cached,
        )

    async def alerts() -> list[Notification]:
        async with core.rt.sessionmaker() as session:
            return list(
                await session.scalars(
                    select(Notification)
                    .where(Notification.org_id == org, Notification.kind == "ai_allowance")
                    .order_by(Notification.created_at)
                )
            )

    await log("kadr", 700)
    await log("fori", 500, cached=True)
    await log("fori", 500, status="unavailable")
    assert await alerts() == []
    await asyncio.gather(log("kadr", 60), log("fori", 60))
    [notice] = await alerts()
    assert notice.user_id == chosen.user_id
    assert notice.link
    assert notice.link.endswith(url)
    assert notice.body
    assert "180" in notice.body
    assert "kadr" in notice.body.lower()
    assert "fori" in notice.body.lower()
    reset = (datetime.now(UTC).replace(day=1) + timedelta(days=32)).replace(day=1)
    assert reset.date().isoformat() in notice.body
    assert (await owner.browser.post(url, data=opts)).status_code == 303
    await asyncio.gather(log("kadr", 100), log("fori", 100))
    assert len(await alerts()) == 1
    denied = await asyncio.gather(
        *(core.rt.ai.gateway.ensure_budget(org, "kadr") for _ in range(5)), return_exceptions=True
    )
    assert all(isinstance(err, ProblemError) and err.status == 402 for err in denied)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return reset.astimezone(tz)

    monkeypatch.setattr(ai_usage, "datetime", Later)
    monkeypatch.setattr(gateway, "datetime", Later)
    await log("kadr", 800)
    now = await alerts()
    assert len(now) == 2
    assert "200" in (now[-1].body or "")
    assert "fori" not in (now[-1].body or "").lower()
