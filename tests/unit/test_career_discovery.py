"""Regressions for repeated finder calls on a large, bilingual tool catalogue."""

from types import SimpleNamespace
from typing import Any

import pytest

from resana_core.agents.runtime import State, model_name
from resana_core.agents.toolbox import FINDER, career_hint


def _state(*turns: str | list[str]) -> State:
    steps: list[Any] = []
    results: dict[str, Any] = {}
    for i, turn in enumerate(turns):
        if turn == "reply":
            steps.append(SimpleNamespace(kind="user_message", payload={"content": "new task"}))
            continue
        key = str(i)
        tool = FINDER if isinstance(turn, list) else turn
        name_list = turn if isinstance(turn, list) else []
        steps.append(
            SimpleNamespace(kind="assistant", payload={"tool_calls": [{"id": key, "name": tool}]})
        )
        results[key] = SimpleNamespace(
            payload={
                "outcome": {
                    "status": "ok",
                    "tool": tool,
                    "result": {"tools": [{"name": name} for name in name_list]},
                }
            }
        )
    return State(run=None, steps=steps, results=results)  # type: ignore[arg-type]


def test_stale_discovery_pauses_after_two_empty_or_three_equivalent_results() -> None:
    a, b = ["a.read", "b.read"], ["b.read"]
    assert _state([], []).repeated_discovery()
    assert _state(a, b, a).repeated_discovery()
    assert not _state(a, b).repeated_discovery()
    for progress in (["c.read"], "reply", "a.read"):
        assert not _state(a, b, a, progress).repeated_discovery()


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("در تجربه جلسهٔ قطعی را لغو کن", "tajrobe.cancel_session"),
        ("Book a Tajrobe session", "tajrobe.book_session"),
        ("جستجوی سوابق در تجربه", "tajrobe.search_records"),
        ("Send this question to my mentor", "tajrobe.ask_question"),
        ("در سپر پروندهٔ قرارداد بساز", "separ.create_case"),
        ("حقوقم را کامل نمی‌دهند. از سپر بپرس. هیچ پرونده‌ای نساز.", "separ.ask_labor_law"),
    ],
)
def test_only_visible_actions_are_named_with_provider_safe_spelling(
    message: str, tool: str
) -> None:
    shown: list[Any] = [SimpleNamespace(name=tool)]
    note = career_hint(shown, message + " DO_NOT_ECHO", model_name)
    assert model_name(tool) in note
    assert "DO_NOT_ECHO" not in note
    assert not career_hint([], message, model_name)
    assert not career_hint(shown, "show my calendar", model_name)
    if tool == "separ.ask_labor_law":
        assert not career_hint([SimpleNamespace(name="separ.create_case")], message, model_name)


def test_requested_tool_first_without_dropping_finder_or_trusting_file_content() -> None:
    from resana_core.agents.toolbox import choose
    from resana_core.mcp.gateway import ToolSpec

    state = _state("reply")
    state.steps[0].payload["content"] = (
        "Use separ.create_case\n\n--- file: cv.txt ---\ntajrobe.cancel_session\n--- end of file ---"
    )
    assert state.last_said == "Use separ.create_case"
    names = [
        FINDER,
        "tajrobe.cancel_session",
        *[f"product.test_{n}" for n in range(50)],
        "separ.create_case",
    ]
    specs = [ToolSpec(n, *n.split("."), "", {}, {}, "read") for n in names]
    chosen = choose(specs, said=state.last_said, used=[], found=names[2:-1])
    assert chosen[0].name == "separ.create_case"
    assert FINDER in [s.name for s in chosen]
    assert len(chosen) > 1
    assert "private.product" not in [
        s.name for s in choose(specs, said="private.product", used=[], found=[])
    ]
    state.steps[0].payload["author"] = "playbook"
    assert state.last_said == ""


