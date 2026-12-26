"""The model orders reviewed next steps. Only known measurements can be shown."""

import json
import re

import pytest

from resana_core.agents import guidance, priorities

# Each fixture is a projected product response, never an applicant record.
SOURCE = {
    "jobs": ("kadr.list_jobs", {"returned": 13, "needs_review": 4, "headcount": 27}),
    "projects": (
        "niroo.list_hires",
        {"returned": 13, "pending_approvals": 2, "shortlists_ready": 11},
    ),
    "project": ("niroo.get_hire_summary", {"views": 13, "interviews": 1, "hired": 0}),
    "branch": ("fori.get_branch_funnel", {"views": 13, "booked": 4, "attended": 3}),
    "branches": ("fori.list_branches", {"returned": 13}),
    "pools": ("ahanroba.list_pools", {"returned": 13, "members": 140}),
    "referrals": ("moaref.list_referable_jobs", {"returned": 13, "with_personal_link": 0}),
    "template": ("pazira.draft_onboarding_plan", {"count": 13, "required_count": 4}),
    "starts": (
        "pazira.get_onboarding_status",
        {"returned": 13, "tasks": {"overdue": 3, "total": 41}, "documents": {"missing": 4}},
    ),
    "week": ("pazira.get_first_week_plan", {"returned": 7, "online": 2, "published": False}),
    "bookings": ("vaght.list_bookings", {"returned": 13, "confirmed": 5, "pending": 6}),
    "interviews": (
        "sohbat.list_interviews",
        {"returned": 13, "min_duration_min": 12, "max_duration_min": 35},
    ),
    "assessments": (
        "tavan.list_assessments",
        {"returned": 13, "min_max_minutes": 30, "max_max_minutes": 60},
    ),
    "packages": (
        "tik.list_verification_packages",
        {"returned": 13, "min_sla_days": 2, "max_sla_days": 21},
    ),
    "pay": (
        "shafaf.get_salary_benchmark",
        {"currency": "IRR", "pay_period": "monthly", "p50": 380000000},
    ),
    "jobs_found": ("jaryan.search_jobs", {"returned": 13}),
    "resumes": ("vitrin.list_resumes", {"returned": 13, "never_analysed": 2}),
    "applications": (
        "jooya.list_jooya_applications",
        {"returned": 13, "awaiting_user": 3, "failed": 2},
    ),
    "opportunities": ("jooya.list_jooya_opportunities", {"returned": 7, "interview": 1}),
    "cases": ("separ.list_my_cases", {"returned": 13, "reviewed": 11}),
    "plan": (
        "masir.get_next_steps",
        {"tasks_this_week": 16, "open_tasks": 13, "open_est_minutes": 240},
    ),
    "mentors": ("tajrobe.find_mentors", {"returned": 5, "with_open_time": 1}),
    "sessions": ("tajrobe.list_my_sessions", {"returned": 13, "upcoming": 3}),
}
EXAMPLES = {
    "kadr_roles": "jobs",
    "niroo_hires": "projects",
    "niroo_hire": "project",
    "fori_branch": "branch",
    "fori_branches": "branches",
    "ahanroba_pools": "pools",
    "moaref_roles": "referrals",
    "onboarding_preview": "template",
    "first_week": "starts week",
    "vaght_calendar": "bookings",
    "sohbat_interviews": "interviews",
    "tavan_library": "assessments",
    "tik_packages": "packages",
    "interview_kit": "bookings interviews assessments",
    "staffing": "branches projects",
    "offer_checks": "pay packages",
    "job_search": "jobs_found resumes applications",
    "offer_review": "cases pay",
    "career_plan": "plan mentors",
    "vitrin_resumes": "resumes",
    "jooya_applications": "applications opportunities",
    "separ_cases": "cases",
    "masir_next": "plan",
    "tajrobe_sessions": "sessions",
}


def sample(name: str) -> list[dict]:
    rows = []
    for source in EXAMPLES[name].split():
        tool, values = SOURCE[source]
        rows.append(
            {"tool": tool, "result": dict(values, private_label="test-marker", identity=987654)}
        )
    return rows


