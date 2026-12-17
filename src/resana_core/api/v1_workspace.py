"""What an organization and its people set up for themselves: the AI guide, automations, their
agents, the home page and briefs, saved prompts, search, AI use, connection health and the file
that moves a setup to another organization."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from resana_core.deps import Authed, Caller, Db, OrgHint, Rt, UserCaller, org_scope
from resana_core.errors import forbidden
from resana_core.services import (
    access,
    ai_guide,
    ai_usage,
    automations,
    briefs,
    deliveries,
    health,
    library,
    org_agents,
    orgs,
    search,
    transfer,
    work,
)

router = APIRouter(prefix="/platform/v1/workspace", tags=["workspace"])
Limit = Annotated[int, Query(ge=1, le=100)]


class GuideIn(BaseModel):
    version: int = Field(ge=0, description="The version you edited; 0 when there is none yet")
    voice: str = ""
    facts: list[str] = []
    wording: list[str] = []
    avoid: list[str] = []


class AutomationIn(BaseModel):
    name: str
    trigger: dict[str, Any]
    conditions: list[dict[str, Any]] = []
    ask_first: bool = Field(
        default=False, description="Always true when an action leaves the organization"
    )
    send_without_asking: bool = Field(
        default=False, description="Owners and admins only: let such a rule run unasked"
    )
    actions: list[dict[str, Any]]
    max_per_day: int = 50
    revision: int | None = None


class AgentIn(BaseModel):
    name: str
    purpose: str = ""
    instructions: str
    tools: list[str] = []
    autonomy: str = "act_with_approval"
    limits: dict[str, int] = {}
    schedule: dict[str, Any] | None = None
    task: str | None = None
    shared: bool = True
    revision: int | None = None


class StatusIn(BaseModel):
    active: bool


class PromptIn(BaseModel):
    title: str
    text: str
    shared: bool = False
    note: str = ""
    version: int | None = Field(default=None, description="The version you edited")


class LayoutIn(BaseModel):
    cards: list[str] | None = Field(description="In order; null goes back to the usual layout")


class AccessIn(BaseModel):
    rules: dict[str, list[str]]


async def _user(session: Db, who: Caller, org: str | None, area: str | None = None) -> str:
    """The org, after checking the person's role for ``area``."""
    org_id = await org_scope(session, who, org)
    if area:
        await access.require(session, org_id, who.me.id, area)
    return org_id


def _person_only(who: Caller) -> None:
    """Rules, agents and AI instructions are a person's to change: an agent proposes them."""
    if who.kind != "user":
        raise forbidden("a person has to change this")


@router.get("/ai-guide")
async def get_guide(who: Authed, session: Db, org: OrgHint) -> dict[str, Any]:
    """The organization's guide for AI writing. A product adds ``text`` to its own prompts."""
    org_id = await org_scope(session, who, org)
    guide = await ai_guide.current(session, org_id)
    return {**ai_guide.view(guide), "text": ai_guide.text_of(guide.body) if guide else ""}


@router.put("/ai-guide")
async def put_guide(body: GuideIn, who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "ai_guide")
    fields = body.model_dump(exclude={"version"})
    return ai_guide.view(
        await ai_guide.save(
            session, org_id=org_id, actor_id=who.me.id, body=fields, version=body.version
        )
    )


@router.get("/deliveries")
async def list_deliveries(
    who: UserCaller,
    session: Db,
    org: OrgHint,
    channel: str = "",
    state: str = "",
    before: datetime | None = None,
) -> dict[str, Any]:
    """What was sent for the organization, newest first. Never to whom or what it said."""
    org_id = await org_scope(session, who, org)
    await orgs.require_role(session, org_id, who.me.id, orgs.MANAGERS)
    page = await deliveries.listing(session, org_id, channel=channel, state=state, before=before)
    return {**page, "last_30_days": await deliveries.totals(session, org_id)}