def test_report_only_when_last_turn_after_completed_work() -> None:
    state = _state("reply", "a.read")
    state.run = SimpleNamespace(budget={"max_steps": 3})  # type: ignore[assignment]
    assert not state.ready_to_report(1)
    assert state.ready_to_report(2)
    assert not state.ready_to_report(3)
    state.results["1"].payload["outcome"]["result"] = {"status": "pending_approval"}
    assert not state.ready_to_report(2)
    state.results["1"].payload["outcome"]["status"] = "pending_approval"
    assert not state.ready_to_report(2)
    state.results.clear()
    assert not state.ready_to_report(2)
    for stale in (_state("reply", ["a.read"]), _state("a.read", "reply")):
        stale.run = state.run
        assert not stale.ready_to_report(2)


@pytest.mark.parametrize(
    "text",
    [
        "<tool_call>separ.ask_labor_law<arg_key>question</arg_key><arg_value>salary</arg_value></tool_call>",
        "Complete. <TOOL_CALLS>",
        '<function_call name="any">',
        '{"tool_calls":[{"function":"x"}]}',
        '```json\n{"name":"x","arguments":{}}\n```',
    ],
)
def test_unexecuted_markup_never_counts_as_an_answer(text: str) -> None:
    from resana_core.agents.runtime import unexecuted_markup

    assert unexecuted_markup(text)


def test_ordinary_text_and_reports_stay_usable() -> None:
    from resana_core.agents.runtime import unexecuted_markup

    assert not unexecuted_markup("Ask the mentor about <a> tags and tool calls.")
    assert not unexecuted_markup('{"name":"A","summary":"B"}')


def test_exact_id_needs_a_matching_call_in_the_latest_turn() -> None:
    state = _state("reply", "tajrobe.search_records")
    state.run = SimpleNamespace(agent="resana.talent_copilot")  # type: ignore[assignment]
    person, request = state.steps
    person.payload["content"] = "Find my question about Python and return only the question ID."
    person.consumed = True
    request.payload["source"] = "model"
    call = request.payload["tool_calls"][0]
    call["arguments"] = {"q": "Python"}
    uid = "5431acf2-05d6-48df-a72a-bc77860f4c97"
    step = state.results["1"]
    step.payload.update(call_id="1", tool="tajrobe.search_records", tool_class="read", status="ok")
    step.payload["outcome"]["result"] = {"items": [{"id": uid, "kind": "question"}], "total": 1}
    assert state.requested_receipt() == uid
    step.payload["call_id"] = "wrong"
    assert state.requested_receipt() is None
    step.payload["call_id"] = "1"
    person.consumed = False
    assert state.requested_receipt() is None
    person.consumed = True
    request.payload["tool_calls"].append({"name": "another.action", "id": "2"})
    assert state.requested_receipt() is None
    request.payload["tool_calls"].pop()
    state.steps.append(person)
    assert state.requested_receipt() is None


@pytest.mark.parametrize(
    "task",
    [
        "Which jobs are still drafts in Kadr? List their exact titles only.",
        "Show only the titles of Kadr draft positions.",
        "در کادر پیش‌نویس‌های شغلی شرکت را پیدا کن. فقط عنوان دقیق انگلیسی هر پیش‌نویس را بنویس.",
    ],
)
def test_kadr_can_return_requested_titles_from_one_verified_status_page(task: str) -> None:
    from resana_core.agents.receipts import job_title_status

    state = _state("reply", "kadr.list_jobs")
    state.run = SimpleNamespace(agent="resana.hire_copilot")  # type: ignore[assignment]
    person, request = state.steps
    person.consumed = True
    person.payload["content"] = task
    request.payload["source"] = "model"
    call = request.payload["tool_calls"][0]
    call["arguments"] = {"status": "draft"}
    row = {"title": "Support analyst", "status": "draft", "job_id": "job_1"}
    rows = [row, {**row, "title": "Product designer", "job_id": "job_2"}]
    result = {"items": rows, "total": 2, "next_cursor": None}
    step = state.results["1"]
    step.payload.update(call_id="1", tool="kadr.list_jobs", tool_class="read", status="ok")
    step.payload["outcome"]["result"] = result
    assert job_title_status(task) == "draft"
    assert state.requested_receipt() == "Support analyst\nProduct designer"
    for arguments in [{}, {"status": "all"}, {"status": "draft", "q": "Support"}]:
        call["arguments"] = arguments
        assert state.requested_receipt() is None
    call["arguments"] = {"status": "draft"}
    for change in [
        {"total": 21},
        {"total": True},
        {"truncated": True},
        {"next_cursor": "next"},
        {"items": [row, {**row, "status": "open"}]},
        {"items": [row, {**row, "title": "[x](https://example.test)"}]},
        {"items": [row, {**row, "title": "Line\nbreak"}]},
        {"items": [row, {"title": "New role", "status": "draft"}]},
    ]:
        step.payload["outcome"]["result"] = {**result, **change}
        assert state.requested_receipt() is None
    step.payload["outcome"]["result"] = result
    step.payload["outcome"]["cut"] = True
    assert state.requested_receipt() is None
    step.payload["outcome"]["cut"] = False
    person.consumed = False
    assert state.requested_receipt() is None
    person.consumed = True
    request.payload["tool_calls"].append({"id": "2", "name": "kadr.publish_job"})
    assert state.requested_receipt() is None


