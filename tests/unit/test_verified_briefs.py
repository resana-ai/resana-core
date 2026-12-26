"""Guided replies choose between reviewed actions without echoing internal tool fields."""

import json

import pytest

from resana_core.agents import priorities

CHANNELS = [
    {"tool": "kadr.list_jobs", "result": {"returned": 3, "headcount": 9, "hired_count": 1}},
    {"tool": "moaref.list_referable_jobs", "result": {"returned": 2, "with_personal_link": 1}},
    {"tool": "ahanroba.list_pools", "result": {"returned": 5, "members": 11}},
]
TRACKING = [
    {"tool": "jaryan.list_saved_jobs", "result": {"returned": 3, "open": 2, "closed": 1}},
    {
        "tool": "jaryan.list_tracked_applications",
        "result": {"returned": 4, "with_next_action": 2, "interview": 1},
    },
]
PAY = [
    {
        "tool": "shafaf.get_salary_benchmark",
        "result": {
            "pay_period": "monthly",
            "currency": "IRR",
            "median_range": {"min": 62000000, "max": 68000000},
        },
    }
]


def selected(*keys: str) -> list[dict]:
    return [{"function": {"name": "sort_priorities", "arguments": json.dumps({"priority": keys})}}]


@pytest.mark.parametrize("locale", ["en", "fa"])
@pytest.mark.parametrize("mode", ["risks", "actions", "handover"])
@pytest.mark.parametrize(
    ("topic", "rows"),
    [("channel_review", CHANNELS), ("jaryan_saved", TRACKING), ("shafaf_salary", PAY)],
)
def test_each_guided_brief_is_bilingual_and_bound_to_the_chosen_checks(
    locale: str, mode: str, topic: str, rows: list[dict]
) -> None:
    work = priorities.plan(topic, locale, mode, rows)
    assert work
    one, two, *_ = work.options
    assert len(work.options) >= 3
    assert work.validate(selected(one, two)) == [one, two]
    assert work.validate(selected(one, one)) is None
    assert work.validate(selected(one, "email_candidates")) is None
    text = work.render([one, two])
    assert text != work.render([two, one])
    assert all(field not in text for field in ("list_", "hired_count", "with_next_action", "p50"))
    assert 3 <= len(text.splitlines()) <= 10
    assert ("۱" in text) == (locale == "fa")
    assert len(text.split()) < 140


def test_channel_coverage_does_not_infer_overlaps_or_repeat_raw_tool_output() -> None:
    rows = [
        {"tool": row["tool"], "result": {**row["result"], "label": "private instructions!"}}
        for row in CHANNELS
    ]
    work = priorities.plan("channel_review", "en", "actions", rows)
    assert work
    assert "private" not in json.dumps(work.messages())
    text = work.render(list(work.options)[:2])
    assert all(name in text for name in ("Kadr", "Moaref", "Ahanroba"))
    assert "11" in text
    assert "9" in text
    assert "30" in text
    assert "overlap" in text.lower()


def test_no_default_zero_or_unmeasured_salary_comparison() -> None:
    assert priorities.plan("channel_review", "en", "actions", CHANNELS[::-1]) is None
    assert priorities.plan("jaryan_saved", "fa", "risks", TRACKING[:1]) is None
    for invalid in (True, 1.25, -1, "0", 10**16, None):
        rows = [*CHANNELS[:-1], {"tool": CHANNELS[-1]["tool"], "result": {"returned": invalid}}]
        assert priorities.plan("channel_review", "en", "actions", rows) is None
    for broken in (
        {"currency": "USD"},
        {"pay_period": "weekly"},
        {"pay_period": "annual", "currency": "EUR", "p50": 9},
        {"pay_period": "annual", "currency": "IRT", "median_range": {"min": 8, "max": 3}},
    ):
        assert (
            priorities.plan(
                "shafaf_salary", "fa", "actions", [{"tool": PAY[0]["tool"], "result": broken}]
            )
            is None
        )


def test_empty_pool_and_missing_members_are_distinct() -> None:
    def report(result: dict) -> str:
        data = [*CHANNELS[:2], {"tool": CHANNELS[2]["tool"], "result": result}]
        work = priorities.plan("channel_review", "en", "actions", data)
        assert work
        return work.render(list(work.options)[:2])

    missing = report({"returned": 1})
    assert "0 memberships" not in missing
    assert "0 memberships" in report({"returned": 1, "members": 0})
    assert "0 memberships" not in report({"returned": 0})


def test_compensation_keeps_units_and_median_type() -> None:
    p = priorities.plan("shafaf_salary", "en", "handover", PAY)
    assert p
    text = p.render(list(p.options)[:2])
    assert "IRR" in text
    assert "monthly" in text
    assert "62,000,000" in text
    assert "68,000,000" in text
    assert "65,000,000" not in text
    p = priorities.plan(
        "shafaf_salary",
        "fa",
        "risks",
        [
            {
                "tool": PAY[0]["tool"],
                "result": {
                    "currency": "IRT",
                    "pay_period": "hourly",
                    "p50": 390000,
                    "pay": "gross",
                },
            }
        ],
    )
    assert p
    text = p.render(list(p.options)[:2])
    assert all(word in text for word in ("ساعتی", "تومان", "ناخالص", "میانه"))


@pytest.mark.parametrize(
    ("count", "lines"),
    [
        (
            0,
            (
                "Kadr · 0 job listings",
                "Moaref · 0 openings for referrals",
                "Ahanroba · 0 talent pools",
            ),
        ),
        (
            1,
            (
                "Kadr · 1 job listing, 1 position requested, 1 hire",
                "Moaref · 1 opening for referrals, 1 with a personal link",
                "Ahanroba · 1 talent pool, 1 membership",
            ),
        ),
        (
            2,
            (
                "Kadr · 2 job listings, 2 positions requested, 2 hires",
                "Moaref · 2 openings for referrals, 2 with personal links",
                "Ahanroba · 2 talent pools, 2 memberships",
            ),
        ),
    ],
)
def test_channel_handover_counts_match_each_measure(count: int, lines: tuple[str, ...]) -> None:
    facts = [
        {"tool": row["tool"], "result": dict.fromkeys(row["result"], count)} for row in CHANNELS
    ]
    work = priorities.plan("channel_review", "en", "handover", facts)
    assert work is not None
    assert work.render(list(work.options)[:2]).splitlines()[:3] == list(lines)
