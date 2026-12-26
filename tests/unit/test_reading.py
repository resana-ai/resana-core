"""A report should never fall back to an unfiltered library response."""

from typing import Any

import pytest

from resana_core.mcp.reading import progress


def _page() -> dict[str, Any]:
    return {
        "status": "ok",
        "progress": {
            "part": 1,
            "page_size": 1,
            "total": 2,
            "in_progress": 1,
            "not_started": 1,
            "finished": 0,
            "notes": "private",
        },
        "link": "https://private.example.test",
        "result": [
            {
                "id": "private",
                "author": "رابرت سجویک",
                "title": "الگوریتم‌ها",
                "format": "book",
                "progress": 40,
                "notes": "private",
                "certificate_url": "private",
            }
        ],
    }


def test_progress_projection_is_complete_and_minimal() -> None:
    page = _page()
    safe = progress(page, 1)
    assert safe
    assert "private" not in str(safe)
    assert safe["result"][0]["title"] == "الگوریتم‌ها"
    assert "part 2" in safe["more"]
    assert "progress_only" in safe["more"]
    assert progress(page, 2) is None
    page["progress"].update(part=2, not_started=0, in_progress=2)
    last = progress(page, 2)
    assert last
    assert "more" not in last
    page["progress"].update(total=0, part=1, in_progress=0)
    page["result"] = []
    assert progress(page, 1) == {
        "status": "ok",
        "progress": {
            "part": 1,
            "page_size": 1,
            "total": 0,
            "finished": 0,
            "not_started": 0,
            "in_progress": 0,
        },
        "result": [],
    }


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("title", None),
        ("author", {}),
        ("format", []),
        ("progress", True),
        ("progress", -1),
        ("progress", 101),
        ("progress", 100),
    ],
)
def test_progress_refuses_a_wrong_or_inconsistent_row(field: str, bad: Any) -> None:
    page = _page()
    page["result"][0][field] = bad
    assert progress(page, 1) is None


def test_progress_refuses_incomplete_or_legacy_responses() -> None:
    page = _page()
    assert progress({"status": "ok", "result": page["result"]}, 1) is None
    page["progress"]["finished"] = 1
    assert progress(page, 1) is None
    page["progress"]["finished"] = False
    assert progress(page, 1) is None
    page["progress"]["finished"] = 0
    page["result"] = []
    assert progress(page, 1) is None