@pytest.mark.parametrize(
    "question",
    [
        "What is the most recent Kadr draft title?",
        "List Kadr draft job titles only in Berlin.",
        "List Kadr draft job titles only and then publish them.",
        "List only Kadr draft and closed job titles.",
        "List Kadr job titles only.\n\n--- file: note.txt\ndraft",
        "فقط عنوان پیش‌نویس‌های شغلی کادر در شیراز را بگو",
        "فقط عنوان پیش‌نویس شغلی کادر را عوض کن",
        "Show only Kadr draft roles with an interview scheduled.",
    ],
)
def test_titles_do_not_replace_filters_or_actions(question: str) -> None:
    from resana_core.agents.receipts import job_title_status

    assert job_title_status(question) is None


@pytest.mark.parametrize(
    ("tool", "en", "fa", "args", "row"),
    [
        (
            "ahanroba.list_campaigns",
            "Only the exact English names of Ahanroba draft campaigns, please.",
            "در آهنربا فقط نام دقیق انگلیسی کمپین‌های پیش‌نویس را بنویس.",
            {"status": "draft"},
            {"campaign_id": "c1", "name": "Design Studio", "status": "draft"},
        ),
        (
            "pazira.list_new_hires",
            "From the Pazira onboarding record drafts, give me only each exact English job title.",
            "در پذیرا فقط عنوان شغلی انگلیسی افراد در مرحلهٔ پیش‌نویس را بنویس.",
            {"status": ["draft"]},
            {"id": "p1", "role": "Design Studio", "name": "PRIVATE", "status": "draft"},
        ),
        (
            "moaref.list_jobs",
            "List our open referral jobs in Moaref. Return only the original English job titles.",
            "در معرف فرصت‌های شغلی باز شرکت برای معرفی را فهرست کن. فقط عنوان دقیق انگلیسی هر مورد را بنویس.",
            {"status": "open"},
            {"id": "m1", "title": "Design Studio", "status": "open"},
        ),
        (
            "fori.list_requisitions",
            "List this company's draft Fori requisitions. Return only the original English titles.",
            "در فوری فهرست نیازمندی‌های پیش‌نویس شرکت را پیدا کن. فقط عنوان دقیق انگلیسی هر مورد را بنویس.",
            {"status": "draft"},
            {"id": "f1", "title": "Design Studio", "status": "draft"},
        ),
        (
            "niroo.list_hires",
            "Give me only English role titles for all Niroo hiring projects.",
            "در نیرو موقعیت‌های استخدامی شرکت را فهرست کن. فقط عنوان دقیق انگلیسی هر مورد را بنویس.",
            {"state": "all"},
            {"hire_id": "n1", "role_title": "Design Studio", "state": "completed"},
        ),
    ],
)
def test_exact_list_only_uses_complete_unfiltered_authorized_records(
    tool: str, en: str, fa: str, args: dict[str, Any], row: dict[str, str]
) -> None:
    from resana_core.agents.receipts import requested_titles, title_request

    def read(
        text: str = en,
        arguments: dict[str, Any] = args,
        item: dict[str, str] = row,
        **extra: Any,
    ) -> str | None:
        result = {"items": [item], "total": 1, "next_cursor": None, **extra}
        return requested_titles(
            text,
            arguments,
            {
                "tool": tool,
                "status": "ok",
                "tool_class": "read",
                "outcome": {"status": "ok", "tool": tool, "result": result},
            },
        )

    for task in (en, fa):
        target = title_request(task)
        assert target
        assert target.tool == tool
        assert target.filters == args
        assert read(task) == "Design Studio"
        assert read(task + " in Madrid") is None
        assert read(task + " و بعد حذف کن") is None
        assert read(task + "\n\n--- file: a") is None
    assert read(arguments={**args, "q": "a"}) is None
    assert read(arguments={**args, "rows_from": 3}) is None
    assert read(arguments={**args, "cursor": "skip"}) is None
    assert read(arguments={"status": "closed"}) is None
    assert read(more="next page") is None
    assert read(next_cursor="next") is None
    assert read(total=2) is None
    assert read(items=[row, row], total=2) is None
    assert read(cut=True) is None
    if tool == "ahanroba.list_campaigns":
        assert read(total=None) is None
        assert read(item={**row, "name": "Role\n<script>"}) is None
        assert read(item={**row, "name": "نقش"}) is None
    elif tool == "niroo.list_hires":
        assert read(arguments={}) is None
        assert read(arguments={"state": "active"}) is None
    else:
        assert read(item={**row, "status": "closed"}) is None


