"""A Persian request should surface its tool on the first turn of a large catalogue."""

import pytest

from resana_core.agents import toolbox
from resana_core.mcp.gateway import ToolSpec


def _tool(name: str) -> ToolSpec:
    product, tool = name.split(".", 1)
    return ToolSpec(
        name=name,
        product=product,
        tool=tool,
        description="",
        input_schema={},
        annotations={},
        tool_class="read",
    )


@pytest.mark.parametrize(
    ("question", "action"),
    [
        ("در تجربه اين پرسش را بفرست", "tajrobe.ask_question"),
        ("برای مربی‌ام سؤال دارم", "tajrobe.ask_question"),
        ("سوالم را از مربی بپرس", "tajrobe.ask_question"),
        ("دستمزدم عقب افتاده", "separ.ask_labor_law"),
        ("حقوقم را کامل نمی‌دهند، چه حقی دارم؟", "separ.ask_labor_law"),
        ("قانون کار درباره قرارداد موقت چه می‌گوید؟", "separ.ask_labor_law"),
        ("وقت خالی منتور را نشان بده", "tajrobe.get_mentor_slots"),
        ("جستجوی سوابقم در ویترین", "vitrin.search_records"),
    ],
)
def test_career_tool_visible_on_first_turn(question: str, action: str) -> None:
    target = _tool(action)
    specs = [_tool(toolbox.FINDER), *[_tool(f"other.item_{i}") for i in range(45)], target]
    result = toolbox.choose(specs, said=question, used=[], found=[])
    assert target in result
    assert len(result) < toolbox.SHOWN


def test_same_product_does_not_outrank_relevant_tools() -> None:
    tools = [_tool("separ.create_case"), _tool("separ.ask_labor_law"), _tool("separ.find_lawyers")]
    assert toolbox.rank(tools, "در سپر برای دستمزد عقب‌افتاده چه حقی دارم؟")[0] == tools[1]
    assert toolbox.rank(tools, "در سپر یک پرونده بساز")[0] == tools[0]


@pytest.mark.parametrize(
    "message",
    ["Which mentoring sessions do I have?", "جلسات منتوری من را نشان بده"],
)
def test_a_person_can_list_their_own_mentor_sessions_without_a_tool_name(message: str) -> None:
    tools = [
        _tool(toolbox.FINDER),
        *[_tool(f"other.session_{n}") for n in range(45)],
        _tool("tajrobe.list_my_sessions"),
    ]
    shown = toolbox.choose(tools, said=message, used=[], found=[])
    assert shown[0].name == "tajrobe.list_my_sessions"
    assert "tajrobe.list_my_sessions" in toolbox.career_hint(shown, message, str)
    assert not toolbox.career_hint(shown[:-1], "cancel this mentoring session", str)
