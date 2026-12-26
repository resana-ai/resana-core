"""Which tools a model is shown when the products offer hundreds of them."""

import pytest

from resana_core.agents import toolbox
from resana_core.mcp.gateway import ToolSpec


def spec(name: str, description: str, tool_class: str = "write") -> ToolSpec:
    product, _, tool = name.partition(".")
    return ToolSpec(name, product, tool, description, {"type": "object"}, {}, tool_class)


MANY = [
    spec("core.find_tools", "Search all tools", "read"),
    spec("core.whoami", "Who you act for", "read"),
    spec("vaght.cancel_booking", "Cancel a booked interview and tell the guest", "outward"),
    spec("vaght.list_bookings", "Booked interviews in a period", "read"),
    spec("kadr.reject_application", "Reject an application", "outward"),
    spec("vitrin.export_resume", "Export a resume as PDF or Word"),
    spec("vitrin.create_resume", "Create a resume from the person's facts"),
    *(spec(f"fori.setting_{n}", f"Change branch option number {n}") for n in range(200)),
]


def names(specs: list[ToolSpec]) -> list[str]:
    return [s.name for s in specs]


def test_few_tools_are_all_shown() -> None:
    few = MANY[:7]
    assert toolbox.choose(few, said="", used=[], found=[]) == few
    assert toolbox.note(few, few) == ""


def test_no_tool_is_hidden_from_an_agent_without_the_finder() -> None:
    rest = [s for s in MANY if s.name != toolbox.FINDER]
    assert toolbox.choose(rest, said="cancel the interview", used=[], found=[]) == rest


@pytest.mark.parametrize(
    ("said", "tool"),
    [
        ("Please cancel tomorrow's interview", "vaght.cancel_booking"),
        ("مصاحبهٔ فردا را لغو کن", "vaght.cancel_booking"),
        ("رزومه‌ام را به صورت PDF خروجی بگیر", "vitrin.export_resume"),
        ("این متقاضی را رد کن", "kadr.reject_application"),
        ("یک رزومه جدید بساز", "vitrin.create_resume"),
    ],
)
def test_the_words_of_the_person_bring_the_tool(said: str, tool: str) -> None:
    shown = toolbox.choose(MANY, said=said, used=[], found=[])
    assert tool in names(shown)
    assert len(shown) <= toolbox.SHOWN
    assert names(toolbox.rank(MANY, said))[0] == tool


def test_used_and_found_tools_stay_in_view() -> None:
    shown = names(
        toolbox.choose(MANY, said="thanks", used=["fori.setting_7"], found=["fori.setting_150"])
    )
    assert {"fori.setting_7", "fori.setting_150", toolbox.FINDER} <= set(shown)
    assert "fori.setting_8" not in shown


def test_the_order_does_not_change_between_turns() -> None:
    first = names(toolbox.choose(MANY, said="cancel resume", used=[], found=[]))
    again = names(toolbox.choose(MANY, said="resume cancel", used=["core.whoami"], found=[]))
    assert first == again


def test_found_names_come_only_from_successful_searches() -> None:
    ok = {"tool": toolbox.FINDER, "status": "ok", "result": {"tools": [{"name": "a.b"}]}}
    newer = {"tool": toolbox.FINDER, "status": "ok", "result": {"tools": [{"name": "c.d"}]}}
    other = {"tool": "kadr.list_jobs", "status": "ok", "result": {"tools": [{"name": "x.y"}]}}
    cut = {"tool": toolbox.FINDER, "status": "ok", "result": {"truncated": "{"}}
    assert toolbox.found_in([ok, other, cut, newer]) == ["c.d", "a.b"]


def test_the_note_says_how_to_look_for_the_rest() -> None:
    shown = toolbox.choose(MANY, said="cancel", used=[], found=[])
    text = toolbox.note(shown, MANY)
    assert toolbox.FINDER in text
    assert "fori 200" in text


def test_two_letter_words_do_not_match_the_start_of_others() -> None:
    assert "reject" not in toolbox.words("ردیف اول")
    assert "reject" in toolbox.words("رد کن")
