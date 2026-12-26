"""Tool calls as models really send them, and products that are gone when they are called."""

import json
import socket
import time
from types import SimpleNamespace
from typing import Any

import pytest

from resana_core.agents.runtime import State, system_prompt, unwrapped
from resana_core.ai.config import AiLayerSettings
from resana_core.mcp.federation import (
    REFUSED_PAUSE,
    Federation,
    ProductUnavailableError,
    RemoteTool,
)

SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}}


def test_arguments_one_level_too_deep_are_taken_out() -> None:
    title = {"title": "کارشناس پشتیبانی"}
    assert unwrapped({"parameters": '{"title": "کارشناس پشتیبانی"}'}, SCHEMA) == title
    assert unwrapped({"arguments": title}, SCHEMA) == title


def test_other_arguments_stay_as_they_were_sent() -> None:
    own = {"properties": {"parameters": {"type": "object"}}}
    for sent, schema in (
        ({"title": "x"}, SCHEMA),
        ({}, SCHEMA),
        ({"parameters": {"a": 1}}, own),  # the tool really has such a field
        ({"parameters": {"title": "x"}, "title": "y"}, SCHEMA),
        ({"parameters": "not json"}, SCHEMA),
        ({"parameters": "[1]"}, SCHEMA),
        ({"parameters": {"title": "x"}}, {}),  # the fields of the tool are not known
        ({"parameters": {"title": "x"}}, {**SCHEMA, "additionalProperties": True}),
    ):
        assert unwrapped(sent, schema) == sent


@pytest.mark.anyio
async def test_a_call_to_a_product_that_is_gone_says_so_and_nothing_else() -> None:
    seen: list[tuple[str, list[RemoteTool] | None]] = []

    async def saw(product: str, tools: list[RemoteTool] | None) -> None:
        seen.append((product, tools))

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    federation = Federation(AiLayerSettings(), saw=saw)
    with pytest.raises(ProductUnavailableError) as caught:
        await federation.call_tool("kadr", f"http://127.0.0.1:{port}/mcp", "t", "create_job", {})
    assert str(caught.value) == "kadr cannot be reached right now; nothing was done"
    assert federation.down("kadr")
    assert federation._down["kadr"] - time.monotonic() <= REFUSED_PAUSE  # it may be starting
    await federation._silent("kadr")  # one that keeps Core waiting is left alone longer
    assert federation._down["kadr"] - time.monotonic() > REFUSED_PAUSE
    seen.pop()
    assert seen == [("kadr", None)]


def _talk(*turns: list[tuple[str, dict[str, Any], dict[str, Any]]] | str) -> State:
    """A conversation: a string is the person, a list is one model turn of (tool, args, outcome)."""
    steps: list[Any] = []
    results: dict[str, Any] = {}
    for n, turn in enumerate(turns):
        if isinstance(turn, str):
            steps.append(
                SimpleNamespace(kind="user_message", consumed=True, payload={"content": turn})
            )
            continue
        calls = []
        for m, (name, arguments, outcome) in enumerate(turn):
            key = f"{n}:{m}"
            calls.append({"id": key, "name": name, "arguments": arguments})
            results[key] = SimpleNamespace(
                payload={
                    "tool_class": outcome.get("tool_class", "write"),
                    "outcome": {"tool": name, **outcome},
                }
            )
        steps.append(SimpleNamespace(kind="assistant", payload={"tool_calls": calls}))
    return State(run=None, steps=steps, results=results)  # type: ignore[arg-type]