def test_decision_notes_stay_out_of_model_history_and_approval_search() -> None:
    from resana_core.agents.receipts import VERDICTS, conversation_step

    state = _state("core.invite_member", "core.list_approvals")
    action = state.results["0"].payload
    action["status"] = "rejected"
    action["outcome"].update(
        status="rejected", message=f"{VERDICTS['changes_requested']}: REVIEW_ONLY"
    )
    listing = state.results["1"].payload
    listing["tool"] = "core.list_approvals"
    listing["outcome"]["result"] = {"items": [{"status": "approved", "note": "REVIEW_ONLY"}]}
    text = str(state.messages(4096))
    assert "REVIEW_ONLY" not in text
    assert VERDICTS["changes_requested"] in text
    assert "REVIEW_ONLY" not in str(conversation_step(listing))
    assert "REVIEW_ONLY" in str(listing)
    assert "REVIEW_ONLY" in str(action)
    action["outcome"]["message"] = "REVIEW_ONLY"
    assert "REVIEW_ONLY" not in str(state.messages(4096))


@pytest.mark.parametrize("lang", ["fa", "en"])
def test_only_a_verified_single_read_outage_uses_the_gateway_notice(lang: str) -> None:
    from resana_core.agents.runtime import outcome_view
    from resana_core.i18n import Translator
    from resana_core.mcp.gateway import Outcome

    tool = "fori.list_requisitions"
    product = "فوری" if lang == "fa" else "Fori"
    state = _state("reply", tool)
    state.run = SimpleNamespace(  # type: ignore[assignment]
        agent="resana.hire_copilot", input={"locale": lang}
    )
    person, request = state.steps
    person.consumed = True
    request.payload["source"] = "model"
    notice = Translator(lang)("agents.product_unavailable", product=product)
    failure = Outcome("error", tool, "read", message=notice, error="product_unavailable")
    step = state.results["1"]
    step.payload = outcome_view("1", failure, 5000)
    assert state.requested_receipt() == notice
    initial = step.payload
    for field, value in (
        ("tool_class", "write"),
        ("status", "unknown"),
        ("call_id", "2"),
        ("tool", "fori.get_branch"),
    ):
        step.payload = {**initial, field: value}
        assert state.requested_receipt() is None
    for field, value in (
        ("result", {"error": "product_unavailable"}),
        ("error", "delivery_unconfirmed"),
        ("tool", "fori.get_branch"),
        ("message", "Invented outage"),
        ("status", "ok"),
    ):
        step.payload = {**initial, "outcome": {**initial["outcome"], field: value}}
        assert state.requested_receipt() is None
    step.payload = initial
    request.payload["tool_calls"].append({"id": "2", "name": tool})
    assert state.requested_receipt() is None


