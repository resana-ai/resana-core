"""A one-time pass is for the run and the arguments a person approved, and does not outlive the call."""

import json
import secrets
from datetime import timedelta
from typing import Any

import pytest
from harness import Core, accept_invitation, new_org, service, sign_up
from mcp.types import CallToolResult
from sqlalchemy import func, select

from resana_core.agents import policy
from resana_core.mcp.federation import Federation, ProductUnavailableError
from resana_core.mcp.gateway import Gateway, Principal, ToolSpec
from resana_core.models import LedgerEntry, PolicyGrant

pytestmark = pytest.mark.integration
ACTION = "testprod.send_offer"


async def _grant(
    core: Core, org: str, person: str, run: str | None, arguments: dict[str, Any]
) -> None:
    async with core.rt.sessionmaker() as session, session.begin():
        await policy.grant(
            session, org_id=org, user_id=person, agent="helper", action=ACTION,
            approval_id=f"apr_{secrets.token_hex(6)}", run_id=run, arguments=arguments,
            ttl=timedelta(minutes=5),
        )  # fmt: skip


async def test_a_pass_covers_only_its_own_run_and_arguments(core: Core) -> None:
    person = await sign_up(core, "Pass Holder")
    org = await new_org(core, person, "Pass Co")
    mine = await service(core, "testprod-api", org)
    approved = {"job_id": "job_backend", "candidate": "Sara", "salary": 900}
    await _grant(core, org, person.user_id, "run_one", approved)

    async def check(**more: Any) -> str:
        answer = await core.http.post(
            "/platform/v1/policies/check", headers=mine,
            json={"agent": "helper", "action": ACTION, "tool_class": "outward",
                  "subject": f"user:{person.user_id}", **more},
        )  # fmt: skip
        assert answer.status_code == 200, answer.text
        return str(answer.json()["decision"])

    assert await check() == "approval"  # names no content: a pass with content is not used
    assert await check(run_id="run_one") == "approval"
    assert await check(arguments={}) == "approval"
    assert await check(run_id="run_two", arguments=approved) == "approval"
    assert await check(run_id="run_one", arguments={**approved, "salary": 9000}) == "approval"
    assert await check(run_id="run_one", arguments={**approved, "note": "x"}) == "approval"
    stranger = await sign_up(core, "Pass Taker")
    invited = await core.http.post(
        f"/platform/v1/orgs/{org}/invitations", headers=person.auth(org),
        json={"email": stranger.email, "role": "employee"},
    )  # fmt: skip
    assert invited.status_code == 201, invited.text
    await accept_invitation(core, stranger)
    taken = await core.http.post(
        "/platform/v1/policies/check", headers=stranger.auth(org),
        json={"agent": "helper", "action": ACTION, "tool_class": "outward", "run_id": "run_one",
              "subject": f"user:{person.user_id}", "arguments": approved},
    )  # fmt: skip
    assert taken.status_code == 200, taken.text
    assert taken.json()["decision"] == "approval"  # a colleague cannot use or waste the pass
    assert await check(run_id="run_one", arguments=approved) == "allow"
    assert await check(run_id="run_one", arguments=approved) == "approval"  # once


async def test_the_pass_of_a_product_approval_is_for_the_content_that_was_approved(
    core: Core,
) -> None:
    person = await sign_up(core, "Payload Approver")
    org = await new_org(core, person, "Payload Co")
    mine = await service(core, "testprod-api", org)
    call = {"agent": "helper", "action": ACTION, "tool_class": "outward",
            "subject": f"user:{person.user_id}"}  # fmt: skip

    async def check(**more: Any) -> str:
        answer = await core.http.post(
            "/platform/v1/policies/check", headers=mine, json={**call, **more}
        )
        assert answer.status_code == 200, answer.text
        return str(answer.json()["decision"])

    async def approved(payload: dict[str, Any], edits: dict[str, Any] | None = None) -> None:
        asked = await core.http.post(
            "/platform/v1/approvals", headers=mine,
            json={**call, "title": "Send", "payload": payload,
                  "idempotency_key": secrets.token_hex(8)},
        )  # fmt: skip
        assert asked.status_code in (200, 201), asked.text
        said = await core.http.post(
            f"/platform/v1/approvals/{asked.json()['id']}/decision", headers=person.auth(org),
            json={"decision": "approve", **({"edits": edits} if edits else {})},
        )  # fmt: skip
        assert said.status_code == 200, said.text

    sent = {"name": "سارا احمدی", "pay": {"to": 5, "from": 4.0}, "tags": ["الف", "ب"]}
    await approved(sent)
    assert await check(arguments={**sent, "name": "مریم"}) == "approval"  # other content, same name
    assert await check() == "approval"
    # the other order, 4 for 4.0, and an optional field written as null
    turned = {"note": None, "tags": ["الف", "ب"], "pay": {"from": 4, "to": 5}, "name": "سارا احمدی"}
    assert await check(arguments=turned) == "allow"
    assert await check(arguments=turned) == "approval"  # once

    await approved(sent, {"name": "مریم"})
    assert await check(arguments=sent) == "approval"  # what the person changed is what was approved
    assert await check(arguments={**sent, "name": "مریم"}) == "allow"

    await approved({})  # nothing was shown to the person but the action itself
    assert await check() == "allow"
    assert await check() == "approval"


