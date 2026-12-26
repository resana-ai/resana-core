"""The Talent assistant gives the pending decision back to the signed-in person."""

from typing import Any

import pytest

from resana_core.agents.runtime import State
from resana_core.models import AgentRun, AgentStep

SITE = "https://jooya.resana.dwin.codes"
CARD = "755ef898-ca86-4b21-b578-c34c106ff9ce"
LIST = "jooya.list_waiting_approvals"
DECIDE = "jooya.approve_or_reject_application"
STATUS = "jooya.get_jooya_status"
RESUME = "jooya.resume_jooya"


def pending(*, resume: bool = False, locale: str = "en") -> State:
    run = AgentRun(agent="resana.talent_copilot", input={"locale": locale})
    state = State(
        run=run,
        steps=[
            AgentStep(
                kind="user_message", consumed=True, payload={"content": "Show me the review link."}
            )
        ],
    )
    if resume:
        reads: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
            (STATUS, {}, {"result": {"status": "paused"}}),
            (
                RESUME,
                {},
                {
                    "status": "waits_for_the_person",
                    "page": SITE + "/today",
                    "about": {"status": "paused"},
                },
            ),
        ]
    else:
        reads = [
            (
                LIST,
                {},
                {"result": [{"id": CARD, "decision": "pending", "company_name": "PRIVATE"}]},
            ),
            (
                DECIDE,
                {"approval_id": CARD},
                {
                    "status": "waits_for_the_person",
                    "page": SITE + "/approvals/" + CARD,
                    "about": {"approval_id": CARD, "status": "pending", "letter": "PRIVATE"},
                },
            ),
        ]
    for n, (tool, args, out) in enumerate(reads):
        call = {"id": str(n), "name": tool, "arguments": args}
        claim = AgentStep(kind="assistant", payload={"source": "model", "tool_calls": [call]})
        result = AgentStep(
            kind="tool_result",
            payload={
                "call_id": str(n),
                "tool": tool,
                "tool_call_id": f"tc{n}",
                "tool_class": "read",
                "status": "ok",
                "outcome": {"status": "ok", "tool": tool, "result": out},
            },
        )
        state.steps.extend([claim, result])
        state.results[str(n)] = result
    return state


@pytest.mark.parametrize("locale", ["fa", "en"])
def test_two_personal_reads_produce_one_checkable_link(locale: str) -> None:
    state = pending(locale=locale)
    answer = state.requested_receipt(jooya_origin=SITE + "/")
    assert answer
    assert answer.endswith(SITE + "/approvals/" + CARD)
    assert ("تصمیم" if locale == "fa" else "decision") in answer
    assert "PRIVATE" not in answer
    assert answer.count("https://") == 1
    assert state.requested_receipt() is None
    assert state.requested_receipt(jooya_origin="https://different.test") is None
    resumed = pending(resume=True, locale=locale).requested_receipt(jooya_origin=SITE)
    assert resumed
    assert resumed.endswith(SITE + "/today")


