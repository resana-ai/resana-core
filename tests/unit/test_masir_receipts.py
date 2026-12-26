"""A study topic can be reflected only from its matching approval and exact dated receipt."""

from copy import deepcopy

import pytest

from resana_core.agents.masir_receipts import study_topic

_GROUP = "ae456632-537c-4f7a-b4ab-b16ffb6a8d5b"
_TOPIC = "090025eb-f2f5-473d-b441-306908852ee4"
_DATE = "2027-01-10"


def pair(rejected=False):
    group = {"id": _GROUP, "organiser": True, "name": "گروه پایتون", "topics": []}
    topic = {"id": _TOPIC, "title": "دکوراتورها", "url": None, "due_on": _DATE}
    read = {
        "tool": "masir.list_study_groups",
        "tool_class": "read",
        "tool_call_id": "a",
        "status": "ok",
        "outcome": {
            "status": "ok",
            "tool": "masir.list_study_groups",
            "result": {"status": "ok", "result": [group]},
        },
    }
    status = "rejected" if rejected else "ok"
    write = {
        "tool": "masir.add_group_topic",
        "tool_class": "outward",
        "tool_call_id": "b",
        "approval_id": "ap1",
        "status": status,
        "outcome": {
            "status": status,
            "tool": "masir.add_group_topic",
            "approval_id": "ap1",
            "message": "private review",
        },
    }
    if not rejected:
        write["outcome"]["result"] = {
            "status": "ok",
            "result": {**group, "topics": [topic]},
        }
    args = {"title": topic["title"], "group_id": _GROUP, "due_on": _DATE}
    return ({}, read), (args, write)


@pytest.mark.parametrize("locale", ["en", "fa"])
@pytest.mark.parametrize("rejected", [False, True])
def test_reflects_day_and_decision_without_private_review(locale, rejected):
    lookup, update = pair(rejected)
    lookup[0]["part"] = 1
    update[0]["url"] = None
    before = deepcopy((lookup, update))
    receipt = study_topic(locale, lookup, update)
    assert receipt
    assert all(x in receipt for x in ["گروه پایتون", "دکوراتورها", _DATE])
    assert "private review" not in receipt
    assert receipt != study_topic(locale, *pair(not rejected))
    assert before == (lookup, update)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ((0, 0, "part"), True),
        ((0, 0, "part"), 2),
        ((0, 1, "status"), "unknown"),
        ((0, 1, "tool_class"), "outward"),
        ((0, 1, "outcome", "tool"), "other.list"),
        ((0, 1, "outcome", "result", "cut"), True),
        ((0, 1, "outcome", "result", "result"), [None]),
        ((0, 1, "outcome", "result", "result", 0, "topics"), [{}]),
        ((0, 1, "outcome", "result", "result", 0, "organiser"), False),
        ((1, 0, "title"), "<img>"),
        ((1, 0, "title"), "a\u202eb"),
        ((1, 0, "due_on"), "2027-02-29"),
        ((1, 0, "due_on"), "2027-W01-7"),
        ((1, 0, "url"), "https://example.org"),
        ((1, 0, "group_id"), _TOPIC),
        ((1, 1, "tool_class"), "read"),
        ((1, 1, "approval_id"), "ap2"),
        ((1, 1, "tool_call_id"), "a"),
        ((1, 1, "status"), "pending_approval"),
        ((1, 1, "outcome", "status"), "rejected"),
        ((1, 1, "outcome", "result", "more"), True),
        ((1, 1, "outcome", "result", "result", "id"), _TOPIC),
        ((1, 1, "outcome", "result", "result", "name"), "Other group"),
        ((1, 1, "outcome", "result", "result", "topics", 0, "due_on"), "2027-01-11"),
        ((1, 1, "outcome", "result", "result", "topics", 0, "title"), "Other topic"),
        ((1, 1, "outcome", "result", "result", "topics", 0, "url"), "https://example.org"),
        ((1, 1, "outcome", "result", "result", "topics", 0, "id"), None),
    ],
)
def test_other_or_incomplete_receipts_are_not_reflected(path, value):
    records = pair()
    target = records
    for k in path[:-1]:
        target = target[k]
    target[path[-1]] = value
    assert study_topic("en", *records) is None


def test_no_ambiguous_group_or_duplicate_topic():
    lookup, update = pair()
    groups = lookup[1]["outcome"]["result"]["result"]
    topics = update[1]["outcome"]["result"]["result"]["topics"]
    groups.append(deepcopy(groups[0]))
    assert study_topic("en", lookup, update) is None
    groups.pop()
    topics.append(deepcopy(topics[0]))
    assert study_topic("en", lookup, update) is None
    groups[0]["topics"] = [topics.pop()]
    assert study_topic("en", lookup, update) is None


def test_inconsistent_refusal_is_not_a_receipt():
    lookup, update = pair(True)
    update[1]["outcome"]["result"] = {"status": "ok"}
    assert study_topic("en", lookup, update) is None
