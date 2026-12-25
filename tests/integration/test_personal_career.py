"""The person's workspace owner cannot inspect career inputs or receipts."""

from pathlib import Path
from runpy import run_path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from harness import Core, Person
from sqlalchemy.engine import Connection
from test_agents_api import V1, _team

from resana_core import audit
from resana_core.agents import approvals, service
from resana_core.mcp.core_tools import request_approval
from resana_core.mcp.gateway import Principal, ToolContext
from resana_core.models import AgentRun

pytestmark = pytest.mark.integration
CAREER = "resana.talent_copilot"
RUNS = f"{V1}/agents/runs"


async def _is_private(core: Core, org: str, owner: Person, person: Person, run: str) -> None:
    mine = await core.http.get(f"{RUNS}/{run}", headers=person.auth(org))
    assert mine.status_code == 200
    for suffix in ("", "/steps"):
        assert (
            await core.http.get(f"{RUNS}/{run}{suffix}", headers=owner.auth(org))
        ).status_code == 404
    history = await core.http.get(RUNS, headers=owner.auth(org))
    assert history.status_code == 200
    assert run not in history.text


async def test_private_before_any_tool_and_fixed_lookup_accepts_only_one_input(core: Core) -> None:
    owner, org, (person,) = await _team(core, "employee")
    for task, key, value in [
        ("separ_rights", "question", "حقوقم را کامل نمی‌دهند؛ چه حقی دارم؟"),
        ("tajrobe_find_session", "code", "TJB-ABC38976"),
    ]:
        body = {"agent": CAREER, "playbook": task, "inputs": {key: value}}
        for extra in (
            {"message": "another operation"},
            {"inputs": {key: "!"}},
            {"inputs": {key: value, "title": "other"}},
        ):
            bad = await core.http.post(RUNS, json={**body, **extra}, headers=person.auth(org))
            assert bad.status_code == 422
        made = await core.http.post(RUNS, json=body, headers=person.auth(org))
        assert made.status_code == 201, made.text
        run = made.json()["id"]
        await _is_private(core, org, owner, person, run)
        another = await core.http.post(
            f"{RUNS}/{run}/messages",
            json={"content": "another operation"},
            headers=person.auth(org),
        )
        assert another.status_code == 409


def _backfill(conn: Connection) -> None:
    script = (
        Path(__file__).resolve().parents[2] / "migrations/versions/0045_personal_career_runs.py"
    )
    version = run_path(str(script))
    with Operations.context(MigrationContext.configure(conn)):
        version["upgrade"]()
        version["upgrade"]()
        version["downgrade"]()


async def test_personal_decision_stays_private_through_the_core_tool(core: Core) -> None:
    owner, org, (person,) = await _team(core, "employee")
    made = await core.http.post(
        RUNS,
        json={"agent": CAREER, "message": "Ask me which role I want"},
        headers=person.auth(org),
    )
    assert made.status_code == 201, made.text
    run = made.json()["id"]
    principal = Principal(
        user_id=person.user_id, org_id=org, agent=CAREER, client_id="resana-core", run_id=run
    )
    async with core.rt.sessionmaker() as db, db.begin():
        ctx = ToolContext(db, core.rt, principal, core.rt.ai.tools)
        proposal = await request_approval(ctx, {"title": "Preferred role"})
        assert proposal["subject_only"] is True
        card = proposal["id"]
    await _is_private(core, org, owner, person, run)
    path = f"{V1}/approvals/{card}"
    assert (await core.http.get(path, headers=owner.auth(org))).status_code == 404
    assert (await core.http.get(path, headers=person.auth(org))).status_code == 200
    rejected = await core.http.post(
        f"{path}/decision", json={"decision": "reject"}, headers=person.auth(org)
    )
    assert rejected.status_code == 200
    await _is_private(core, org, owner, person, run)
    seen = await core.http.get(f"{V1}/audit/events", headers=owner.auth(org))
    assert card not in seen.text


async def test_legacy_career_receipts_preserve_the_complete_audit_chain(core: Core) -> None:
    owner, org, (person,) = await _team(core, "employee")
    body = {"agent": CAREER, "message": "Review my career plans"}
    made = await core.http.post(RUNS, json=body, headers=person.auth(org))
    assert made.status_code == 201, made.text
    run = made.json()["id"]
    await _is_private(core, org, owner, person, run)
    async with core.rt.sessionmaker() as db, db.begin():
        legacy = await db.get(AgentRun, run)
        assert legacy
        assert legacy.private
        legacy.private = False
        approval, _ = await approvals.create(
            db,
            core.rt.settings,
            approvals.ApprovalRequest(
                org_id=org,
                product="core",
                action="core.question",
                tool_class="read",
                agent=CAREER,
                subject=f"user:{person.user_id}",
                kind="agent_question",
                title="Private decision",
                requested_by=CAREER,
                run_id=run,
            ),
        )
        card = approval.id
        ledger = await service.record(
            db,
            org_id=org,
            product="core",
            action="private_note",
            tool_class="write",
            agent=CAREER,
            run_id=run,
            on_behalf_of=person.user_id,
            reason="Personal",
            tool_input={"text": "Private note"},
            tool_output={"ok": True},
            approval_id=card,
        )
        receipt = ledger.id
        for subject in (card, "ordinary-record"):
            await audit.record(
                db,
                org_id=org,
                product="core",
                actor={"type": "user", "id": person.user_id},
                action="approval.approved",
                subject=subject,
            )
        before = await audit.verify_chain(db, org)
        assert before[0]
        await (await db.connection()).run_sync(_backfill)
        assert await audit.verify_chain(db, org) == before
    await _is_private(core, org, owner, person, run)
    for path, marker in [("approvals", card), ("agents/ledger", receipt)]:
        own = await core.http.get(f"{V1}/{path}", headers=person.auth(org))
        assert marker in own.text
        hidden = await core.http.get(f"{V1}/{path}", headers=owner.auth(org))
        assert hidden.status_code == 200
        assert marker not in hidden.text
    for response in (
        await core.http.get(f"{V1}/audit/events", headers=owner.auth(org)),
        await owner.browser.get(f"/orgs/{org}/audit"),
        await owner.browser.get(f"/orgs/{org}/audit?export=csv"),
    ):
        assert response.status_code == 200
        assert "ordinary-record" in response.text
        assert card not in response.text
        assert run not in response.text