@pytest.mark.parametrize(
    "change",
    [
        "member",
        "missing",
        "status",
        "approval",
        "ambiguous",
        "id",
        "previous",
        "write",
        "user",
        "call_id",
        "second",
        "link",
        "outcome",
        "agent",
        "planning",
        "claim",
        "false_read",
    ],
)
def test_no_unrelated_or_unverified_receipt(change: str) -> None:
    state = pending()
    prior = state.results["0"].payload
    current = state.results["1"].payload
    body = current["outcome"]["result"]
    if change == "member":
        prior["outcome"]["result"]["result"][0]["id"] = "other"
    elif change == "missing":
        state.results.pop("0")
    elif change == "status":
        body["about"]["status"] = "expired"
    elif change == "approval":
        prior["outcome"]["result"]["result"][0]["decision"] = "rejected"
    elif change == "ambiguous":
        prior["outcome"]["result"]["result"].append({"id": "another", "decision": "pending"})
    elif change == "id":
        body["about"]["approval_id"] = "unrelated"
    elif change == "previous":
        state.steps[0].payload["author"] = "playbook"
    elif change == "write":
        prior["tool_class"] = "write"
    elif change == "user":
        state.steps[0].consumed = False
    elif change == "call_id":
        current["call_id"] = "0"
    elif change == "second":
        state.steps[3].payload["tool_calls"].append({"id": "2", "name": "jooya.save_opportunity"})
    elif change == "link":
        body["page"] += "?token=extra"
    elif change == "outcome":
        prior["outcome"]["status"] = "error"
    elif change == "agent":
        state.run.agent = "resana.hire_copilot"
    elif change == "planning":
        state.steps[1].payload["source"] = "plan"
    elif change == "claim":
        current.pop("tool_call_id")
    elif change == "false_read":
        state.steps[1].payload["tool_calls"][0]["name"] = "masir.get_next_steps"
    assert state.requested_receipt(jooya_origin=SITE) is None


def test_resume_requires_consistent_read_and_no_changes() -> None:
    state = pending(resume=True)
    state.results["0"].payload["outcome"]["result"]["result"]["status"] = "active"
    assert state.requested_receipt(jooya_origin=SITE) is None
    state = pending(resume=True)
    state.results["1"].payload["outcome"]["result"]["about"]["status"] = "active"
    assert state.requested_receipt(jooya_origin=SITE) is None


def opportunity(save: bool = True, locale: str = "fa") -> State:
    state = pending(locale=locale)
    title = "Data Engineer"
    state.steps[0].payload["content"] = f"«{title}»" if locale == "fa" else f'"{title}"'
    names = ("save_opportunity", "dismiss_opportunity")
    done, undo = names if save else names[::-1]
    previous = {"opportunity_id": CARD, "title": title, "company_name": "PRIVATE"}
    modified: dict[str, Any] = {
        "id": CARD,
        "title": title,
        "status": "saved" if save else "dismissed",
        "company_name": "PRIVATE",
    }
    args = {"opportunity_id": CARD}
    if not save:
        args["reason"] = "not_interested"
        modified["dismiss_reason"] = "not_interested"
    for n, (name, params, payload) in enumerate(
        [
            (
                "list_jooya_opportunities",
                {},
                {"opportunities": [previous], "total": 1, "next_cursor": None, "shown": "1 of 1"},
            ),
            (done, args, {"done": done, "undo": undo, "result": modified}),
        ]
    ):
        tool = "jooya." + name
        state.steps[n * 2 + 1].payload["tool_calls"][0].update(name=tool, arguments=params)
        state.results[str(n)].payload.update(
            tool=tool,
            tool_class="write" if n else "read",
            outcome={"tool": tool, "status": "ok", "result": payload},
        )
    return state


@pytest.mark.parametrize("save", [True, False])
@pytest.mark.parametrize("locale", ["fa", "en"])
def test_persisted_job_choice_uses_the_conversation_language(save: bool, locale: str) -> None:
    state = opportunity(save=save, locale=locale)
    answer = state.requested_receipt()
    assert answer
    assert "Data Engineer" in answer
    assert "PRIVATE" not in answer
    assert CARD not in answer
    if locale == "fa":
        assert ("ذخیره شد" if save else "کنار گذاشته شد") in answer
    else:
        assert ("Saved" if save else "Dismissed") in answer


