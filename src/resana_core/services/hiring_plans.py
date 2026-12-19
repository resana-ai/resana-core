"""Employer-defined checks on the Core application lifecycle, with human confirmation."""

from typing import Any
from urllib.parse import urlencode

from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import invalid
from resana_core.kit.csp import form_source
from resana_core.models import MarketApplication, MarketJob, Product
from resana_core.services import installs

PHASES = ("in_review", "interview", "offer", "hired")
ROUTES = {
    "core": ("in_review", "", "pipeline_snapshot"),
    "kadr": ("offer", "offers", "kadr_roles"),
    "niroo": ("in_review", "hires", "niroo_hires"),
    "fori": ("in_review", "applications", "fori_branches"),
    "ahanroba": ("in_review", "pools", "ahanroba_pools"),
    "moaref": ("in_review", "campaigns", "moaref_roles"),
    "vaght": ("interview", "app/links", "vaght_calendar"),
    "tavan": ("interview", "org/assessments", "tavan_library"),
    "sohbat": ("interview", "org/interviews", "sohbat_interviews"),
    "tik": ("offer", "requests", "tik_packages"),
    "shafaf": ("offer", "me", "shafaf_salary"),
    "pazira": ("hired", "dashboard", "first_week"),
}


def normalize(items: list[dict[str, Any]], installed: set[str]) -> list[dict[str, Any]]:
    if len(items) > 24:
        raise invalid("Use at most 24 steps")
    result = []
    for item in items:
        product = item["product"]
        phase = item["phase"]
        title = str(item["title"]).strip()
        if (
            product not in ROUTES
            or phase not in PHASES
            or (product != "core" and product not in installed)
            or (product == "pazira" and phase != "hired")
            or not 1 <= len(title) <= 100
            or item["rule"] not in ("required", "optional")
        ):
            raise invalid("Invalid pipeline step or missing product")
        result.append({"product": product, "phase": phase, "title": title, "rule": item["rule"]})
    return sorted(result, key=lambda item: PHASES.index(item["phase"]))


def placements(installed: set[str]) -> list[str]:
    return [f"core.{phase}" for phase in PHASES] + [
        f"{product}.{route[0]}"
        for product, route in ROUTES.items()
        if product != "core" and product in installed
    ]


def proposed_steps(proposal: dict[str, Any], installed: set[str]) -> list[dict[str, Any]]:
    """The server binds each model choice to a supported product and stage."""
    allowed = placements(installed)
    steps = [
        {
            "product": "core",
            "phase": "in_review",
            "title": proposal["review_title"],
            "rule": "required",
        }
    ]
    for choice in proposal["steps"]:
        if choice["placement"] not in allowed:
            raise invalid("Unsupported pipeline tool")
        product, phase = choice["placement"].split(".")
        steps.append(
            {"product": product, "phase": phase, "title": choice["title"], "rule": choice["rule"]}
        )
    if any(any(c in row["title"] for c in ("\n", "\r", "\0")) for row in steps):
        raise invalid("Each check requires a single line")
    return normalize(steps, installed)


def targets(products: list[Product], org_id: str, lang: str) -> dict[str, dict[str, str]]:
    origins = {p.id: p.app_url for p in products}
    out = {}
    for product, (phase, path, play) in ROUTES.items():
        base = (origins.get(product) or "").rstrip("/")
        valid = bool(path and base.startswith("https://") and form_source(base) == base)
        url = f"{base}/{lang}/{path}" if valid else ""
        out[product] = {
            "phase": phase,
            "url": url,
            "copilot": "/copilot?" + urlencode({"lang": lang, "org": org_id, "playbook": play}),
        }
    return out


def done(job: MarketJob, app: MarketApplication) -> set[int]:
    return (
        set(app.review_plan.get("done", []))
        if app.review_plan.get("version") == job.review_plan.get("version")
        else set()
    )


def missing(job: MarketJob, app: MarketApplication, stage: str, installed: set[str]) -> list[int]:
    if stage not in PHASES:
        return []
    checked = done(job, app)
    return [
        i
        for i, s in enumerate(job.review_plan.get("steps", []))
        if s["rule"] == "required"
        and PHASES.index(s["phase"]) < PHASES.index(stage)
        and (i not in checked or s["product"] not in installed | {"core"})
    ]


async def blocked(
    session: AsyncSession, job: MarketJob, app: MarketApplication, stage: str
) -> bool:
    if not job.review_plan.get("steps") or stage not in PHASES:
        return False
    # Moving back to collect missing evidence and declining the application remain available.
    if app.status in PHASES and PHASES.index(stage) <= PHASES.index(app.status):
        return False
    return bool(missing(job, app, stage, await installs.products_of(session, job.org_id)))


def actionable(phase: str, status: str) -> bool:
    if status == "hired":
        return phase == "hired"
    return status in PHASES and PHASES.index(phase) <= PHASES.index(status)
