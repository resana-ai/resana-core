"""The assistant inside a product's page: short checked answers, a text refiner, and Copilot runs in
the shape the products' shared panel (``@resana/ui/ai``) reads.

All of it answers a signed-in person in one organization, with that person's own token.
"""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents import approvals, receipts, service
from resana_core.api.v1_ai import product_of
from resana_core.deps import Authed, Caller, Db, IdemHeader, OrgHint, Rt, org_scope
from resana_core.errors import ProblemError, forbidden, not_found
from resana_core.models import AgentRun, AgentStep
from resana_core.runtime import Runtime
from resana_core.services import assist

router = APIRouter(prefix="/platform/v1", tags=["ai"])

Task = Literal["summarize", "classify", "suggest", "explain", "draft"]
Action = Literal[
    "clearer",
    "shorten",
    "expand",
    "formal",
    "friendly",
    "fix",
    "stronger",
    "inclusive",
    "translate_fa",
    "translate_en",
    "custom",
]
Name = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_.-]+$")]
Locale = Literal["en", "fa"]
GIVEN = 16_000  # characters of page data one question may carry
PER_MINUTE = 60
TALENT = frozenset({"jaryan", "vitrin", "separ", "jooya", "masir", "tajrobe"})
STATUS = {
    "queued": "running",
    "running": "running",
    "awaiting_approval": "waiting_approval",
    "succeeded": "done",
}


class LabelIn(BaseModel):
    value: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=200)


class AssistIn(BaseModel):
    product: Name
    surface: Name
    task: Task
    locale: Locale = "en"
    title: str | None = Field(default=None, max_length=200)
    context: dict[str, Any]
    labels: list[LabelIn] | None = Field(default=None, min_length=2, max_length=12)
    instruction: str | None = Field(default=None, max_length=500)
    refresh: bool = False


class ItemIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=2000)


class ClassifyIn(BaseModel):
    product: Name
    surface: Name
    locale: Locale = "en"
    labels: list[LabelIn] = Field(min_length=2, max_length=12)
    items: list[ItemIn] = Field(min_length=1, max_length=25)
    instruction: str | None = Field(default=None, max_length=500)
    refresh: bool = False


class RefineIn(BaseModel):
    product: Name
    surface: Name
    locale: Locale = "en"
    field: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=8000)
    action: Action
    instruction: str | None = Field(default=None, max_length=500)
    facts: dict[str, Any] | None = None
    refresh: bool = False


class RunIn(BaseModel):
    goal: str = Field(min_length=3, max_length=2000)
    locale: Locale = "en"


class DecideIn(BaseModel):
    approval_id: str = Field(min_length=1, max_length=64)
    decision: Literal["approve", "reject"]


async def _ask(
    kind: str,
    body: AssistIn | ClassifyIn | RefineIn,
    who: Caller,
    session: AsyncSession,
    rt: Runtime,
    org: str | None,
) -> tuple[dict[str, Any], dict[str, Any] | None, str | None, str | None]:
    person = who.me  # 403 for a service: these answers are for the person looking at the page
    org_id = await org_scope(session, who, org)
    request = body.model_dump()
    given = {"context": request.get("context"), "facts": request.get("facts")}
    if len(json.dumps(given, ensure_ascii=False, default=str)) > GIVEN:
        raise ProblemError(413, "too_large", "the page data is too large for one question")
    allowed, retry = await rt.limiter.hit(
        f"ai-{kind}:{person.id}", limit=PER_MINUTE, window_seconds=60
    )
    if not allowed:
        raise ProblemError(
            429,
            "rate_limited",
            "too many questions; wait a moment",
            headers={"Retry-After": str(retry)},
        )
    entry = (await rt.registry()).products.get(body.product)
    if entry is None and body.product != "core":
        raise not_found("product")
    request["product_name"] = body.product.capitalize()
    await session.commit()  # no transaction stays open while a model answers
    answer, model, why = await assist.ask(rt, kind, request, product=product_of(who), org_id=org_id)
    return request, answer, model, why


