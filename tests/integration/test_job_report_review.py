"""Jaryan reports can arrive through an older MCP catalogue where anonymity was optional."""

from typing import Any
from uuid import uuid4

import pytest
from harness import Core, new_org, sign_up
from sqlalchemy import select

from resana_core.mcp.gateway import Gateway, Principal, ToolSpec
from resana_core.models import AgentToolCall, Approval, PolicyGrant

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
ACTION = "jaryan.report_job"


@pytest.fixture
async def reporter(core: Core, monkeypatch: pytest.MonkeyPatch) -> Principal:
    person = await sign_up(core, "Report author")
    org = await new_org(core, person, "Reader", install=False)

    async def resolve(*_: Any) -> ToolSpec:
        return ToolSpec(
            name=ACTION,
            product="jaryan",
            tool="report_job",
            description="Submit a report",
            input_schema={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "reason": {"type": "string"},
                    "description": {"type": "string"},
                    "anonymous": {"type": "boolean", "default": False},
                },
                "required": ["job_id", "reason"],
            },
            annotations={},
            tool_class="outward",
        )

    monkeypatch.setattr(Gateway, "resolve", resolve)
    return Principal(
        user_id=person.user_id,
        org_id=org,
        agent="resana.talent_copilot",
        client_id="resana-copilot",
        autonomy="act_with_approval",
    )


async def test_missing_or_coerced_privacy_choice_never_reaches_review(
    core: Core, reporter: Principal
) -> None:
    gateway = Gateway(core.rt)
    report = {"job_id": str(uuid4()), "reason": "wrong_info"}
    invalid = [{}, *({"anonymous": value} for value in (None, 1, 0, "true", "false", [], {}))]
    for fields in invalid:
        result = await gateway.call(reporter, ACTION, {**report, **fields})
        assert result.status == "error"
        assert "anonymous" in (result.message or "")
        assert result.approval_id is None
    async with core.rt.sessionmaker() as session:
        assert not await session.scalar(select(Approval.id).filter_by(org_id=reporter.org_id))
        assert not await session.scalar(select(AgentToolCall.id).filter_by(org_id=reporter.org_id))


@pytest.mark.parametrize("anonymous", [True, False])
async def test_report_confirmation_is_private_bilingual_and_immutable(
    core: Core, reporter: Principal, anonymous: bool
) -> None:
    gateway = Gateway(core.rt)
    report = {"job_id": str(uuid4()), "reason": "wrong_info", "anonymous": anonymous}
    result = await gateway.call(reporter, ACTION, report)
    assert result.status == "pending_approval"
    async with core.rt.sessionmaker() as session:
        card = await session.get(Approval, result.approval_id)
        assert card and card.on_behalf_of == reporter.user_id  # noqa: PT018
        assert card.subject_only
        assert card.editable == []
        assert card.payload == report
        assert ("on" if anonymous else "off") in card.summary_i18n["en"]
        assert "ناشناس" in card.summary_i18n["fa"]


async def test_replay_cannot_flip_anonymous_or_transfer_a_decision(
    core: Core, reporter: Principal
) -> None:
    gateway = Gateway(core.rt)
    report = {"job_id": str(uuid4()), "reason": "duplicate", "anonymous": True}
    result = await gateway.call(reporter, ACTION, report)
    assert result.status == "pending_approval"
    async with core.rt.sessionmaker() as session, session.begin():
        card = await session.get(Approval, result.approval_id)
        call = await session.get(AgentToolCall, result.tool_call_id)
        assert card is not None
        assert call is not None
        card.status = "approved"
        card.edited_payload = {**report, "anonymous": False}
        call.status = "decided_approved"
    outcome = await gateway.call(reporter, ACTION, report)
    assert outcome.status == "error"
    assert "review" in (outcome.message or "").lower()
    async with core.rt.sessionmaker() as session:
        assert not await session.scalar(
            select(PolicyGrant.id).where(PolicyGrant.approval_id == result.approval_id)
        )
