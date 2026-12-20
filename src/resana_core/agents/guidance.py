"""Opt-in analysis of fixed read workflows. No free text or tool arguments reach the model."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from resana_core.agents.definitions import Playbook

MODES = {
    "actions": "Propose a 30-minute agenda with up to three concrete actions in priority order.",
    "risks": "Identify the most relevant operational risk. Give a check and a mitigation.",
    "handover": "Draft a brief internal shift handover. Separate observations from next steps.",
}

TOPICS = {
    "pipeline_snapshot": "Help a recruiter plan their work around current application stages. Address unresolved requests for help and expiring invitations first. Follow-up counts cover current Core invitations across all periods and can overlap. Mention installed products only when relevant. A configured address does not establish service health.",
    "kadr_roles": "Prioritise roles awaiting review. Count vacancies and outstanding reviews separately.",
    "niroo_hires": "Check staffing gaps, shortlist readiness and pending approvals.",
    "niroo_hire": "Review the progression from job views to hires and suggest one funnel check.",
    "fori_branches": "Plan branch coverage checks. The directory alone does not establish headcount.",
    "fori_branch": "Look for follow-up needs around interviews, attendance and offers at this branch.",
    "ahanroba_pools": "Plan outreach preparation and consent checks. Memberships can overlap.",
    "moaref_roles": "Prepare a referral campaign checklist, including eligibility and link coverage.",
    "onboarding_preview": "Plan how HR can validate this template and its required tasks before use.",
    "first_week": "Check documentation, overdue tasks and whether the first-week agenda is published.",
    "vaght_calendar": "Prepare a host checklist for the returned bookings. Do not assume free slots.",
    "sohbat_interviews": "Prepare interview kits and time budgets. Templates are not bookings.",
    "tavan_library": "Plan assessment timing and review the library. Do not recommend individual tests.",
    "tik_packages": "Check verification turnaround and consent before ordering. Do not order checks.",
    "shafaf_salary": "Explain the benchmark's limits, pay period and what to verify before using it.",
    "interview_kit": "Coordinate interview logistics, available kits and assessment workload.",
    "channel_review": "Compare coverage across jobs, referral openings and pools without assuming overlap.",
    "staffing": "Coordinate branch planning with open hiring projects. Do not assume linked records.",
    "offer_checks": "Plan pre-offer checks on market evidence and verification options.",
}

TALENT_TOPICS = {
    "job_search": "Plan which openings to look at first and which applications wait for the person. A search page is not the whole market.",
    "offer_review": "Prepare questions to ask before answering an offer. Explain the benchmark's pay period and limits. Do not advise accepting or declining.",
    "career_plan": "Fit the open learning tasks into this week and say when a mentor session would help.",
    "jaryan_saved": "Check saved jobs that closed and tracked applications that have a next action or an interview.",
    "vitrin_resumes": "Check which résumés were never analysed or have a low score. A score describes the document, not the person.",
    "separ_cases": "Check cases without a finished review before any deadline. This is not legal advice.",
    "jooya_applications": "Handle applications that wait for the person first, then those that failed.",
    "masir_next": "Fit the open tasks into the week by their estimated minutes.",
    "tajrobe_sessions": "Prepare for the confirmed sessions with questions and material.",
}
BY_AGENT = {"resana.hire_copilot": TOPICS, "resana.talent_copilot": TALENT_TOPICS}
AGENTS = frozenset(BY_AGENT)


def supports(agent: str, playbook: str | None) -> bool:
    return playbook in BY_AGENT.get(agent, {})


def guided(play: Playbook, mode: str) -> Playbook:
    topics = TOPICS | TALENT_TOPICS
    if play.id not in topics or mode not in MODES or play.prompt or not play.steps:
        raise ValueError("unsupported guidance")
    return replace(play, summarize_only=True, prompt=MODES[mode] + " " + topics[play.id])


def _numbers(row: Any, fields: str) -> dict[str, int]:
    if not isinstance(row, dict):
        return {}
    return {
        key: row[key]
        for key in fields.split()
        if type(row.get(key)) is int and 0 <= row[key] <= 10**15
    }


def _totals(items: list[dict[str, Any]], fields: str) -> dict[str, int]:
    return {
        key: sum(r[key] for r in items)
        for key in fields.split()
        if items and all(key in _numbers(r, key) for r in items)
    }


def _limits(items: list[dict[str, Any]], field: str) -> dict[str, int]:
    values = [r[field] for r in items if _numbers(r, field)]
    return {"min_" + field: min(values), "max_" + field: max(values)} if values else {}


LISTS = {
    "tik.list_verification_packages": "packages",
    "jooya.list_jooya_applications": "applications",
    "jooya.list_jooya_opportunities": "opportunities",
    "tajrobe.find_mentors": "mentors",
    "tajrobe.list_my_sessions": "sessions",
}
# a list whose rows are counted by the values of one field
STATES = {
    "jaryan.list_saved_jobs": ("status", ("open", "closed")),
    "jaryan.list_tracked_applications": (
        "stage",
        ("saved", "applied", "interview", "offer", "rejected", "withdrawn"),
    ),
    "vitrin.list_resumes": ("kind", ("master", "variant")),
    "jooya.list_jooya_applications": (
        "status",
        ("draft", "queued", "veto_window", "awaiting_user", "submitted", "cancelled", "failed"),
    ),
    "jooya.list_jooya_opportunities": (
        "status",
        ("discovered", "saved", "preparing", "submitted", "interview", "rejected"),
    ),
    "separ.list_my_cases": ("kind", ("offer", "contract", "issue", "settlement")),
}
KNOWN = {
    *STATES,
    "core.list_products",
    "kadr.list_jobs",
    "niroo.list_hires",
    "ahanroba.list_pools",
    "moaref.list_referable_jobs",
    "pazira.get_onboarding_status",
    "pazira.get_first_week_plan",
    "vaght.list_bookings",
    "sohbat.list_interviews",
    "tavan.list_assessments",
    "tik.list_verification_packages",
    "fori.list_branches",
    "jaryan.search_jobs",
    "tajrobe.find_mentors",
    "tajrobe.list_my_sessions",
}


def evidence(tool: str, raw: Any) -> dict[str, Any]:
    """Allowlist each field. Even keys on a product-supplied dictionary can be private."""
    if not isinstance(raw, dict) or "truncated" in raw or "cut" in raw or raw.get("error"):
        return {}
    if tool == "core.hiring_overview":
        return {
            **_numbers(raw, "days received open_roles"),
            **_numbers(
                raw.get("follow_up"),
                "followups help_requested expired_links due_reviews unassigned",
            ),
            **_numbers(
                raw.get("totals"), "submitted viewed in_review interview offer hired rejected"
            ),
        }
    if tool == "fori.get_branch_funnel":
        return _numbers(
            raw.get("stages"),
            "views apply_started applied eligible booked attended offered accepted started",
        )
    if tool == "niroo.get_hire_summary":
        return _numbers(raw.get("funnel"), "views starts completions shortlisted interviews hired")
    if tool == "pazira.draft_onboarding_plan":
        return _numbers(raw, "count required_count")
    if tool == "shafaf.get_salary_benchmark":
        result: dict[str, Any] = {}
        for key, allowed in (
            ("currency", ("IRR", "IRT", "USD")),
            ("pay_period", ("monthly", "annual", "hourly")),
            ("basis", ("real", "nominal")),
            ("pay", ("net", "gross")),
        ):
            if raw.get(key) in allowed:
                result[key] = raw[key]
        if "currency" not in result or "pay_period" not in result:
            return {}
        public = raw.get("p50_range")
        band = _numbers(public, "min max")
        if (
            isinstance(public, dict)
            and public.get("currency") == result["currency"]
            and len(band) == 2
            and band["min"] <= band["max"]
        ):
            result["median_range"] = band
        percentiles = raw.get("percentiles")
        if isinstance(percentiles, dict):
            for key in ("p25", "p50", "p75"):
                cell = percentiles.get(key)
                if (
                    isinstance(cell, dict)
                    and _numbers(cell, "amount")
                    and cell.get("currency") == result["currency"]
                ):
                    result[key] = cell["amount"]
        return result if "median_range" in result or "p50" in result else {}
    if tool == "masir.get_next_steps":
        tasks = raw.get("tasks")
        if not isinstance(tasks, list) or not all(isinstance(r, dict) for r in tasks):
            return {}
        todo = [r for r in tasks if r.get("status") not in ("done", "completed", "skipped")]
        return {
            "tasks_this_week": len(tasks),
            "open_tasks": len(todo),
            **{"open_" + k: v for k, v in _totals(todo, "est_minutes").items()},
            "has_active_roadmap": raw.get("note") is None,
        }
    rows = raw.get(LISTS.get(tool, "items"))
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return {}
    now = datetime.now(UTC).isoformat()
    out: dict[str, Any] = {"returned": len(rows)}
    if "next_cursor" in raw:
        out["more_pages"] = bool(raw["next_cursor"])
    if tool == "core.list_products":
        out["with_tool_endpoint"] = sum(r.get("tools") is True for r in rows)
    elif tool == "kadr.list_jobs":
        out.update(_totals(rows, "headcount hired_count"))
        out.update(_totals([r.get("counts") or {} for r in rows], "total new needs_review"))
    elif tool == "niroo.list_hires":
        out.update(
            _totals(
                rows, "headcount hired_count candidates_count completed_count pending_approvals"
            )
        )
        out["shortlists_ready"] = sum(r.get("shortlist_ready") is True for r in rows)
    elif tool == "ahanroba.list_pools":
        out.update(_totals(rows, "members"))
    elif tool == "moaref.list_referable_jobs":
        out["with_personal_link"] = sum(bool(r.get("my_link_url")) for r in rows)
    elif tool == "pazira.get_onboarding_status":
        out["tasks"] = _totals([r.get("tasks") or {} for r in rows], "total done overdue")
        out["documents"] = _totals(
            [r.get("documents") or {} for r in rows], "required accepted missing"
        )
    elif tool == "pazira.get_first_week_plan":
        out["published"] = raw.get("published") is True
        out["online"] = sum(r.get("online") is True for r in rows)
    elif tool == "vaght.list_bookings":
        for status in ("confirmed", "cancelled", "pending", "completed"):
            out[status] = sum(r.get("status") == status for r in rows)
    elif tool == "sohbat.list_interviews":
        out.update(_limits(rows, "duration_min"))
    elif tool == "tavan.list_assessments":
        out.update(_limits(rows, "max_minutes"))
    elif tool == "tik.list_verification_packages":
        out.update(_limits(rows, "sla_days"))
    elif tool in STATES:
        field, known = STATES[tool]
        for value in known:
            out[value] = sum(r.get(field) == value for r in rows)
    if tool == "vitrin.list_resumes":
        out["never_analysed"] = sum(r.get("last_score") is None for r in rows)
        out.update(_limits([r for r in rows if r.get("last_score") is not None], "last_score"))
    elif tool == "jaryan.list_tracked_applications":
        out["with_next_action"] = sum(bool(r.get("next_action_at")) for r in rows)
    elif tool == "separ.list_my_cases":
        reviews = [r.get("latest_review") for r in rows]
        out["reviewed"] = sum(
            isinstance(r, dict) and r.get("status") == "completed" for r in reviews
        )
    elif tool == "tajrobe.find_mentors":
        out["with_open_time"] = sum(bool(r.get("next_open_time")) for r in rows)
    elif tool == "tajrobe.list_my_sessions":
        out["upcoming"] = sum(
            r.get("status") == "confirmed" and str(r.get("start") or "") > now for r in rows
        )
    if tool not in KNOWN:
        return {}
    return out


_PIPELINE_FA = {
    "days": "بازه به روز",
    "received": "درخواست دریافتی",
    "open_roles": "موقعیت باز",
    "help_requested": "درخواست کمک",
    "expired_links": "دعوت منقضی",
    "due_reviews": "موعد بررسی",
    "unassigned": "بدون مسئول",
    "followups": "کل پیگیری‌ها",
    "submitted": "ارسال‌شده",
    "viewed": "دیده‌شده",
    "in_review": "در حال بررسی",
    "interview": "مصاحبه",
    "offer": "پیشنهاد",
    "hired": "استخدام",
    "rejected": "ردشده",
}
_PLAN_FA = {
    "actions": "یک کار مشخص برای ۳۰ دقیقهٔ بعد پیشنهاد بده.",
    "risks": "یک خطر احتمالی و روش بررسی آن را بگو.",
    "handover": "برای شیفت بعد، وضعیت و کار بعدی را جدا بنویس.",
}


def messages(play: Playbook, locale: str, facts: list[dict[str, Any]]) -> list[dict[str, str]]:
    if (
        locale == "fa"
        and play.id == "pipeline_snapshot"
        and [row.get("tool") for row in facts] == ["core.hiring_overview", "core.list_products"]
    ):
        mode = next((key for key in _PLAN_FA if play.prompt.startswith(MODES[key] + " ")), None)
        metrics = _numbers(facts[0].get("result"), " ".join(_PIPELINE_FA))
        if mode and metrics:
            # Localize measured fields only. Installed product counts do not indicate service health.
            measured = "، ".join(f"{_PIPELINE_FA[key]} {n}" for key, n in metrics.items())
            return [
                {
                    "role": "system",
                    "content": (
                        "به فارسی در دو جملهٔ کوتاه پاسخ بده. یک عدد دقیق از آمار استخدام رسانا بنویس. "
                        "پیگیری‌ها مربوط به همهٔ دوره‌ها هستند و ممکن است هم‌پوشانی داشته باشند. "
                        "فقط به اعداد موجود تکیه کن. دربارهٔ افراد تصمیم نگیر و ادعای انجام کار نکن."
                    ),
                },
                {"role": "user", "content": measured + ". " + _PLAN_FA[mode]},
            ]
    language = "Persian" if locale == "fa" else "English"
    return [
        {
            "role": "system",
            "content": f"Write in {language}. Use plain text, no markdown or API terms. Keep it under 110 words. Cite at least one exact number and the relevant product from the evidence. Counts describe only the returned page. Do not infer trends or conversion rates. Distinguish a missing metric from zero. Never invent facts, rank people, make hiring decisions or claim an action was performed. You have no tools.",
        },
        {
            "role": "user",
            "content": play.prompt + "\n" + json.dumps(facts, ensure_ascii=False, sort_keys=True),
        },
    ]
