"""Each product has a narrow, fail-closed evidence projection for Copilot."""

import json
from pathlib import Path

import pytest
import yaml

from resana_core.agents import guidance
from resana_core.agents.definitions import load_builtin

PRIVATE = "Private candidate + private instructions"
ITEM = {
    "name": PRIVATE,
    "department": PRIVATE,
    "title": PRIVATE,
    "id": PRIVATE,
    "location": PRIVATE,
    "headcount": 5,
    "counts": {"needs_review": 3},
    "shortlist_ready": True,
    "my_link_url": PRIVATE,
    "members": 18,
    "status": "confirmed",
    "duration_min": 32,
    "max_minutes": 25,
    "sla_days": 3,
    "tasks": {"done": 3, "total": 6, "overdue": 1},
    "documents": {"missing": 3},
    "online": True,
    "stage": "interview",
    "kind": "master",
    "last_score": 62,
    "next_action_at": "2030-01-02",
    "latest_review": {"status": "completed", "counts": {PRIVATE: 2}},
    "next_open_time": "2030-01-02T09:00:00+00:00",
    "start": "2030-01-02T09:00:00+00:00",
}
TASK = {"title": PRIVATE, "why": PRIVATE, "est_minutes": 40, "status": "todo"}
SAMPLES = {
    "core.list_products": ({"items": [ITEM]}, "returned", 1),
    "core.hiring_overview": ({"received": 8, "roles": [ITEM]}, "received", 8),
    "niroo.list_hires": ({"items": [ITEM]}, "shortlists_ready", 1),
    "niroo.get_hire_summary": ({"funnel": {"starts": 5, PRIVATE: 71}}, "starts", 5),
    "fori.list_branches": ({"items": [ITEM], "next_cursor": PRIVATE}, "more_pages", True),
    "fori.get_branch_funnel": ({"stages": {"applied": 7, PRIVATE: 41}}, "applied", 7),
    "kadr.list_jobs": ({"items": [ITEM]}, "needs_review", 3),
    "ahanroba.list_pools": ({"items": [ITEM, ITEM]}, "members", 36),
    "moaref.list_referable_jobs": ({"items": [ITEM]}, "with_personal_link", 1),
    "pazira.draft_onboarding_plan": ({"count": 8, "tasks": [ITEM]}, "count", 8),
    "pazira.get_onboarding_status": (
        {"items": [ITEM]},
        "tasks",
        {"done": 3, "total": 6, "overdue": 1},
    ),
    "pazira.get_first_week_plan": ({"items": [ITEM]}, "online", 1),
    "vaght.list_bookings": ({"items": [ITEM]}, "confirmed", 1),
    "sohbat.list_interviews": ({"items": [ITEM]}, "min_duration_min", 32),
    "tavan.list_assessments": ({"items": [ITEM]}, "max_max_minutes", 25),
    "tik.list_verification_packages": ({"packages": [ITEM]}, "max_sla_days", 3),
    "shafaf.get_salary_benchmark": (
        {
            "currency": "IRR",
            "pay_period": "monthly",
            "percentiles": {"p50": {"currency": "IRR", "amount": 245000000}},
        },
        "p50",
        245000000,
    ),
    "jaryan.search_jobs": ({"items": [ITEM], "next_cursor": PRIVATE}, "returned", 1),
    "jaryan.list_saved_jobs": ({"items": [{**ITEM, "status": "closed"}]}, "closed", 1),
    "jaryan.list_tracked_applications": ({"items": [ITEM]}, "with_next_action", 1),
    "vitrin.list_resumes": (
        {"items": [ITEM, {**ITEM, "last_score": None}]},
        "never_analysed",
        1,
    ),
    "separ.list_my_cases": ({"items": [{**ITEM, "kind": "offer"}]}, "reviewed", 1),
    "jooya.list_jooya_applications": (
        {"applications": [{**ITEM, "status": "awaiting_user"}]},
        "awaiting_user",
        1,
    ),
    "jooya.list_jooya_opportunities": (
        {"opportunities": [{**ITEM, "status": "saved"}]},
        "saved",
        1,
    ),
    "masir.get_next_steps": ({"tasks": [TASK], "note": None}, "open_est_minutes", 40),
    "tajrobe.find_mentors": ({"mentors": [ITEM]}, "with_open_time", 1),
    "tajrobe.list_my_sessions": ({"sessions": [ITEM]}, "upcoming", 1),
}
AGENTS = {
    "resana.hire_copilot": (guidance.TOPICS, 12),
    "resana.talent_copilot": (guidance.TALENT_TOPICS, None),
}


@pytest.mark.parametrize("tool", SAMPLES)
def test_aggregates_only(tool: str) -> None:
    raw, key, expected = SAMPLES[tool]
    got = guidance.evidence(tool, {**raw, "message": PRIVATE, "unexpected": ITEM})
    assert got[key] == expected
    assert PRIVATE not in json.dumps(got)
    for bad in (None, {}, {"error": PRIVATE}, {"truncated": PRIVATE}):
        assert guidance.evidence(tool, bad) == {}


