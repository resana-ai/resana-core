"""What an in-page answer may say: only numbers, labels and links that were given."""

from types import SimpleNamespace

from resana_core.api.v1_assist import panel_steps
from resana_core.services import assist

PAGE = {
    "product": "kadr",
    "product_name": "Kadr",
    "surface": "pipeline",
    "task": "summarize",
    "locale": "en",
    "title": "Pipeline",
    "context": {"open_roles": 4, "reply_rate": 0.42, "stalled": ["a", "b"], "salary": "۱۲۰٬۰۰۰"},
}


def answer(**changes: object) -> dict[str, object]:
    return {"headline": "4 roles are open", "points": [], "actions": [], **changes}


def refine(text: str, new: str, **more: object) -> list[str]:
    request = {"text": text, "action": "clearer", **more}
    return assist.shape_refine(request, {"text": new, "notes": [], "missing": []})[1]


def test_numbers_on_the_page_pass_in_any_script_and_form() -> None:
    for headline in ("4 roles", "۴ نقش", "42% replied", "2 stalled", "pay is 120000"):
        assert assist.shape_assist(PAGE, answer(headline=headline))[1] == []


def test_an_invented_number_is_dropped_or_sent_back() -> None:
    assert assist.shape_assist(PAGE, answer(headline="9 roles are open"))[1]
    points = [{"text": "4 roles", "tone": "good"}, {"text": "7 replies", "tone": "good"}]
    body, problems = assist.shape_assist(PAGE, answer(points=points))
    assert [p["text"] for p in body["points"]] == ["4 roles"]
    assert problems == []


def test_a_label_must_be_one_of_those_offered() -> None:
    request = {**PAGE, "task": "classify", "labels": [{"value": "good"}, {"value": "bad"}]}
    assert assist.shape_assist(request, answer(label="great"))[0]["label"] is None
    assert assist.shape_assist(request, answer(label="good"))[0]["label"]["value"] == "good"


def test_every_item_comes_back_once_and_in_order() -> None:
    request = {
        "labels": [{"value": "question"}, {"value": "thanks"}],
        "items": [{"id": "a", "text": "When?"}, {"id": "b", "text": "Thanks"}],
    }
    raw = {"items": [{"n": 2, "label": "thanks", "confidence": 3}, {"n": 9, "label": "question"}]}
    body, problems = assist.shape_classify(request, raw)
    assert [i["id"] for i in body["items"]] == ["a", "b"]
    assert body["items"][0]["label"] is None
    assert body["items"][1]["confidence"] == 1.0
    assert problems


def test_a_refined_text_adds_no_number_or_link() -> None:
    assert refine("I led a team", "I led a team well") == []
    assert refine("I led a team", "I led a team of 12")
    assert refine("I led a team", "I led a team of 12", facts={"team": 12}) == []
    assert refine("See my page", "See https://example.org")
    assert refine("See https://example.org/a.", "Look at https://example.org/a") == []
    assert refine("text", "")


def test_without_a_model_the_page_is_summed_up_plainly() -> None:
    body = assist.rules_assist(PAGE)
    assert body["headline"] == "Pipeline"
    assert {"text": "Open roles: 4", "tone": "neutral"} in body["points"]


def test_malformed_answers_do_not_break_the_check() -> None:
    for raw in ({}, {"points": "x", "actions": 3}, {"points": [None], "headline": None}):
        assert assist.shape_assist(PAGE, raw)[1]
    assert assist.shape_refine({"text": "a"}, {"text": None, "notes": "x"})[1]


def test_panel_steps_show_the_latest_result_of_each_call() -> None:
    call = {"id": "1:0", "name": "tik.list", "arguments": {"q": "x"}}
    steps = [
        SimpleNamespace(kind="user_message", payload={"content": "hi"}),
        SimpleNamespace(kind="assistant", payload={"content": "Look", "tool_calls": [call]}),
        SimpleNamespace(kind="tool_result", payload={"call_id": "1:0", "status": "pending"}),
        SimpleNamespace(kind="tool_result", payload={"call_id": "1:0", "status": "ok"}),
    ]
    rows = panel_steps(steps)
    assert [(r["tool"], r["status"], r["thought"]) for r in rows] == [("tik.list", "ok", "Look")]