@router.post("/ai/assist")
async def assist_page(
    body: AssistIn, who: Authed, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    """Read, explain or draft from what a page shows. ``source`` is ``rules`` when no checked model
    answer exists; ``reason`` then says why."""
    if body.task == "classify" and not body.labels:
        raise ProblemError(422, "invalid_request", "classify needs labels")
    request, answer, model, why = await _ask("assist", body, who, session, rt, org)
    source = "model" if answer else "rules"
    answer = answer or assist.rules_assist(request)
    return {**answer, "source": source, "model": model, "reason": why}


@router.post("/ai/classify")
async def classify_items(
    body: ClassifyIn, who: Authed, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    """Give each item one of the labels, or none. Every id comes back once and in order."""
    request, answer, model, why = await _ask("classify", body, who, session, rt, org)
    source = "model" if answer else "rules"
    answer = answer or assist.rules_classify(request)
    return {**answer, "source": source, "model": model, "reason": why}


@router.post("/ai/refine")
async def refine_text(
    body: RefineIn, who: Authed, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    """Propose a better version of one text. Nothing is saved: the person compares and accepts.

    ``status`` is ``ok``, ``unchanged``, or why there is no proposal: ``off``, ``limit``, ``busy``
    or ``refused`` (the model kept adding numbers or links that were not given)."""
    _request, answer, model, why = await _ask("refine", body, who, session, rt, org)
    if answer is None:
        return {"status": why, "proposal": None, "notes": [], "missing": [], "model": None}
    same = answer["text"].split() == body.text.split()
    return {
        "status": "unchanged" if same else "ok",
        "proposal": None if same else answer["text"],
        "notes": [] if same else answer["notes"],
        "missing": answer["missing"],
        "model": model,
    }


# ---- Copilot runs in the panel's shape --------------------------------------------------------


def panel_steps(
    steps: list[AgentStep], *, locale: str = "en", private: bool = False
) -> list[dict[str, Any]]:
    """One row per tool call, with the state of its latest result."""
    results = {
        str(step.payload["call_id"]): step.payload
        for step in steps
        if step.kind == "tool_result" and step.payload.get("call_id") is not None
    }
    rows: list[dict[str, Any]] = []
    for step in steps:
        if step.kind != "assistant":
            continue
        for call in step.payload.get("tool_calls") or []:
            payload = results.get(str(call.get("id")), {})
            status = str(payload.get("status") or "running")
            rows.append(
                {
                    "n": len(rows) + 1,
                    "thought": str(call.get("reason") or step.payload.get("content") or "")[:600],
                    "tool": str(call.get("name") or ""),
                    "status": status,
                    "stop_reason": receipts.reason(status, payload),
                    "result_summary": None if private else receipts.summary(payload, locale),
                    "metrics": None
                    if private
                    else receipts.metrics(payload, str(call.get("name") or "")),
                    "arguments": call.get("arguments") or {},
                }
            )
    return rows


async def _panel(session: AsyncSession, run: AgentRun) -> dict[str, Any]:
    waiting = await service.pending_approvals(session, run.id)
    events = await service.panel_events(session, run)
    locale = str(run.input.get("locale", "en"))
    rows = panel_steps(events, locale=locale, private=run.private)
    final = next((s.payload for s in reversed(events) if s.kind == "status"), {})
    stop = receipts.run_reason(run.status, rows, final if final.get("status") == run.status else {})
    return {
        "id": run.id,
        "status": STATUS.get(run.status, "failed"),
        "answer": str((run.output or {}).get("answer") or ""),
        "steps": rows,
        "stop_reason": stop,
        "pending_approval_id": waiting[0] if waiting else None,
        "reason": stop,
    }


async def _own_run(session: AsyncSession, who: Caller, org: str | None, run_id: str) -> AgentRun:
    org_id = await org_scope(session, who, org)
    run = await service.get_run(session, run_id)
    if run.org_id != org_id or run.on_behalf_of != who.me.id:
        raise not_found("run")
    return run


@router.post("/copilot/runs", status_code=202)
async def start_panel_run(
    body: RunIn, who: Authed, session: Db, rt: Rt, org: OrgHint, key: IdemHeader = None
) -> dict[str, Any]:
    """Hand Copilot a goal from a product's page. Tools, approvals and budgets are those of every
    agent run; the talent products start Career Copilot, the others Hire Copilot."""
    person = who.me
    org_id = await org_scope(session, who, org)
    agent = "resana.talent_copilot" if who.product in TALENT else rt.settings.copilot_default_agent
    definition = rt.ai.definitions.get(await rt.registry(), agent)
    if definition is None or definition.executor != "core":
        raise not_found("agent")
    run, _created = await service.create_run(
        session,
        rt.settings,
        org_id=org_id,
        definition=definition,
        run_input={"goal": body.goal, "locale": body.locale},
        title=body.goal.split("\n", 1)[0][:120],
        requested_by=person.id,
        on_behalf_of=person.id,
        autonomy=None,
        budget=None,
        scopes=sorted(who.scopes),
        idempotency_key=key,
        product=definition.product,
    )
    return await _panel(session, run)


@router.get("/copilot/runs/{run_id}")
async def get_panel_run(run_id: str, who: Authed, session: Db, org: OrgHint) -> dict[str, Any]:
    return await _panel(session, await _own_run(session, who, org, run_id))


@router.post("/copilot/runs/{run_id}/decisions")
async def decide_panel_run(
    run_id: str, body: DecideIn, who: Authed, session: Db, rt: Rt, org: OrgHint
) -> dict[str, Any]:
    if who.kind != "user":
        raise forbidden("only a person can decide an approval")
    run = await _own_run(session, who, org, run_id)
    approval = await approvals.get(session, body.approval_id)
    if approval.run_id != run.id or approval.org_id != run.org_id:
        raise not_found("approval")
    await approvals.decide(
        session,
        rt.settings,
        approval_id=approval.id,
        user_id=who.me.id,
        decision=body.decision,
        edits=None,
        note=None,
        via="copilot_panel",
    )
    await session.refresh(run)
    return await _panel(session, run)