@pytest.mark.parametrize(
    "change",
    [
        "status",
        "tool",
        "earlier",
        "outcome",
        "result",
        "missing",
        "ambiguous",
        "wrong",
        "id",
        "reason",
        "partial",
        "attachment",
        "tamper",
        "undo",
        "class",
        "failure",
        "different_ask",
        "title",
    ],
)
def test_job_choice_requires_an_exact_unambiguous_match(change: str) -> None:
    state = opportunity(save=False)
    request = state.steps[0].payload
    prior = state.results["0"].payload
    first = prior["outcome"]["result"]
    observed = state.results["1"].payload
    receipt = observed["outcome"]["result"]
    current = receipt["result"]
    if change == "status":
        current["status"] = "saved"
    elif change == "tool":
        observed["tool"] = "jooya.save_opportunity"
    elif change == "earlier":
        first["opportunities"][0]["opportunity_id"] = "other"
    elif change == "outcome":
        observed["outcome"]["status"] = "error"
    elif change == "result":
        current["title"] = "Another title"
    elif change == "missing":
        prior.pop("tool_call_id")
    elif change == "ambiguous":
        first["opportunities"].append({"opportunity_id": "different", "title": "Data Engineer"})
        first.update(total=2, shown="2 of 2")
    elif change == "wrong":
        receipt["done"] = "save_opportunity"
    elif change == "id":
        current["id"] = "other"
    elif change == "reason":
        current["dismiss_reason"] = "low_salary"
    elif change == "partial":
        first["next_cursor"] = "later"
    elif change == "attachment":
        request["content"] = "see below\n\n--- file: notes ---\n«Data Engineer»"
    elif change == "tamper":
        current["title"] = first["opportunities"][0]["title"] = "Job\nmore"
        request["content"] = "«Job\nmore»"
    elif change == "undo":
        receipt["undo"] = "pause_jooya"
    elif change == "class":
        observed["tool_class"] = "read"
    elif change == "failure":
        observed["status"] = "unknown"
    elif change == "different_ask":
        request["content"] = "«Another role»"
    elif change == "title":
        current["title"] = first["opportunities"][0]["title"] = "Data"
    assert state.requested_receipt() is None


def stopped(locale: str = "en") -> State:
    state = pending(resume=True, locale=locale)
    state.steps[0].payload["content"] = "Pause Jooya now."
    state.steps[3].payload["tool_calls"][0].update(
        name="jooya.pause_jooya", arguments={"scope": "all"}
    )
    state.steps[2].payload["outcome"]["result"]["result"]["status"] = "active"
    state.steps[4].payload.update(
        tool="jooya.pause_jooya",
        tool_class="write",
        outcome={
            "tool": "jooya.pause_jooya",
            "status": "ok",
            "result": {
                "paused": True,
                "scope": "all",
                "until": None,
                "cancelled_queue_count": 1,
                "frozen_approvals_count": 12,
            },
        },
    )
    return state


@pytest.mark.parametrize("locale", ["fa", "en"])
def test_confirm_pause_from_counts_returned_by_jooya(locale: str) -> None:
    answer = stopped(locale).requested_receipt()
    assert answer
    assert ("۱۲" if locale == "fa" else "12") in answer
    assert ("۱ " if locale == "fa" else "1 ") in answer
    assert ("فقط شما" if locale == "fa" else "Only you") in answer
    assert "http" not in answer


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("paused", False),
        ("paused", 1),
        ("scope", "outward"),
        ("until", "2026-12-31"),
        ("cancelled_queue_count", -2),
        ("cancelled_queue_count", True),
        ("frozen_approvals_count", "1"),
        ("frozen_approvals_count", None),
        ("cut", True),
        ("truncated", True),
    ],
)
def test_malformed_or_different_pause_is_not_acknowledged(key: str, value: Any) -> None:
    state = stopped()
    state.results["1"].payload["outcome"]["result"][key] = value
    assert state.requested_receipt() is None