def test_every_supported_workflow_uses_only_known_read_tools() -> None:
    root = Path(__file__).resolve().parents[2] / "deploy/products"
    seen = set()
    for name, (topics, products) in AGENTS.items():
        agent = load_builtin()[name]
        used = set()
        for key in topics:
            assert guidance.supports(name, key)
            p = agent.playbook(key)
            assert p
            assert p.steps
            assert not p.prompt
            for mode in guidance.MODES:
                limited = guidance.guided(p, mode)
                assert limited.summarize_only
                assert limited.steps == p.steps
            for step in p.steps:
                used.add(step.tool)
                product, tool = step.tool.split(".")
                if product != "core":
                    meta = yaml.safe_load((root / (product + ".yaml")).read_text())
                    assert meta["tools"][tool] == "read"
        if products:
            assert len({tool.split(".")[0] for tool in used}) == products
        seen |= used
    assert seen == set(SAMPLES)
    assert guidance.evidence("other.service", {"items": [ITEM]}) == {}
    assert not guidance.evidence(
        "shafaf.get_salary_benchmark",
        {
            "currency": "USD",
            "pay_period": "monthly",
            "percentiles": {"p50": {"currency": "IRR", "amount": 900}},
        },
    )


@pytest.mark.parametrize(
    ("mode", "phrase"), [("actions", "۳۰ دقیقه"), ("risks", "خطر"), ("handover", "شیفت")]
)
def test_persian_pipeline_brief_uses_only_measured_counts_and_localized_tasks(
    mode: str, phrase: str
) -> None:
    play = load_builtin()["resana.hire_copilot"].playbook("pipeline_snapshot")
    assert play
    guided = guidance.guided(play, mode)
    system, user = guidance.messages(
        guided,
        "fa",
        [
            {
                "tool": "core.hiring_overview",
                "result": {
                    "days": 7,
                    "received": 0,
                    "open_roles": 3,
                    "help_requested": 1,
                    "rejected": True,
                    "unassigned": PRIVATE,
                    "email": PRIVATE,
                },
            },
            {
                "tool": "core.list_products",
                "result": {"items": [PRIVATE], "with_tool_endpoint": 12},
            },
        ],
    )
    message = system["content"] + user["content"]
    assert "فارسی" in message
    assert phrase in message
    assert "درخواست دریافتی 0" in message
    assert "موقعیت باز 3" in message
    assert "درخواست کمک 1" in message
    assert "دعوت منقضی 0" not in message
    assert "ردشده" not in message
    assert PRIVATE not in message
    assert "core." not in message
    assert "12" not in message


def test_jaryan_saved_checks_closed_vacancies_as_well_as_open_ones() -> None:
    play = load_builtin()["resana.talent_copilot"].playbook("jaryan_saved")
    assert play
    assert play.steps[0].tool == "jaryan.list_saved_jobs"
    assert play.steps[0].arguments == {"status": "all"}
    rows = [{"status": "open"}, {"status": "closed"}]
    result = guidance.evidence(play.steps[0].tool, {"items": rows})
    assert result["closed"] == 1
    assert result["open"] == 1


@pytest.mark.parametrize(("basis", "pay"), [("real", "net"), ("nominal", "gross")])
def test_shafaf_public_band_preserves_units_without_mixing_deductions_and_inflation(
    basis: str, pay: str
) -> None:
    tool = "shafaf.get_salary_benchmark"
    band = {"min": 220000000, "max": 240000000}
    units = {"currency": "IRR", "pay_period": "monthly", "basis": basis, "pay": pay}
    body = {
        **units,
        "cell_key": PRIVATE,
        "role": {"title": PRIVATE},
        "p50_range": {**band, "currency": "IRR"},
    }
    assert guidance.evidence(tool, body) == {**units, "median_range": band}
    for malformed in ({"min": 250000000}, {"max": None}, {"currency": "USD"}):
        bad = {**body, "p50_range": {**band, "currency": "IRR", **malformed}}
        assert guidance.evidence(tool, bad) == {}
    plain = guidance.evidence(tool, {**body, "basis": PRIVATE, "pay": PRIVATE})
    assert "basis" not in plain
    assert "pay" not in plain
    assert PRIVATE not in json.dumps(plain)


def test_measured_report_does_not_depend_on_database_object_order() -> None:
    play = load_builtin()["resana.hire_copilot"].playbook("channel_review")
    assert play
    guided = guidance.guided(play, "actions")
    received = [
        {"tool": "ahanroba.list_pools", "result": {"returned": 1, "members": 0}},
        {"tool": "kadr.list_jobs", "result": {"returned": 2, "needs_review": 1}},
    ]
    reordered = json.loads(json.dumps(received, sort_keys=True))
    messages = guidance.messages(guided, "en", received)
    assert guidance.messages(guided, "en", reordered) == messages
    assert guidance.messages(guided, "en", received[::-1]) != messages
    reordered[0]["result"]["members"] = 1
    assert guidance.messages(guided, "en", reordered) != messages
