"""Look up existing personal records without suggesting a write instead."""

import pytest

from resana_core.agents import toolbox
from resana_core.mcp.gateway import ToolSpec


def _tool(name: str) -> ToolSpec:
    product, command = name.split(".")
    return ToolSpec(
        name=name,
        product=product,
        tool=command,
        description="",
        input_schema={},
        annotations={},
        tool_class="read",
    )


@pytest.mark.parametrize(
    ("message", "wanted"),
    [
        ("Find my Tajrobe session by booking code Q-000", "tajrobe.search_records"),
        ("کد رزرو جلسهٔ منتورم را در تجربه پیدا کن", "tajrobe.search_records"),
        ("در جریان چه شغلی ذخیره کرده‌ام؟", "jaryan.list_saved_jobs"),
        ("Show my saved jobs in Jaryan", "jaryan.list_saved_jobs"),
    ],
)
def test_rank_existing(message: str, wanted: str) -> None:
    tools = [
        _tool("tajrobe.book_session"),
        _tool("tajrobe.list_my_sessions"),
        _tool("jaryan.save_job"),
        _tool("jaryan.list_saved_jobs"),
        _tool("tajrobe.search_records"),
    ]
    listed = toolbox.choose(tools, said=message, used=[], found=[])
    assert listed[0].name == wanted
    hint = toolbox.career_hint(listed, message, str)
    assert wanted in hint
    assert "Q-000" not in hint
    assert "tajrobe.book_session" not in hint
    assert "jaryan.save_job" not in hint
    assert not toolbox.career_hint([tools[0]], message, str)


def test_a_booking_code_is_not_a_request_to_book() -> None:
    shown = [_tool("tajrobe.search_records"), _tool("tajrobe.book_session")]
    instructions = toolbox.career_hint(shown, "Find my Tajrobe session by booking code", str)
    assert "booking_only=true" in instructions
    assert "exact_session_id" in instructions
    assert "tajrobe.book_session" not in instructions
    assert not toolbox.career_hint(shown, "Look up my invitation code", str)


@pytest.mark.parametrize(
    "message",
    ["این شغل را در جریان ذخیره کن", "Save the Jaryan job", "Remove my saved job in Jaryan"],
)
def test_a_save_or_removal_is_not_a_request_for_a_list(message: str) -> None:
    shown = [_tool("jaryan.list_saved_jobs")]
    assert not toolbox.career_hint(shown, message, str)


@pytest.mark.parametrize(
    ("message", "name"),
    [
        (
            "در مسیر چه کتاب‌هایی در کتابخانهٔ خودم دارم و هر کدام را چند درصد خوانده‌ام؟",
            "masir.list_my_library",
        ),
        ("Show my own Masir library with progress", "masir.list_my_library"),
        ("جویا چه فرصت‌های شغلی برای من پیدا کرده است؟", "jooya.list_jooya_opportunities"),
        ("What jobs has Jooya found for me?", "jooya.list_jooya_opportunities"),
        ("How many applications has Jooya sent for me?", "jooya.list_jooya_applications"),
        ("جویا چند درخواست برای من فرستاده است؟", "jooya.list_jooya_applications"),
    ],
)
def test_read_only_match_from_a_large_product_catalogue(message: str, name: str) -> None:
    visible = [
        _tool(toolbox.FINDER),
        *[_tool(f"product.other_{n}") for n in range(45)],
        _tool(name),
    ]
    selected = toolbox.choose(visible, said=message, used=[], found=[])
    assert selected[0].name == name
    hint = toolbox.career_hint(selected, message, str)
    assert name in hint
    assert message not in hint
    if name.startswith("masir."):
        assert "progress_only" in hint
    assert not toolbox.career_hint([visible[0]], message, str)


@pytest.mark.parametrize(
    "message",
    [
        "Delete my Masir library",
        "Read my private notes from my library in Masir",
        "Add this book to my Masir library",
        "این کتاب را به کتابخانهٔ مسیر اضافه کن",
        "Dismiss this Jooya opportunity",
        "فرصت شغلی من را در جویا رد کن",
        "Pause Jooya applications",
        "در جویا یک قانون برای فرصت‌های شغلی بساز",
    ],
)
def test_personal_read_does_not_override_a_different_request(message: str) -> None:
    specs = [
        _tool("masir.list_my_library"),
        _tool("jooya.list_jooya_opportunities"),
        _tool("jooya.list_jooya_applications"),
    ]
    assert not toolbox.career_hint(specs, message, str)


@pytest.mark.parametrize(
    ("question", "target"),
    [
        ("How many applications has Jooya sent for me so far?", "jooya.list_jooya_applications"),
        ("جویا چند درخواست برای من فرستاده است؟", "jooya.list_jooya_applications"),
        ("List my Jooya opportunities", "jooya.list_jooya_opportunities"),
        ("جویا چه فرصت‌های شغلی برای من پیدا کرده است؟", "jooya.list_jooya_opportunities"),
    ],
)
def test_personal_lookup_does_not_need_a_parallel_status_check(question: str, target: str) -> None:
    status = _tool("jooya.get_jooya_status")
    hint = toolbox.career_hint([status, _tool(target)], question, str)
    assert target in hint
    assert status.name not in hint
    assert "one call" in hint
    assert "status check" in hint
    assert not toolbox.career_hint([status], question, str)
