"""The model selects supported operational checks. It cannot supply text, totals, or actions."""

import json
from typing import Any

import pytest

from resana_core.agents import priorities

EMPTY: dict[str, Any] = {
    "days": 7,
    "received": 0,
    "open_roles": 0,
    "unassigned": 0,
    "help_requested": 0,
    "due_reviews": 0,
    "expired_links": 0,
}


def make(metrics: dict[str, Any]) -> Any:
    return priorities.plan(
        "pipeline_snapshot",
        "fa",
        "actions",
        [
            {"tool": "core.hiring_overview", "result": metrics},
            {"tool": "core.list_products", "result": {"returned": 13, "items": ["not for models"]}},
        ],
    )


def test_two_real_counts_no_private_text_and_a_model_ordered_readable_summary() -> None:
    work = make(EMPTY | {"employer": "not for models", "viewed": True, "phone": 123})
    assert work
    assert set(work.options) == {"opening_brief", "verify_intake", "check_scope"}
    sent = json.dumps(work.messages())
    assert not any(x in sent for x in ["not for models", "phone", "viewed", "items"])
    assert set(
        work.tool()["function"]["parameters"]["properties"]["priority"]["items"]["enum"]
    ) == set(work.options)
    calls = [
        {
            "function": {
                "name": "sort_priorities",
                "arguments": '{"priority":["check_scope","opening_brief"]}',
            }
        }
    ]
    picked = work.validate(calls)
    assert picked == ["check_scope", "opening_brief"]
    text = work.render(picked)
    assert "۷" in text
    assert "۰" in text
    assert "۳۰" in text
    assert "check_scope" not in text
    assert text.index("بازه") < text.index("شرح")


def test_measured_demand_prioritises_support_and_expiry_but_never_infers_a_hire() -> None:
    work = make(
        EMPTY
        | {
            "open_roles": 4,
            "received": 13,
            "help_requested": 3,
            "unassigned": 7,
            "expired_links": 4,
            "due_reviews": 2,
        }
    )
    assert not {"opening_brief", "verify_intake"} & set(work.options)
    text = work.render(["links", "support"])
    assert "۱۳" in text
    assert "۳" in text
    assert "۴" in text
    assert "همهٔ" in text
    assert "ارسال شد" not in text
    assert "رد شد" not in text


@pytest.mark.parametrize(
    "value",
    [
        '{"priority":["check_scope"]}',
        '{"priority":["links","support"]}',
        '{"priority":["check_scope","check_scope"]}',
        '{"priority":["check_scope","verify_intake"],"send":true}',
        "broken",
        "[]",
        '{"priority":[{},2]}',
        '{"priority":["check_scope","verify_intake"],"priority":["verify_intake","opening_brief"]}',
    ],
)
def test_invalid_selections_never_make_a_report(value: str) -> None:
    work = make(EMPTY)
    assert work.validate([{"function": {"name": "sort_priorities", "arguments": value}}]) is None


def test_no_extra_calls_and_no_unsafe_target() -> None:
    work = make(EMPTY)
    args = '{"priority":["check_scope","verify_intake"]}'
    fn = {"function": {"name": "sort_priorities", "arguments": args}}
    assert work.validate([fn, fn]) is None
    assert work.validate([{"function": {"name": "kadr.publish_job", "arguments": args}}]) is None
    assert work.validate([]) is None


def test_no_other_playbooks_or_missing_measurements() -> None:
    assert make(EMPTY | {"received": True}) is None
    assert make(EMPTY | {"days": 1}) is None
    assert make(EMPTY | {"open_roles": -1}) is None
    assert make(EMPTY | {"truncated": True}) is None
    for play, lang, mode in [
        ("job_search", "fa", "actions"),
        ("pipeline_snapshot", "en", "actions"),
        ("pipeline_snapshot", "fa", "risks"),
    ]:
        assert (
            priorities.plan(
                play,
                lang,
                mode,
                [
                    {"tool": "core.hiring_overview", "result": EMPTY},
                    {"tool": "core.list_products", "result": {}},
                ],
            )
            is None
        )
