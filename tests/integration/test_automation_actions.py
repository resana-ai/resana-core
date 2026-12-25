"""Rules that send something out: a channel, a signed webhook, the applicant. Slack, Discord and
the messengers are the stand-in (``tests/stand_in_bot_api.py``), never the real ones."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from harness import (
    Core,
    Person,
    StandIn,
    _csrf,
    accept_invitation,
    new_org,
    sign_up,
    workspace_auth,
)
from sqlalchemy import select, update

from resana_core.kit.events import CloudEvent
from resana_core.models import (
    Approval,
    AutomationRun,
    Connection,
    ExternalPost,
    WebhookDelivery,
)
from resana_core.services import automations, channel_posts, recipes, webhooks

pytestmark = pytest.mark.integration
W = "/platform/v1/workspace"
CLOSED = "core.job.closed"


async def _call(
    core: Core, who: Person, method: str, path: str, body: Any = None, status: int = 200
) -> Any:
    answer = await core.http.request(
        method, W + path, json=body, headers=await workspace_auth(core, who)
    )
    assert answer.status_code == status, (path, answer.status_code, answer.text[:400])
    return answer.json() if answer.content else None


async def _connect(person: Person, org: str, provider: str, address: str) -> Any:
    page = await person.browser.get(f"/orgs/{org}/integrations")
    return await person.browser.post(
        f"/orgs/{org}/integrations",
        data={"csrf": _csrf(page.text), "provider": provider, "channel": "#hiring",
              "bot_token": address},
    )  # fmt: skip


async def _channel(core: Core, org: str) -> Connection:
    async with core.rt.sessionmaker() as session:
        row = await session.scalar(
            select(Connection)
            .where(Connection.org_id == org, Connection.revoked_at.is_(None))
            .order_by(Connection.created_at.desc())
        )
        assert row
        return row


async def _fire(core: Core, org: str, **facts: Any) -> None:
    event = CloudEvent(
        source="resana/core",
        type=CLOSED,
        subject="job",
        tenantid=org,
        data={"reason": "filled", **facts},
    )
    for _ in range(2):  # the same event read twice
        async with core.rt.sessionmaker() as session, session.begin():
            await automations.route(session, core.rt, event)


async def _rule(core: Core, who: Person, *actions: dict[str, Any], **more: Any) -> dict[str, Any]:
    rule: dict[str, Any] = await _call(
        core, who, "POST", "/automations",
        {"name": "Tell the world", "trigger": {"type": "event", "event": CLOSED},
         "actions": list(actions), **more},
        status=201,
    )  # fmt: skip
    await _call(core, who, "POST", f"/automations/{rule['id']}/status", {"active": True})
    return rule


async def _run(core: Core, rule_id: str) -> AutomationRun:
    async with core.rt.sessionmaker() as session:
        [run] = (
            await session.scalars(
                select(AutomationRun).where(AutomationRun.automation_id == rule_id)
            )
        ).all()
        return run


@pytest.fixture
async def owner(core: Core) -> tuple[Person, str]:
    person = await sign_up(core, "Channel Owner")
    return person, await new_org(core, person, f"Channel Co {secrets.token_hex(3)}")


async def test_slack_and_discord_are_checked_without_posting(
    core: Core, bots: StandIn, owner: tuple[Person, str]
) -> None:
    person, org = owner
    key = secrets.token_hex(8)
    slack = f"https://hooks.slack.com/services/T0/B0/{key}"
    assert (await _connect(person, org, "slack", slack)).status_code in (302, 303)
    row = await _channel(core, org)
    assert (row.provider, row.kind, row.display_name) == ("slack", "messenger_channel", "#hiring")
    assert key not in str(row.config)
    assert await StandIn(bots.base, bots.http, f"services/T0/B0/{key}").sent("slack", 0) == []
    shown = (await person.browser.get(f"/orgs/{org}/integrations")).text
    assert "#hiring" in shown
    assert key not in shown

    discord = f"https://discord.com/api/webhooks/123/{key}"
    assert (await _connect(person, org, "discord", discord)).status_code in (302, 303)
    assert (await _channel(core, org)).provider == "discord"
    # an address that is not theirs is refused before anything is asked
    for provider, bad in (
        ("slack", f"https://hooks.slack.com.example.net/services/T0/B0/{key}"),
        ("slack", "http://127.0.0.1:1/services/T0/B0/X"),
        ("discord", f"https://discord.com/api/webhooks/123/../../{key}"),
        ("slack", "https://hooks.slack.com/services/T0/B0/revoked"),
        ("discord", "https://discord.com/api/webhooks/123/revoked"),
    ):
        assert (await _connect(person, org, provider, bad)).status_code == 422, bad


async def test_a_rule_that_posts_to_a_channel_asks_first_and_posts_once(
    core: Core, bots: StandIn, owner: tuple[Person, str]
) -> None:
    person, org = owner
    key = f"services/T0/B0/{secrets.token_hex(8)}"
    await _connect(person, org, "slack", f"https://hooks.slack.com/{key}")
    channel = await _channel(core, org)
    act = {"type": "channel", "connection": channel.id, "text": "A role was <{reason}>"}
    rule = await _rule(core, person, act, ask_first=False)
    assert rule["ask_first"] is True  # it leaves the organization
    await _fire(core, org)
    run = await _run(core, rule["id"])
    assert run.status == "waiting"
    async with core.rt.sessionmaker() as session, session.begin():
        approval = await session.get_one(Approval, run.results[0]["approval_id"])
        assert approval.action_class == "outward"
        assert "#hiring: A role was <filled>" in str(approval.payload)
        assert (
            await session.scalar(select(ExternalPost.id).where(ExternalPost.org_id == org)) is None
        )
        approval.status = "approved"
        approval_id = approval.id
    decided = CloudEvent(
        source="resana/core", type="core.approval.decided", subject=approval_id, tenantid=org,
        data={"approval_id": approval_id, "action": automations.APPROVAL_ACTION},
    )  # fmt: skip
    for _ in range(2):
        async with core.rt.sessionmaker() as session, session.begin():
            await automations.route(session, core.rt, decided)
    for _ in range(3):
        await channel_posts.dispatch_due(core.rt)
    slack = StandIn(bots.base, bots.http, key)
    assert [m["text"] for m in await slack.sent("slack", 0)] == ["A role was &lt;filled&gt;"]
    page = (await person.browser.get(f"/orgs/{org}/automations/{rule['id']}")).text
    assert "Slack: #hiring" in page


async def test_a_post_without_an_answer_is_never_sent_twice(
    core: Core, bots: StandIn, owner: tuple[Person, str]
) -> None:
    person, org = owner
    path = f"123/silent-{secrets.token_hex(6)}"
    await _connect(
        person, org, "discord", f"https://discord.com/api/webhooks/123/{secrets.token_hex(6)}"
    )
    channel = await _channel(core, org)
    async with core.rt.sessionmaker() as session, session.begin():
        from resana_core.crypto import seal

        row = await session.get_one(Connection, channel.id)
        row.secret_sealed = seal(path, purpose="connection", context=row.id)
    act = {"type": "channel", "connection": channel.id, "text": "Hello"}
    rule = await _rule(core, person, act, send_without_asking=True)
    assert rule["ask_first"] is False
    await _fire(core, org)
    for _ in range(3):
        await channel_posts.dispatch_due(core.rt)
    assert len(await StandIn(bots.base, bots.http, path).sent("discord", 4711)) == 1
    async with core.rt.sessionmaker() as session, session.begin():
        post = await session.scalar(select(ExternalPost).where(ExternalPost.org_id == org))
        assert post
        assert (post.status, post.attempts) == ("unknown", 1)
        # Core stopped while one was on its way
        await session.execute(
            update(ExternalPost)
            .where(ExternalPost.id == post.id)
            .values(status="sending", next_attempt_at=datetime.now(UTC) - timedelta(hours=1))
        )
    await channel_posts.dispatch_due(core.rt)
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(ExternalPost, post.id)).status == "unknown"


async def test_a_webhook_action_uses_the_signed_deliveries(
    core: Core, owner: tuple[Person, str]
) -> None:
    person, org = owner
    async with core.rt.sessionmaker() as session, session.begin():
        sub, _ = await webhooks.create(
            session, core.rt, org_id=org, product="core", url="http://127.0.0.1:9/in",
            events=[CLOSED], actor={"type": "user", "id": person.user_id},
        )  # fmt: skip
        hook = sub.id
    rule = await _rule(core, person, {"type": "webhook", "webhook": hook}, send_without_asking=True)
    await _fire(core, org)
    run = await _run(core, rule["id"])
    assert (run.status, run.results[0]["webhook"]) == ("done", hook)
    async with core.rt.sessionmaker() as session:
        [sent] = (
            await session.scalars(
                select(WebhookDelivery).where(
                    WebhookDelivery.subscription_id == hook,
                    WebhookDelivery.event_type == "core.automation.fired",
                )
            )
        ).all()
    assert sent.payload["data"]["facts"] == {"reason": "filled"}
    other = await sign_up(core, "Webhook Stranger")
    await new_org(core, other, "Stranger Co")
    await _call(core, other, "POST", "/automations", {
        "name": "Not mine", "trigger": {"type": "event", "event": CLOSED},
        "actions": [{"type": "webhook", "webhook": hook}],
    }, status=404)  # fmt: skip


async def test_who_may_send_out_and_what_an_applicant_may_be_told(
    core: Core, bots: StandIn, owner: tuple[Person, str]
) -> None:
    person, org = owner
    await _connect(
        person, org, "slack", f"https://hooks.slack.com/services/T0/B0/{secrets.token_hex(8)}"
    )
    channel = await _channel(core, org)
    recruiter = await sign_up(core, "Channel Recruiter")
    await core.http.post(
        f"/platform/v1/orgs/{org}/invitations",
        json={"email": recruiter.email, "role": "recruiter"},
        headers=person.auth(org),
    )
    await accept_invitation(core, recruiter)
    recruiter.org_id = org
    post = {"type": "channel", "connection": channel.id, "text": "Hello"}
    told = {"type": "applicant", "text": "We are still reading your application."}

    async def attempt(
        who: Person, event: str, action: dict[str, Any], status: int, **more: Any
    ) -> None:
        await _call(core, who, "POST", "/automations", {
            "name": "Try", "trigger": {"type": "event", "event": event}, "actions": [action], **more,
        }, status=status)  # fmt: skip

    application = "core.application.status_changed"
    await attempt(recruiter, application, told, 403)  # until the company opens rules to the role
    await _call(core, person, "PUT", "/access", {"rules": {"automations": ["recruiter"]}})
    await attempt(recruiter, CLOSED, post, 403)
    await attempt(recruiter, application, told, 201)
    await attempt(recruiter, application, told, 403, send_without_asking=True)
    await attempt(person, CLOSED, told, 422)  # not about an applicant
    leak = {"type": "applicant", "text": "Your status is {status}"}
    await attempt(person, application, leak, 422)
    await attempt(person, CLOSED, {**post, "connection": "conn_unknown"}, 404)


async def test_every_recipe_offered_can_be_tried_and_saved(
    core: Core, bots: StandIn, owner: tuple[Person, str]
) -> None:
    person, org = owner
    await _connect(
        person, org, "slack", f"https://hooks.slack.com/services/T0/B0/{secrets.token_hex(8)}"
    )
    channel = await _channel(core, org)
    async with core.rt.sessionmaker() as session:
        from resana_core.services import alerts

        events = {e for names in (await alerts.groups(session, org)).values() for e in names}
    for locale in ("fa", "en"):
        for recipe in recipes.offered(events, locale):
            rule = recipes.rule(recipe["id"], events, locale)
            assert rule
            for action in rule["actions"]:
                if action["type"] == "channel":
                    action["connection"] = channel.id
            await _call(core, person, "POST", "/automations/trial", {**rule, "max_per_day": 5})
    listed = (await person.browser.get(f"/orgs/{org}/automations")).text
    assert "recipe=weekly_pipeline" in listed
    form = await person.browser.get(f"/orgs/{org}/automations/new?recipe=job_to_channel")
    assert form.status_code == 200
    assert "Slack: #hiring" in form.text
    assert recipes.rule("new_hire_ready", {"core.job.closed"}, "en") is None