@router.post("/deliveries/{delivery_id}/retry", status_code=202)
async def retry_delivery(
    delivery_id: str, who: UserCaller, session: Db, org: OrgHint
) -> dict[str, Any]:
    """Send a failed one again. One without an answer from its provider is refused (409)."""
    _person_only(who)
    org_id = await org_scope(session, who, org)
    await orgs.require_role(session, org_id, who.me.id, orgs.MANAGERS)
    await deliveries.retry(session, org_id, delivery_id, who.me)
    return {"id": delivery_id, "status": "queued"}


@router.get("/automations")
async def list_automations(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org, "automations")
    return {"items": [automations.view(r) for r in await automations.listing(session, org_id)]}


@router.post("/automations", status_code=201)
async def create_automation(
    body: AutomationIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    """Saved paused: try it, then switch it on."""
    _person_only(who)
    org_id = await _user(session, who, org, "automations")
    raw = body.model_dump(exclude={"revision"})
    return automations.view(
        await automations.save(session, rt, org_id=org_id, actor=who.me, raw=raw, active=False)
    )


@router.get("/automations/triggers")
async def list_triggers(
    who: UserCaller, session: Db, org: OrgHint, locale: str = "en"
) -> dict[str, Any]:
    org_id = await _user(session, who, org, "automations")
    return {"items": await automations.catalogue(session, org_id, locale)}


@router.post("/automations/trial")
async def try_automation(
    body: AutomationIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    """What it would have done with the last 30 days of events. Nothing is written or sent."""
    org_id = await _user(session, who, org, "automations")
    return await automations.trial(
        session, rt, org_id=org_id, actor=who.me, raw=body.model_dump(exclude={"revision"})
    )


@router.put("/automations/{automation_id}")
async def update_automation(
    automation_id: str, body: AutomationIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "automations")
    return automations.view(
        await automations.save(
            session,
            rt,
            org_id=org_id,
            actor=who.me,
            raw=body.model_dump(exclude={"revision"}),
            automation_id=automation_id,
            revision=body.revision,
        )
    )


@router.post("/automations/{automation_id}/status")
async def switch_automation(
    automation_id: str, body: StatusIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "automations")
    return automations.view(
        await automations.set_status(session, rt, org_id, automation_id, who.me, body.active)
    )


@router.delete("/automations/{automation_id}", status_code=204)
async def delete_automation(automation_id: str, who: UserCaller, session: Db, org: OrgHint) -> None:
    _person_only(who)
    org_id = await _user(session, who, org, "automations")
    await automations.remove(session, org_id, automation_id, who.me)


@router.get("/automations/{automation_id}/runs")
async def automation_runs(
    automation_id: str, who: UserCaller, session: Db, org: OrgHint, limit: Limit = 30
) -> dict[str, Any]:
    org_id = await _user(session, who, org, "automations")
    await automations.get(session, org_id, automation_id)
    rows = await automations.runs(session, org_id, automation_id, limit)
    return {"items": [automations.run_view(r) for r in rows]}


@router.get("/agents")
async def list_agents(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    rows = await org_agents.visible(session, org_id, who.me.id)
    return {"items": [org_agents.view(r) for r in rows]}


@router.post("/agents", status_code=201)
async def create_agent(
    body: AgentIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "agents")
    raw = body.model_dump(exclude={"revision"})
    return org_agents.view(await org_agents.save(session, rt, org_id=org_id, actor=who.me, raw=raw))


@router.put("/agents/{agent_id}")
async def update_agent(
    agent_id: str, body: AgentIn, who: UserCaller, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "agents")
    return org_agents.view(
        await org_agents.save(
            session,
            rt,
            org_id=org_id,
            actor=who.me,
            raw=body.model_dump(exclude={"revision"}),
            agent_id=agent_id,
            revision=body.revision,
        )
    )


@router.post("/agents/{agent_id}/status")
async def switch_agent(
    agent_id: str, body: StatusIn, who: UserCaller, session: Db, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "agents")
    return org_agents.view(
        await org_agents.set_status(session, org_id, agent_id, who.me, body.active)
    )


@router.delete("/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, who: UserCaller, session: Db, org: OrgHint) -> None:
    _person_only(who)
    org_id = await _user(session, who, org, "agents")
    await org_agents.remove(session, org_id, agent_id, who.me)


@router.get("/home")
async def home(who: UserCaller, session: Db, org: OrgHint, locale: str = "en") -> dict[str, Any]:
    """What waits for the person across products, and what cannot wait."""
    org_id = await _user(session, who, org)
    row = await orgs.get_org(session, org_id)
    role = await orgs.role_of(session, org_id, who.me.id)
    seen = await work.read(session, user=who.me, org=row, role=role, locale=locale)
    return {
        "cards": [c.view() for c in seen["cards"]],
        "first": [{**i, "at": i["at"].isoformat() if i["at"] else None} for i in seen["first"]],
        "available": work.available(row, role),
    }


@router.put("/home/layout")
async def home_layout(body: LayoutIn, who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    row = await orgs.get_org(session, org_id)
    role = await orgs.role_of(session, org_id, who.me.id) or ""
    return {
        "cards": await work.save_layout(
            session, user_id=who.me.id, org=row, role=role, cards=body.cards
        )
    }


@router.get("/briefs")
async def list_briefs(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    rows = await briefs.recent(session, who.me.id, org_id)
    plan = await briefs.plan(session, who.me.id, org_id)
    return {"items": [briefs.view(r) for r in rows], "plan": briefs.plan_view(plan)}


@router.get("/search")
async def find(
    who: UserCaller,
    session: Db,
    org: OrgHint,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    kind: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    since: Annotated[str, Query(description="First local creation day, YYYY-MM-DD")] = "",
    until: Annotated[str, Query(description="Last local creation day, YYYY-MM-DD")] = "",
) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    row = await orgs.get_org(session, org_id)
    role = await orgs.role_of(session, org_id, who.me.id) or ""
    return await search.find(
        session,
        org=row,
        role=role,
        user_id=who.me.id,
        q=q,
        kind=kind,
        page=page,
        since=since,
        until=until,
        tz=who.me.timezone,
    )


@router.get("/prompts")
async def list_prompts(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    return {
        "items": [library.view(p, v) for p, v in await library.listing(session, org_id, who.me.id)]
    }


@router.post("/prompts", status_code=201)
async def create_prompt(
    body: PromptIn, who: UserCaller, session: Db, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "prompts")
    row = await library.save(
        session,
        org_id=org_id,
        user_id=who.me.id,
        title=body.title,
        text=body.text,
        shared=body.shared,
        note=body.note,
    )
    return library.view(row, (await library.versions(session, row.id))[0])


@router.put("/prompts/{prompt_id}")
async def update_prompt(
    prompt_id: str, body: PromptIn, who: UserCaller, session: Db, org: OrgHint
) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "prompts")
    row = await library.save(
        session,
        org_id=org_id,
        user_id=who.me.id,
        title=body.title,
        text=body.text,
        shared=body.shared,
        note=body.note,
        prompt_id=prompt_id,
        base=body.version,
    )
    used = next(v for v in await library.versions(session, row.id) if v.version == row.version)
    return library.view(row, used)


@router.get("/ai-usage")
async def usage(who: UserCaller, session: Db, org: OrgHint, days: int = 30) -> dict[str, Any]:
    org_id = await _user(session, who, org, "usage")
    return await ai_usage.report(session, org_id, days=days, tz=who.me.timezone)


@router.get("/health")
async def connection_health(who: UserCaller, session: Db, rt: Rt, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    await orgs.require_role(session, org_id, who.me.id, orgs.MANAGERS)
    return await health.report(session, rt, org_id)


@router.get("/access")
async def get_access(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    org_id = await _user(session, who, org)
    return {"areas": access.view(await orgs.get_org(session, org_id))}


@router.put("/access")
async def put_access(body: AccessIn, who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org)
    return {
        "areas": await access.save(
            session, org_id=org_id, actor_id=who.me.id, rules=dict(body.rules)
        )
    }


@router.get("/export")
async def export_setup(who: UserCaller, session: Db, org: OrgHint) -> dict[str, Any]:
    _person_only(who)
    org_id = await _user(session, who, org, "export")
    return await transfer.export(session, org=await orgs.get_org(session, org_id), actor=who.me)