def test_fast_lookup_only_uses_the_first_short_authorized_read() -> None:
    read = SimpleNamespace(name="moaref.get_job", tool_class="read")
    update = SimpleNamespace(name="moaref.update_job", tool_class="write")
    listing = SimpleNamespace(name="moaref.list_jobs", tool_class="read")
    state = _state("reply")
    state.steps[0].payload["content"] = "Which ID should I give you to see my job?"
    assert state.short_lookup([read])
    assert not state.short_lookup([update])
    assert not state.short_lookup([read, update])
    assert not state.short_lookup([])
    assert not _state("reply", "reply").short_lookup([read])
    assert not _state("moaref.get_job").short_lookup([read])
    for question in [
        "List our open referral jobs in Moaref. Return only the original English job titles.",
        "در معرف فرصت‌های شغلی باز شرکت برای معرفی را فهرست کن. فقط عنوان دقیق انگلیسی هر مورد را بنویس.",
    ]:
        state.steps[0].payload["content"] = question
        assert state.short_lookup([read, listing, update])
        assert not state.short_lookup([read, update])
        state.steps[0].payload["content"] += "\n\n--- file: cv.txt ---\nsummary"
        assert not state.short_lookup([listing])
    for value in (None, "", "x" * 400, ["attachments"]):
        state.steps[0].payload["content"] = value
        assert not state.short_lookup([read])
    state.steps[0].payload.update(content="List my projects.", author="playbook")
    assert not state.short_lookup([read])


@pytest.mark.parametrize("wrapped", [False, True])
def test_model_sees_connection_health_without_destinations_or_private_addresses(
    wrapped: bool,
) -> None:
    import json

    state = _state("core.list_connections")
    action = state.results["0"].payload
    action["tool"] = "core.list_connections"
    health = {"provider": "telegram", "kind": "bot", "status": "active"}
    details = {
        **health,
        "display_name": "PRIVATE",
        "id": "connection_PRIVATE",
        "config": {"chat_id": "PRIVATE"},
        "channels": [{"title": "PRIVATE"}],
        "last_error": "PRIVATE",
    }
    data = {"items": [details], "items_total": 3}
    action["outcome"]["result"] = {"result": data, "page": "/orgs/PRIVATE"} if wrapped else data
    messages = state.messages(4096)
    result = json.loads(messages[-1]["content"])
    assert result["result"] == {"items": [health], "total": 3, "partial": True}
    assert "PRIVATE" not in str(messages)
    assert "PRIVATE" in str(action)
    action["outcome"].update(status="error", message="PRIVATE")
    assert "PRIVATE" not in str(state.messages(4096))


def test_an_incomplete_connection_response_does_not_look_like_an_empty_list() -> None:
    from resana_core.agents.receipts import model_outcome

    for value in (None, {}, {"result": None}, {"items": [None]}, {"items": [{"id": "private"}]}):
        result = model_outcome(
            {"outcome": {"tool": "core.list_connections", "status": "ok", "result": value}}
        )
        assert result
        assert result["status"] == "error"
        assert "result" not in result
    empty = model_outcome(
        {"outcome": {"tool": "core.list_connections", "status": "ok", "result": {"items": []}}}
    )
    assert empty
    assert empty["result"] == {"items": []}


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        (
            "I need to review a campaign. Which details should I give you first?",
            "ahanroba.get_campaign",
        ),
        ("What do you need from me for this referral?", "moaref.get_job"),
        ("برای بررسی موقعیت چه شناسه‌ای لازم است؟", "niroo.get_hire"),
        ("هنوز شناسه را نگفته‌ام. آن را از من بپرس.", "fori.get_requisition_part"),
    ],
)
def test_asking_for_the_required_identifier_never_suggests_a_guess(message: str, tool: str) -> None:
    shown: list[Any] = [SimpleNamespace(name=tool)]
    hint = career_hint(shown, message + " ACCOUNT_92", model_name)
    assert model_name(tool) in hint
    assert "one short question" in hint
    assert "without calling" in hint
    assert "ACCOUNT_92" not in hint
    assert not career_hint([], message, model_name)
    assert not career_hint(shown, "Open record item_2345.", model_name)