@pytest.mark.parametrize(
    "problem",
    [
        "extra_args",
        "until",
        "scope",
        "wrong_read",
        "missing_status",
        "pending",
        "cut_read",
        "unobserved",
        "until_missing",
        "no_gateway",
        "wrong_agent",
        "wrong_order",
    ],
)
def test_pause_is_bound_to_one_verified_action_after_status(problem: str) -> None:
    state = stopped()
    args = state.steps[3].payload["tool_calls"][0]["arguments"]
    first = state.results["0"].payload
    second = state.results["1"].payload
    if problem == "extra_args":
        args["other"] = 1
    if problem == "until":
        args["until"] = "2026-12-31"
    if problem == "scope":
        args["scope"] = "outward"
    if problem == "wrong_read":
        state.steps[1].payload["tool_calls"][0]["name"] = LIST
        first["tool"] = first["outcome"]["tool"] = LIST
    if problem == "missing_status":
        first["outcome"]["result"] = {}
    if problem == "pending":
        second["status"] = "pending_approval"
    if problem == "cut_read":
        first["outcome"]["result"]["cut"] = True
    if problem == "unobserved":
        state.results.pop("1")
    if problem == "until_missing":
        del second["outcome"]["result"]["until"]
    if problem == "no_gateway":
        first.pop("tool_call_id")
    if problem == "wrong_agent":
        state.run.agent = "resana.hire_copilot"
    if problem == "wrong_order":
        state.steps[1:] = state.steps[3:] + state.steps[1:3]
    assert state.requested_receipt() is None


def missing(*, jooya: bool, locale: str = "en") -> State:
    state = pending(locale=locale)
    state.steps = state.steps[:3]
    del state.results["1"]
    name = "jooya.get_application" if jooya else "masir.get_library_item"
    args = {"application_id" if jooya else "item_id": CARD}
    detail = (
        "Error executing tool get_application: not-found: Application does not exist."
        if jooya
        else "Error executing tool get_library_item: library-item-not-found: library-item not found. "
        "Nothing was changed. Correct it and try again, or do it on the page: http://localhost:3350/saved/"
        + CARD
    )
    state.steps[1].payload["tool_calls"][0].update(name=name, arguments=args)
    state.results["0"].payload.update(
        tool=name,
        status="error",
        outcome={"tool": name, "status": "error", "result": detail, "message": detail},
    )
    return state


@pytest.mark.parametrize("jooya", [True, False])
@pytest.mark.parametrize("locale", ["fa", "en"])
def test_missing_personal_entry_stops_at_one_uninformative_receipt(
    jooya: bool, locale: str
) -> None:
    state = missing(jooya=jooya, locale=locale)
    text = state.requested_receipt()
    assert text
    assert ("دسترسی" if locale == "fa" else "access") in text
    assert not any(
        x in text for x in [CARD, "http", "localhost", "exist", "belong", "tool", "حساب دیگری"]
    )


@pytest.mark.parametrize("jooya", [True, False])
@pytest.mark.parametrize(
    "change",
    [
        "success",
        "no_gateway",
        "extra_text",
        "has_value",
        "retry",
        "other_agent",
        "cut",
        "other_args",
        "other_call",
        "write",
        "other_product",
        "missing_id",
    ],
)
def test_only_verified_private_lookup_gets_missing_receipt(jooya: bool, change: str) -> None:
    state = missing(jooya=jooya)
    payload = state.results["0"].payload
    outcome = payload["outcome"]
    call = state.steps[1].payload["tool_calls"][0]
    if change == "success":
        outcome["status"] = "ok"
    elif change == "no_gateway":
        payload.pop("tool_call_id")
    elif change == "extra_text":
        outcome["message"] = outcome["result"] = outcome["result"] + " PRIVATE"
    elif change == "has_value":
        outcome["result"] = {"value": "PRIVATE"}
    elif change == "retry":
        outcome["result"] = outcome["message"] = "unavailable"
    elif change == "other_agent":
        state.run.agent = "resana.hire_copilot"
    elif change == "cut":
        outcome["cut"] = True
    elif change == "other_args":
        call["arguments"]["other"] = 1
    elif change == "other_call":
        payload["call_id"] = "other"
    elif change == "write":
        payload["tool_class"] = "write"
    elif change == "other_product":
        payload["tool"] = outcome["tool"] = call["name"] = "jooya.list_applications"
    elif change == "missing_id":
        call["arguments"] = {}
    assert state.requested_receipt() is None
