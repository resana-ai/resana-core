"""A long answer is cut at whole rows and says so; the model never sees half a row."""

import json

from resana_core.mcp.gateway import Outcome
from resana_core.mcp.shorten import shorten, size

ROWS = [{"start": f"2027-01-{n % 28 + 1:02}T10:00Z", "n": n} for n in range(312)]


def test_a_short_answer_is_left_alone() -> None:
    assert shorten({"slots": ROWS[:3]}, 12_000) == {"slots": ROWS[:3]}


def test_rows_are_cut_whole_and_counted() -> None:
    cut = shorten({"offering": "o1", "slots": ROWS}, 2000, ("days", "from"))
    shown = len(cut["slots"])
    assert 20 < shown < 312
    assert cut["slots"] == ROWS[:shown]
    assert cut["offering"] == "o1"
    assert next(iter(cut)) == "cut"
    assert cut["cut"] == (
        f"cut: {shown} of 312 shown in slots; ask again with a narrower days, from"
    )
    assert size(cut) <= 2000
    assert size({**cut, "slots": ROWS[: shown + 1]}) > 2000 - 5  # as many as fit


def test_a_bare_list_long_texts_and_many_fields() -> None:
    rows = shorten(ROWS, 1500)
    assert rows["result"] == ROWS[: len(rows["result"])]
    assert "of 312 shown in rows; no input asks for less" in rows["cut"]
    text = shorten({"id": "d1", "body": "م" * 9000}, 1500, ("page",))
    assert text["id"] == "d1"
    assert "of 9000 characters shown in body" in text["cut"]
    big = [{"id": n, "text": "x" * 5000} for n in range(4)]
    both = shorten({"items": big}, 3000)
    assert [i["id"] for i in both["items"]] == [0]
    assert "1 of 4 shown in items" in both["cut"]
    assert "characters shown in items.text" in both["cut"]
    for value in (rows, text, both):
        assert size(value) <= 3000
    fields = {f"field{n}": n for n in range(2000)}
    many = shorten(fields, 1500)
    assert "the first part of" in many["cut"]
    assert size(many) <= 1500


def test_an_outcome_says_what_was_cut() -> None:
    outcome = Outcome("ok", "x.slots", "read", result={"slots": ROWS}, takes=("days",))
    seen = outcome.payload(3000)
    assert len(json.dumps(seen, ensure_ascii=False)) <= 3000
    assert "of 312 shown in slots; ask again with a narrower days" in seen["result"]["cut"]
    assert outcome.payload()["result"] == {"slots": ROWS}
