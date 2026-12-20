"""Bind a guided session request to this person's verified offering and time."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import forbidden, invalid
from resana_core.i18n import Translator
from resana_core.models import AgentRun

SEARCH = "tajrobe_choose_mentor"
TIMES = "tajrobe_open_times"
REQUEST = "tajrobe_request_session"
FIELDS = {
    SEARCH: {"topic"},
    TIMES: {"from_run", "offering_id"},
    REQUEST: {"from_run", "offering_id", "start", "goal"},
}
STEPS = {
    TIMES: (SEARCH, "tajrobe.find_mentors"),
    REQUEST: (TIMES, "tajrobe.get_mentor_slots"),
}


def _rows(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _contains(result: dict[str, Any], inputs: dict[str, str], step: str) -> bool:
    offering = inputs["offering_id"]
    if step == TIMES:
        return any(
            isinstance(item, dict)
            and item.get("type") == "session_1on1"
            and item.get("offering_id") == offering
            for mentor in _rows(result.get("mentors"))
            if isinstance(mentor, dict)
            for item in _rows(mentor.get("offerings"))
        )
    if result.get("offering_id") != offering or result.get("timezone") != "Asia/Tehran":
        return False
    return any(
        inputs["start"] == f"{day.get('day')}T{clock}{day.get('utc_offset')}"
        for day in _rows(result.get("days"))
        if isinstance(day, dict)
        for clock in _rows(day.get("times"))
    )


async def validated(
    session: AsyncSession,
    data: dict[str, Any],
    *,
    org_id: str,
    person: str | None,
    requester: str,
) -> dict[str, Any]:
    if not person or requester != person:
        raise forbidden("only the participant can prepare a booking")
    step = data["playbook"]
    fields = data.get("inputs")
    t = Translator("fa" if data.get("locale") == "fa" else "en")
    bad = invalid(t("agents.mentor_inputs"), field="inputs")
    if (
        data.keys() - {"playbook", "inputs", "locale"}
        or not isinstance(fields, dict)
        or set(fields) != FIELDS[step]
        or any(not isinstance(v, str) or not v.strip() for v in fields.values())
    ):
        raise bad
    values = {key: value.strip() for key, value in fields.items()}
    if step == SEARCH:
        if len(values["topic"]) > 100:
            raise bad
        return {**data, "inputs": values}
    if len(values["from_run"]) > 40:
        raise bad
    try:
        if str(UUID(values["offering_id"])) != values["offering_id"]:
            raise bad
        if step == REQUEST and (
            not 10 <= len(values["goal"]) <= 4000
            or datetime.fromisoformat(values["start"]).tzinfo is None
        ):
            raise bad
    except ValueError:
        raise bad from None
    prior, tool = STEPS[step]
    source = await session.get(AgentRun, values["from_run"])
    missing = invalid(t("agents.mentor_source"), field="inputs.from_run")
    if not (
        source
        and source.org_id == org_id
        and source.requested_by == source.on_behalf_of == person
        and source.agent == "resana.talent_copilot"
        and source.private
        and source.executor == "core"
        and source.status == "succeeded"
        and isinstance(source.input, dict)
        and isinstance(source.output, dict)
        and source.input.get("playbook") == prior
    ):
        raise missing
    results = source.output.get("results")
    if not isinstance(results, list) or len(results) != 1:
        raise missing
    evidence = results[0]
    if (
        not isinstance(evidence, dict)
        or evidence.get("tool") != tool
        or evidence.get("status") != "ok"
        or not isinstance(result := evidence.get("result"), dict)
        or "cut" in result
        or not _contains(result, values, step)
    ):
        raise missing
    # Neither read reserves a time. The gateway checks the live terms before
    # opening an approval, and again before executing the approved proposal.
    return {**data, "inputs": values}