def test_all_registered_analyses_are_covered() -> None:
    assert (
        EXAMPLES.keys() | {"channel_review", "pipeline_snapshot", "shafaf_salary", "jaryan_saved"}
        == guidance.TOPICS.keys() | guidance.TALENT_TOPICS.keys()
    )


@pytest.mark.parametrize("name", EXAMPLES)
@pytest.mark.parametrize("locale", ["fa", "en"])
@pytest.mark.parametrize("mode", guidance.MODES)
def test_ranked_workflows(name: str, locale: str, mode: str) -> None:
    rows = sample(name)
    work = priorities.plan(name, locale, mode, rows)
    assert work
    assert work.brief
    assert len(work.options) >= 3
    assert all(type(v) is int and v >= 0 for v in work.metrics.values())
    keys = list(work.options)[:2]
    calls = [{"function": {"name": "sort_priorities", "arguments": json.dumps({"priority": keys})}}]
    assert work.validate(calls) == keys
    answer = work.render(keys)
    assert ("۱۳" if locale == "fa" else "13") in answer
    assert len(answer) < 1700
    all_data = answer + json.dumps([work.messages(), work.tool()], ensure_ascii=False)
    assert all(marker not in all_data for marker in ["test-marker", "private_label", "987654"])
    assert not any(row["tool"] in answer for row in rows)
    if locale == "fa":
        assert re.search("[آ-ی]", answer)
        assert not re.search("[a-zA-Z]", answer)
    for key in keys:
        assert work.brief.choices[key][int(locale == "fa")] in answer
    assert work.render(keys[::-1]) != answer


@pytest.mark.parametrize("name", EXAMPLES)
def test_missing_source_invalid_projection_and_cutoff_are_never_inferred(name: str) -> None:
    rows = sample(name)
    assert priorities.plan(name, "fa", "handover", rows[:-1]) is None
    for i in range(len(rows)):
        data = rows[i]["result"]
        for invalid in (
            {},
            {"returned": True},
            {"returned": -1},
            {"returned": 10**16},
            {**data, "cut": True},
        ):
            broken = rows.copy()
            broken[i] = {**rows[i], "result": invalid}
            assert priorities.plan(name, "en", "actions", broken) is None


def test_no_implicit_timing_or_missing_salary_period() -> None:
    data = sample("offer_checks")
    del data[0]["result"]["pay_period"]
    assert priorities.plan("offer_checks", "en", "handover", data) is None
    rows = sample("interview_kit")
    rows[1]["result"].update(more_pages=True, min_duration_min=30, max_duration_min=15)
    p = priorities.plan("interview_kit", "en", "handover", rows)
    assert p
    assert p.brief
    assert "current page" in " ".join(p.brief.notes)
    assert "duration" not in " ".join(p.brief.notes).lower()
    assert "minutes" in " ".join(p.brief.notes).lower()


def test_unavailable_and_zero_counts_and_unpublished_first_week() -> None:
    data = sample("first_week")
    data[0]["result"]["documents"] = {"accepted": 0, "missing": False}
    data[0]["result"]["tasks"] = {"done": 130, "total": 1}
    p = priorities.plan("first_week", "fa", "risks", data)
    assert p
    assert p.brief
    assert 0 in p.metrics.values()
    text = " ".join(p.brief.notes)
    assert "پذیرفته" in text
    assert "منتشر نشده" in text
    assert "۱۳۰" not in text
    assert "ناقص" not in text


def test_distinct_applicants_must_not_be_deduced_from_memberships() -> None:
    p = priorities.plan("ahanroba_pools", "en", "handover", sample("ahanroba_pools"))
    assert p
    assert p.brief
    assert "memberships" in " ".join(p.brief.notes).lower()
    assert "140 candidates" not in " ".join(p.brief.notes).lower()


