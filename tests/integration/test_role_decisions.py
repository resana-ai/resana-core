"""Approval belongs to the authorized person who asked, bound to one exact transition."""

import pytest
from harness import Core, Person, accept_invitation, new_org, sign_up
from test_agent_actions import _for

from resana_core.models import Approval, Membership

pytestmark = pytest.mark.integration

ACTION = "core.change_member_role"
BASE = "/platform/v1"


async def team(core: Core) -> tuple[Person, Person, str]:
    owner = await sign_up(core, "Role reviewer")
    worker = await sign_up(core, "Target colleague")
    org = await new_org(core, owner, "Role changes")
    invite = await core.http.post(
        f"{BASE}/orgs/{org}/invitations",
        json={"email": worker.email, "role": "viewer"},
        headers=owner.auth(org),
    )
    assert invite.status_code == 201
    await accept_invitation(core, worker)
    return owner, worker, org


async def current(core: Core, org: str, user_id: str) -> str:
    async with core.rt.sessionmaker() as session:
        return (await session.get_one(Membership, (org, user_id))).role


async def test_member_role_requires_exact_initiating_manager_and_fresh_roles(core: Core) -> None:
    owner, worker, org = await team(core)
    gateway = core.rt.ai.tools
    me = _for(owner.user_id, org)
    request = {"user_id": worker.user_id, "expected_role": "viewer", "role": "interviewer"}
    for bad in (
        {"user_id": worker.user_id, "role": "admin"},
        {**request, "role": "missing"},
        {**request, "role": "viewer"},
        {**request, "user_id": owner.user_id, "expected_role": "owner"},
        {**request, "expected_role": "admin"},
    ):
        refused = await gateway.call(me, ACTION, bad)
        assert refused.status in {"error", "denied"}
        assert not refused.approval_id
    unauthorized = await gateway.call(
        _for(worker.user_id, org),
        ACTION,
        {"user_id": owner.user_id, "expected_role": "owner", "role": "viewer"},
    )
    assert not unauthorized.approval_id
    asked = await gateway.call(me, ACTION, request)
    assert asked.status == "pending_approval"
    assert await current(core, org, worker.user_id) == "viewer"
    async with core.rt.sessionmaker() as session:
        pending = await session.get_one(Approval, asked.approval_id)
        assert pending.subject_only
        assert pending.on_behalf_of == owner.user_id
        assert pending.payload == request
        assert not pending.editable
        assert pending.action_class == "critical"
        for marker in (owner.user_id, worker.user_id, "Target colleague", "viewer", "interviewer"):
            assert marker in pending.summary_i18n["en"]
        assert "مصاحبه" in pending.summary_i18n["fa"]
    target = f"{BASE}/approvals/{asked.approval_id}/decision"
    peer = await core.http.post(target, json={"decision": "approve"}, headers=worker.auth(org))
    assert peer.status_code == 404
    edited = await core.http.post(
        target, json={"decision": "approve", "edits": {"role": "admin"}}, headers=owner.auth(org)
    )
    assert edited.status_code == 422
    assert await current(core, org, worker.user_id) == "viewer"
    decided = await core.http.post(target, json={"decision": "approve"}, headers=owner.auth(org))
    assert decided.status_code == 200
    done = await gateway.call(me, ACTION, request)
    assert done.status == "ok", done
    assert await current(core, org, worker.user_id) == "interviewer"
    again = await gateway.call(me, ACTION, request)
    assert again.status in {"denied", "error"}
    assert not again.approval_id
    assert await current(core, org, worker.user_id) == "interviewer"


async def test_stale_or_rejected_role_proposal_does_not_write(core: Core) -> None:
    owner, worker, org = await team(core)
    gateway = core.rt.ai.tools
    me = _for(owner.user_id, org)
    args = {"user_id": worker.user_id, "expected_role": "viewer", "role": "recruiter"}
    for verdict in ("reject", "approve"):
        proposal = await gateway.call(me, ACTION, args)
        assert proposal.status == "pending_approval"
        response = await core.http.post(
            f"{BASE}/approvals/{proposal.approval_id}/decision",
            json={"decision": verdict},
            headers=owner.auth(org),
        )
        assert response.status_code == 200
        assert await current(core, org, worker.user_id) == "viewer"
    changed = await core.http.patch(
        f"{BASE}/orgs/{org}/members/{worker.user_id}",
        json={"role": "employee"},
        headers=owner.auth(org),
    )
    assert changed.status_code == 200
    stale = await gateway.call(me, ACTION, args)
    assert stale.status in {"denied", "error"}
    assert not stale.approval_id or stale.approval_id == proposal.approval_id
    assert await current(core, org, worker.user_id) == "employee"
    stale_write = await core.http.patch(
        f"{BASE}/orgs/{org}/members/{worker.user_id}",
        json={"role": "recruiter", "expected_role": "viewer"},
        headers=owner.auth(org),
    )
    assert stale_write.status_code == 409
    assert await current(core, org, worker.user_id) == "employee"
