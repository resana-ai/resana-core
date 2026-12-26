"""Render only the exact personal read. Never invent a count from a partial search."""

from typing import Any

import pytest

from resana_core.agents.receipts import personal_read

SENT = "How many applications has Jooya sent for me so far?"
COUNT = "جویا تا حالا چند درخواست شغلی از طرف من فرستاده است؟"
MATCHES = "جویا چه فرصت‌های شغلی برای من پیدا کرده است؟ نام هر دو عنوان را عیناً بنویس."
OPEN = "Show my latest job matches in Jooya."
WHEN = "2026-12-22T04:55:27.878327+00:00"
SAMPLE = {"application_id": "app1", "status": "submitted", "submitted_at": WHEN}
DRAFT = {"application_id": "app2", "status": "draft", "submitted_at": None}
ROWS = [
    {"opportunity_id": "job1", "title": "مدیر محصول", "strengths": ["INTERNAL"]},
    {"opportunity_id": "job2", "title": "Service desk", "company_name": "PRIVATE"},
]


def answer(
    question: str,
    rows: list[dict[str, Any]],
    *,
    args: dict[str, Any] | None = None,
    openings: bool = False,
    updates: dict[str, Any] | None = None,
    **changes: Any,
) -> str | None:
    key = "opportunities" if openings else "applications"
    tool = f"jooya.list_jooya_{key}"
    result = {
        "total": len(rows),
        "shown": f"{len(rows)} of {len(rows)}",
        key: rows,
        "next_cursor": None,
        **({"found_after": WHEN} if openings else {}),
        **(updates or {}),
    }
    payload = {
        "tool": tool,
        "tool_class": "read",
        "status": "ok",
        "outcome": {"status": "ok", "tool": tool, "result": result},
        **changes,
    }
    return personal_read(question, args or {}, payload)


def test_count_excludes_drafts_and_never_changes_the_meaning_of_a_filter() -> None:
    assert answer(SENT, [DRAFT]) == "Jooya has sent 0 applications on your behalf."
    assert answer(SENT, [DRAFT, SAMPLE]) == "Jooya has sent 1 application on your behalf."
    assert answer(SENT, [], args={"limit": 1, "status": ["submitted"]}) == answer(SENT, [DRAFT])
    assert answer(COUNT, [SAMPLE]) == "جویا ۱ درخواست شغلی از طرف شما فرستاده است."
    assert answer(SENT, [DRAFT], args={"status": ["submitted"]}) is None
    assert answer(SENT, [{**SAMPLE, "submitted_at": None}]) is None
    assert answer(SENT, [{**DRAFT, "submitted_at": WHEN}]) is None
    assert answer(SENT, [SAMPLE, SAMPLE]) is None
    assert answer(SENT, [DRAFT], args={"status": ["draft"]}) is None


def test_title_summary_uses_the_registered_period_and_no_unrequested_metadata() -> None:
    assert answer(MATCHES, ROWS, openings=True) == (
        "فرصت‌هایی که جویا در هفت روز گذشته برایتان پیدا کرده است\n• مدیر محصول\n• Service desk"
    )
    assert (
        answer(OPEN, [], openings=True) == "Jooya found no matches for you in the past seven days."
    )
    assert answer(MATCHES, ROWS[:1], openings=True) is None
    assert answer(OPEN, ROWS, openings=True, updates={"found_after": "invalid"}) is None
    assert answer(OPEN, ROWS, openings=True, args={"status": ["saved"]}) is None
    assert answer(OPEN, [ROWS[0], ROWS[0]], openings=True) is None
    for title in ("", "Wrong\nTitle", "Title\u202e", "Title with <a>", "x" * 170):
        assert answer(OPEN, [{**ROWS[1], "title": title}], openings=True) is None


@pytest.mark.parametrize(
    "change",
    [
        {"args": {"since": WHEN}},
        {"args": {"q": "product"}},
        {"args": {"channel": "assisted"}},
        {"args": {"limit": True}},
        {"args": {"cursor": "more"}},
        {"args": {"min_score": 0.3}},
        {"updates": {"shown": "1 of 2"}},
        {"updates": {"next_cursor": "next"}},
        {"updates": {"total": 2}},
        {"updates": {"total": True}},
        {"updates": {"truncated": True}},
        {"cut": True},
        {"status": "denied"},
        {"tool_class": "write"},
        {"outcome": {"status": "error"}},
    ],
)
def test_personal_read_declines_other_scopes_partial_results_and_errors(
    change: dict[str, Any],
) -> None:
    assert answer(SENT, [SAMPLE], **change) is None
    assert answer(OPEN, ROWS[0:1], openings=True, **change) is None


@pytest.mark.parametrize(
    "extra", ["and cancel one", "in Berlin", "in the last month", "\n\n--- file: notes", "این هفته"]
)
def test_do_not_preempt_a_more_specific_request(extra: str) -> None:
    assert answer(SENT + " " + extra, [], args={"status": ["submitted"]}) is None
    assert answer(MATCHES + " " + extra, ROWS, openings=True) is None