@pytest.mark.parametrize("locale", ["en", "fa"])
@pytest.mark.parametrize("mode", guidance.MODES)
def test_pipeline_in_both_languages_uses_approved_counts_and_urgent_checks(
    locale: str, mode: str
) -> None:
    observations = [
        {
            "tool": "core.hiring_overview",
            "result": {"days": 30, "open_roles": 1, "received": 1, "help_requested": 4},
        },
        {
            "tool": "core.list_products",
            "result": {"returned": 17, "with_tool_endpoint": 17, "private": "invisible"},
        },
    ]
    work = priorities.plan("pipeline_snapshot", locale, mode, observations)
    assert work
    assert "invisible" not in json.dumps(work.messages())
    assert "support" in work.options
    reply = work.render(["support", "inbox"])
    if locale == "fa":
        assert "۴" in reply
        assert "کمک" in reply
        assert "همهٔ" in reply
    else:
        assert "4 requests for help" in reply
        assert "1 application" in reply
        assert "1 open role" in reply
        assert "1 applications" not in reply
        assert "1 open roles" not in reply
        assert "overlap" in reply
    assert "17" not in reply
    assert "health" not in reply.lower()
    assert "۳۰" in reply if locale == "fa" else "30" in reply
    if mode != "actions":
        assert "next 30 minutes" not in reply
        assert "۳۰ دقیقهٔ آینده" not in reply


def completed_reads(rows: list[dict]) -> list[dict]:
    return [
        {
            "kind": "tool_result",
            "payload": {
                "tool": row["tool"],
                "status": "ok",
                "tool_class": "read",
                "outcome": {"result": row["result"]},
            },
        }
        for row in rows
    ]


@pytest.mark.parametrize("name", [*EXAMPLES, "shafaf_salary", "jaryan_saved", "channel_review"])
def test_cards_are_bilingual_and_require_complete_reads(name: str) -> None:
    from resana_core.agents import source_cards

    if name == "shafaf_salary":
        rows = sample("offer_checks")[:1]
    elif name == "jaryan_saved":
        rows = [
            {"tool": "jaryan.list_saved_jobs", "result": {"returned": 13, "open": 8, "closed": 4}},
            {
                "tool": "jaryan.list_tracked_applications",
                "result": {"returned": 12, "with_next_action": 4},
            },
        ]
    elif name == "channel_review":
        rows = sample("kadr_roles") + sample("moaref_roles") + sample("ahanroba_pools")
    else:
        rows = sample(name)
    steps = completed_reads(rows)
    steps[0]["payload"]["outcome"]["result"]["more_pages"] = True
    cards = source_cards.build(name, steps)
    assert len(cards) == len(rows)
    assert cards[0]["more_pages"] is True
    for card, row in zip(cards, rows, strict=True):
        assert card["product"] == row["tool"].split(".")[0]
        assert len(card["caption"]) == 2
        assert card["fields"]
        for field in card["fields"]:
            assert field["label"][0]
            assert re.search("[آ-ی]", field["label"][1])
            assert type(field["value"]) is int
            assert 0 <= field["value"] <= 10**15
        if card["product"] == "shafaf":
            assert "IR" in card["note"][0] or "USD" in card["note"][0]
            assert re.search("[آ-ی]", card["note"][1])
    visible = json.dumps(cards, ensure_ascii=False)
    assert all(marker not in visible for marker in ("test-marker", "private_label", "987654"))
    assert not source_cards.build(name, steps[1:])
    assert not source_cards.build(name, steps + steps)
    if len(steps) > 1:
        assert not source_cards.build(name, steps[::-1])
    for changes in (
        {"status": "error"},
        {"tool_class": "write"},
        {"outcome": None},
        {"tool": "unknown"},
        {"outcome": dict(steps[0]["payload"]["outcome"], cut=True)},
    ):
        altered = {"kind": "tool_result", "payload": dict(steps[0]["payload"], **changes)}
        assert not source_cards.build(name, [altered, *steps[1:]])


def test_cards_omit_impossible_counts_and_partial_salary_bands() -> None:
    from resana_core.agents import source_cards

    rows = sample("moaref_roles")
    rows[0]["result"].update(with_personal_link=23, more_pages="yes")
    cards = source_cards.build("moaref_roles", completed_reads(rows))
    assert [f["value"] for f in cards[0]["fields"]] == [13]
    assert cards[0]["more_pages"] is False
    rows = sample("offer_checks")
    for invalid in (
        {"currency": "unknown"},
        {"median_range": {"min": 10}},
        {"pay_period": "unknown"},
    ):
        bad = {"tool": rows[0]["tool"], "result": dict(rows[0]["result"], **invalid)}
        assert not source_cards.build("offer_checks", completed_reads([bad, rows[1]]))
    assert not source_cards.build("unknown", [])