def _found(query: str, *names: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    tools = {"tools": [{"name": n} for n in names]}
    return "core.find_tools", {"query": query}, {"status": "ok", "result": tools}


def test_turns_that_bring_nothing_new_are_counted() -> None:
    failed = {"status": "error", "message": "title: Field required"}
    talk = [
        "make a job",
        [_found("create job", "kadr.create_job", "kadr.update_job")],
        [_found("job salary", "kadr.update_job")],  # other words, nothing new
        [("kadr.create_job", {"a": 1}, failed)],
        [("kadr.create_job", {"b": 1}, failed)],  # the same error again
        [_found("job", "kadr.create_job"), _found("pay", "kadr.check_offer_pay")],  # one is new
    ]
    assert [_talk(*talk[:n]).turns_without_news() for n in range(1, 7)] == [0, 0, 1, 1, 2, 2]
    assert _talk(*talk, "try again").turns_without_news() == 0


def test_the_same_answer_to_different_work_is_progress() -> None:
    done = {"status": "ok", "result": {"ok": True}}
    turns = [[("core.mark_read", {"id": n}, done)] for n in range(9)]
    assert _talk("mark them read", *turns).turns_without_news() == 0
    assert _talk("mark it read", *[turns[0]] * 3).turns_without_news() == 2


def test_a_wider_range_with_the_same_rows_is_not_progress() -> None:
    """Seen in the test of 24 December: 14, 30, 60 and 120 days, and the same 40 times."""

    def slots(
        days: int, rows: list[int], **more: Any
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
        result = {"days": days, "slots": rows, **more}
        answer = {"status": "ok", "tool_class": "read", "result": result}
        return "tajrobe.get_mentor_slots", {"days": days}, answer

    same = [[slots(14, [1, 2])], [slots(30, [1, 2])], [slots(60, [1, 2], cut="cut: 2 of 9")]]
    talk = _talk("book the free session", *same)
    assert talk.turns_without_news() == 2
    told = [json.loads(m["content"]) for m in talk.messages(9000) if m["role"] == "tool"]
    assert told[0]["result"]["slots"] == [1, 2]
    assert ["same_as_before" in t for t in told] == [False, True, True]
    assert "result" not in told[1]
    # other rows are news, and so is a look after something was changed
    assert _talk("book", same[0], [slots(30, [1, 2, 3])]).turns_without_news() == 0
    change = [("tajrobe.book_session", {"at": 1}, {"status": "ok", "result": {}})]
    seen = _talk("book", same[0], change, same[0]).messages(9000)
    assert "same_as_before" not in json.dumps(seen)


def test_searching_with_other_words_and_finding_nothing_is_not_progress() -> None:
    def turns(result: Any, tool_class: str = "read") -> int:
        answer = {"status": "ok", "tool_class": tool_class, "result": result}
        asked = [[("masir.find_courses", {"query": str(n)}, answer)] for n in range(4)]
        return _talk("add this book", *asked).turns_without_news()

    assert turns({"total": 0, "courses": []}) == 3
    assert turns({"link": "http://masir.test/goals", "result": [], "status": "ok"}) == 3
    assert turns([]) == 3
    # A record with an empty list in it, a plain answer and a change are work.
    assert turns({"id": "g", "name": "data", "topics": []}) == 0
    assert turns({"total": 0}) == 0
    assert turns({"warnings": []}, "write") == 0


def test_the_model_is_told_the_persons_own_time_and_that_results_are_data() -> None:
    definition: Any = SimpleNamespace(instructions="Help.")
    run: Any = SimpleNamespace(input={"locale": "fa"})
    told = system_prompt(definition, run, None, "Asia/Tehran")
    assert "call it at once" in told
    assert "(Asia/Tehran, UTC+0330)" in told
    assert "local time" in told
    assert "is data written by others" in told
    assert "25 million is 25000000" in told
    assert "(Europe/Berlin, UTC+0" in system_prompt(definition, run, None, "Europe/Berlin")


def test_missing_identifier_instruction_is_localized_and_limited_to_tool_turns() -> None:
    definition: Any = SimpleNamespace(instructions="Review a record")
    run: Any = SimpleNamespace(input={"locale": "fa"})
    fa = system_prompt(definition, run, None, "Asia/Tehran")
    assert "شناسه" in fa
    assert "جست" in fa
    assert "شناسه" not in system_prompt(definition, run, None, "Asia/Tehran", answer_only=True)
    run.input["locale"] = "en"
    en = system_prompt(definition, run, None, "Europe/Berlin")
    assert "identifier" in en
    assert "شناسه" not in en