def test_order_and_escaping_do_not_change_the_hash() -> None:
    one = {"نام": "سارا", "b": [1, {"x": 2.0}]}
    escaped = json.loads(json.dumps({"b": [1.0, {"x": 2}], "نام": "سارا"}))
    assert policy.content_hash(one) == policy.content_hash(escaped)
    assert policy.content_hash(one) != policy.content_hash({**one, "b": [{"x": 2.0}, 1]})
    assert policy.content_hash(one) == policy.content_hash({**one, "c": None})
    assert policy.content_hash({"a": {"b": None}}) == policy.content_hash({"a": {}})
    assert policy.content_hash(one) != policy.content_hash({**one, "c": False})


async def test_an_unused_pass_ends_with_its_call(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The product here never checks again, so nothing uses the pass."""
    for failure in (None, ProductUnavailableError("testprod"), RuntimeError("cut off")):
        await _unused(core, monkeypatch, failure)


async def _unused(core: Core, monkeypatch: pytest.MonkeyPatch, failure: Exception | None) -> None:
    person = await sign_up(core, "Pass Leaver")
    org = await new_org(core, person, "Leftover Co")
    gateway = core.rt.ai.tools
    approval = f"apr_{secrets.token_hex(6)}"

    async def prepared(*_: Any) -> Any:
        async with core.rt.sessionmaker() as session, session.begin():
            await policy.grant(
                session, org_id=org, user_id=person.user_id, agent="helper", action=ACTION,
                approval_id=approval, run_id=None, arguments={"a": 1}, ttl=timedelta(minutes=5),
            )  # fmt: skip
        return "tc_none", {"a": 1}, approval, "token"

    async def called(*_: Any, **__: Any) -> Any:
        if failure:
            raise failure
        raise ProductUnavailableError("testprod")

    async def resolved(*_: Any) -> ToolSpec:
        return ToolSpec(
            name=ACTION, product="testprod", tool="send_offer", title=None, description="",
            input_schema={}, annotations={}, tool_class="outward",
        )  # fmt: skip

    monkeypatch.setattr(Gateway, "_prepare", prepared)
    monkeypatch.setattr(Gateway, "resolve", resolved)
    monkeypatch.setattr(Federation, "call_tool", called)
    caller = Principal(
        user_id=person.user_id, org_id=org, agent="helper", client_id="resana-copilot"
    )
    if isinstance(failure, RuntimeError):
        with pytest.raises(RuntimeError):
            await gateway.call(caller, ACTION, {"a": 1})
    else:
        assert (await gateway.call(caller, ACTION, {"a": 1})).status == "error"
    async with core.rt.sessionmaker() as session:
        left = await session.scalar(
            select(func.count()).select_from(PolicyGrant).where(PolicyGrant.approval_id == approval)
        )
    assert left == 0


async def test_the_ledger_tells_what_a_product_did_not_what_it_asked(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A product that answers "waiting for a yes" has done nothing yet."""
    for status in ("pending_approval", "sent"):
        await _written(core, monkeypatch, status)


async def _written(core: Core, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    person = await sign_up(core, "Ledger Reader")
    org = await new_org(core, person, "Ledger Co")
    gateway = core.rt.ai.tools
    spec = ToolSpec(
        name=ACTION, product="testprod", tool="send_offer", title=None, description="",
        input_schema={}, annotations={}, tool_class="outward",
    )  # fmt: skip

    async def resolved(*_: Any) -> ToolSpec:
        return spec

    async def prepared(*_: Any) -> Any:
        return "tc_none", {"a": 1}, None, "token"

    async def called(*_: Any, **__: Any) -> CallToolResult:
        return CallToolResult(content=[], structured_content={"status": status})

    monkeypatch.setattr(Gateway, "resolve", resolved)
    monkeypatch.setattr(Gateway, "_prepare", prepared)
    monkeypatch.setattr(Federation, "call_tool", called)
    caller = Principal(
        user_id=person.user_id, org_id=org, agent="helper", client_id="resana-copilot"
    )
    assert (await gateway.call(caller, ACTION, {"a": 1})).result == {"status": status}
    async with core.rt.sessionmaker() as session:
        written = await session.scalar(
            select(func.count()).select_from(LedgerEntry).where(LedgerEntry.org_id == org)
        )
    assert written == (status == "sent")
