"""The page of sent messages and the page of connections: their true state, and nothing private."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from harness import Core, StandIn, _csrf, new_org, sign_up, workspace_auth

from resana_core.kit.ids import new_id
from resana_core.models import Message
from resana_core.services import comms

pytestmark = pytest.mark.integration
W = "/platform/v1/workspace"
ADDRESS = "sara.private@example.com"


async def _message(core: Core, org: str, **values: Any) -> str:
    row = {
        "id": new_id("msg"), "org_id": org, "product": "kadr", "channel": "email", "body": "Your pay",
        "subject": "About pay", "recipient": ADDRESS, "recipient_hash": "x", "status": "failed",
        "failure_reason": "retries_exhausted", "error": f"550 {ADDRESS} unknown", "attempts": 4,
        "reply_token": secrets.token_hex(8), "created_at": datetime.now(UTC),
    } | values  # fmt: skip
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(Message(**row))
    return str(row["id"])


async def test_sent_messages_show_state_cost_and_no_person(core: Core) -> None:
    owner = await sign_up(core, "Delivery Owner")
    org = await new_org(core, owner, "Delivery Co")
    failed = await _message(core, org)
    old = datetime.now(UTC) - timedelta(minutes=5)
    await _message(core, org, channel="sms", status="delivered", provider="kavenegar", cost=120.0,
                   error=None, failure_reason=None, created_at=old)  # fmt: skip
    hidden = await _message(core, org, kind="private")
    headers = await workspace_auth(core, owner)
    seen = await core.http.get(f"{W}/deliveries", headers=headers)
    assert seen.status_code == 200, seen.text
    items = {i["id"]: i for i in seen.json()["items"]}
    assert items[failed]["retry"] is True
    assert hidden not in items
    text = next(i for i in items.values() if i["channel"] == "sms")
    assert (text["cost"], text["unit"], text["state"]) == (120.0, "rial", "sent")
    assert ADDRESS not in seen.text
    assert "pay" not in seen.text
    [total] = [t for t in seen.json()["last_30_days"] if t["channel"] == "sms"]
    assert (total["cost"], total["unit"]) == (120.0, "rial")
    only = await core.http.get(f"{W}/deliveries", params={"state": "sent"}, headers=headers)
    assert failed not in only.text
    assert (
        await core.http.get(f"{W}/deliveries?channel=pigeon", headers=headers)
    ).status_code == 422

    page = await owner.browser.get(f"/orgs/{org}/deliveries")
    assert page.status_code == 200
    assert ADDRESS not in page.text
    form = {"csrf": _csrf(page.text)}
    # what may not be listed may not be sent again either
    refused = await owner.browser.post(f"/orgs/{org}/deliveries/{hidden}/retry", data=form)
    assert refused.status_code == 404
    again = await owner.browser.post(f"/orgs/{org}/deliveries/{failed}/retry", data=form)
    assert again.status_code in (302, 303)
    async with core.rt.sessionmaker() as session:
        row = await session.get_one(Message, failed)
        assert (row.status, row.attempts) == ("queued", 0)
    twice = await core.http.post(f"{W}/deliveries/{failed}/retry", headers=headers)
    assert twice.status_code == 409


async def test_connections_say_what_is_missing_and_a_test_asks_the_service(
    core: Core, bots: StandIn
) -> None:
    owner = await sign_up(core, "Connection Owner")
    org = await new_org(core, owner, "Connection Co")
    route = f"/orgs/{org}/health"
    page = await owner.browser.get(route)
    assert page.status_code == 200
    assert "CORE_ZOOM_ACCOUNTS" in page.text  # not set here: the page says so
    form = {"csrf": _csrf(page.text)}

    async def test(name: str) -> Any:
        return await owner.browser.post(f"{route}/test", data={**form, "name": name})

    assert "resana_stand_in_" in (await test("telegram")).text
    assert (await test("zoom")).status_code == 404  # it has no test
    assert (await test("conn_unknown")).status_code == 404

    key = secrets.token_hex(6)
    shown = await owner.browser.get(f"/orgs/{org}/integrations")
    await owner.browser.post(
        f"/orgs/{org}/integrations",
        data={"csrf": _csrf(shown.text), "provider": "slack", "channel": "#ops",
              "bot_token": f"https://hooks.slack.com/services/T1/B1/{key}"},
    )  # fmt: skip
    found = (await owner.browser.get(route)).text
    assert "#ops" in found
    connection = found.split('value="conn_')[1].split('"')[0]
    works = await test(f"conn_{connection}")
    assert works.status_code == 200, works.text[:300]
    assert await StandIn(bots.base, bots.http, f"services/T1/B1/{key}").sent("slack", 0) == []
    stranger = await sign_up(core, "Connection Stranger")
    other = await new_org(core, stranger, "Elsewhere Co")
    there = await stranger.browser.get(f"/orgs/{other}/health")
    refused = await stranger.browser.post(
        f"/orgs/{other}/health/test",
        data={"csrf": _csrf(there.text), "name": f"conn_{connection}"},
    )
    assert refused.status_code == 404


async def test_a_private_notice_is_marked_so_it_stays_out(core: Core) -> None:
    owner = await sign_up(core, "Private Notice")
    org = await new_org(core, owner, "Private Co")
    async with core.rt.sessionmaker() as session, session.begin():
        await comms.notify_users(
            session, core.rt, org_id=org, product="core", user_ids=[owner.user_id],
            kind="approval_requested", title="A private request", body=None, link=None, private=True,
        )  # fmt: skip
    seen = await core.http.get(f"{W}/deliveries", headers=await workspace_auth(core, owner))
    assert all(i["kind"] != "private" for i in seen.json()["items"])
    assert "private request" not in seen.text
