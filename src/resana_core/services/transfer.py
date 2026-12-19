"""Take an organization's setup out as one JSON file, or bring it into another.

The file holds what people wrote (AI guide, automations, agents, shared prompts) and never a
secret, a person or a candidate. What comes in is checked by the same rules as a form; every
automation and agent arrives paused and belongs to the person who imported it.
"""

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.errors import ProblemError, invalid
from resana_core.models import Org, User
from resana_core.services import ai_guide, automations, library, org_agents

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

FORMAT = "resana-setup"
VERSION = 1
MAX_BYTES = 1_000_000
PARTS = ("guide", "prompts", "agents", "automations")
AGENT = ("name", "purpose", "instructions", "tools", "autonomy", "limits", "schedule", "task",
         "shared")  # fmt: skip
RULE = ("name", "trigger", "conditions", "ask_first", "actions", "max_per_day", "sentence")


async def export(session: AsyncSession, *, org: Org, actor: User) -> dict[str, Any]:
    guide = await ai_guide.current(session, org.id)
    agents = [a for a in await org_agents.visible(session, org.id, actor.id) if a.shared]
    out = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "organization": org.name,
        "guide": ai_guide.clean(guide.body) if guide else None,
        "prompts": [
            {"title": p.title, "text": v.text}
            for p, v in await library.listing(session, org.id, actor.id)
            if p.shared
        ],
        "agents": [{"ref": a.id, **{k: org_agents.view(a)[k] for k in AGENT}} for a in agents],
        "automations": [
            {k: automations.view(r).get(k) for k in RULE}
            for r in await automations.listing(session, org.id)
        ],
    }
    await _audit(session, org.id, actor.id, "setup.exported", {})
    return out


async def _audit(
    session: AsyncSession, org_id: str, actor_id: str, action: str, meta: dict[str, Any]
) -> None:
    await audit.record(
        session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": actor_id},
        action=action,
        subject=org_id,
        meta=meta,
    )


def parse(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_BYTES:
        raise invalid("the file is larger than 1 MB", field="file")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise invalid("the file is not JSON", field="file") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise invalid("this is not a Resana setup file", field="file")
    if data.get("version") != VERSION:
        raise invalid("this file was made by a different version", field="file")
    return data


def _rows(data: dict[str, Any], part: str) -> list[dict[str, Any]]:
    rows = data.get(part) or []
    if not isinstance(rows, list) or len(rows) > 100 or any(not isinstance(r, dict) for r in rows):
        raise invalid("must be a list of at most 100 entries", field=part)
    return rows


async def bring_in(
    session: AsyncSession,
    rt: Runtime,
    *,
    org: Org,
    actor: User,
    data: dict[str, Any],
    parts: list[str],
    apply: bool,
) -> list[dict[str, Any]]:
    """What each entry does. Without ``apply`` nothing stays: every entry is written and undone,
    so the preview passes exactly the checks the import passes."""
    out: list[dict[str, Any]] = []
    outer = await session.begin_nested()

    async def one(part: str, name: str, work: Any) -> Any:
        try:
            async with session.begin_nested():
                made = await work
        except ProblemError as exc:
            out.append({"part": part, "name": name, "ok": False, "reason": exc.detail})
            return None
        out.append({"part": part, "name": name, "ok": True, "reason": None})
        return made

    if "guide" in parts and isinstance(data.get("guide"), dict):
        now = await ai_guide.current(session, org.id)
        await one(
            "guide",
            org.name,
            ai_guide.save(
                session,
                org_id=org.id,
                actor_id=actor.id,
                body=data["guide"],
                version=now.version if now else 0,
            ),
        )
    if "prompts" in parts:
        for row in _rows(data, "prompts"):
            title, text = str(row.get("title") or ""), str(row.get("text") or "")
            await one(
                "prompts",
                title,
                library.save(
                    session, org_id=org.id, user_id=actor.id, title=title, text=text, shared=True
                ),
            )
    renamed: dict[str, str] = {}  # agent of the file -> the agent made here
    if "agents" in parts:
        for row in _rows(data, "agents"):
            made = await one(
                "agents",
                str(row.get("name") or ""),
                org_agents.save(
                    session,
                    rt,
                    org_id=org.id,
                    actor=actor,
                    raw={k: row.get(k) for k in AGENT},
                    status="paused",
                ),
            )
            if made is not None and row.get("ref"):
                renamed[org_agents.PREFIX + str(row["ref"])] = org_agents.ref(made)
    if "automations" in parts:
        for row in _rows(data, "automations"):
            await one(
                "automations",
                str(row.get("name") or ""),
                _rule(session, rt, org, actor, row, renamed),
            )
    if not apply:
        await outer.rollback()
        return out
    await outer.commit()
    done = {p: sum(1 for i in out if i["part"] == p and i["ok"]) for p in PARTS}
    await _audit(session, org.id, actor.id, "setup.imported", done)
    return out


async def _rule(
    session: AsyncSession,
    rt: Runtime,
    org: Org,
    actor: User,
    row: dict[str, Any],
    renamed: dict[str, str],
) -> Any:
    given = row.get("actions")
    actions = [
        {**a, "agent": renamed.get(str(a.get("agent")), a.get("agent"))}
        if isinstance(a, dict) and a.get("type") == "agent"
        else a
        for a in (given if isinstance(given, list) else [])
    ]
    return await automations.save(
        session, rt, org_id=org.id, actor=actor, raw={**{k: row.get(k) for k in RULE},
                                                      "actions": actions},
        active=False, new_agents=frozenset(renamed.values()),
    )  # fmt: skip
