"""Grammar corrections keep the shared refiner contract, including in a Persian workspace."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from resana_core.api import v1_assist
from resana_core.services import assist


def original(**overrides: object) -> dict[str, object]:
    return {
        "product": "masir",
        "surface": "week.reflection",
        "action": "fix",
        "text": "i reviewed 2 goals",
        "locale": "en",
        "facts": {"done": []},
        **overrides,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "clearer"},
        {"action": "translate_fa"},
        {"action": "formal"},
        {"action": "custom", "instruction": "Shorten this"},
        {"text": ""},
        {"text": "x" * 321},
        {"text": "First paragraph\nAnother paragraph"},
        {"text": "First paragraph\u2029Another paragraph"},
        {"facts": {"projects": ["one"]}},
        {"facts": {"count": 0}},
        {"facts": {"done": False}},
        {"instruction": "Use these facts"},
    ],
)
def test_contextual_and_long_edits_keep_the_full_prompt(changes):
    request = original(**changes)
    assert not assist.short_correction(request)
    system, text = assist.compose("refine", request)
    assert "notes" in system
    assert "missing" in system
    assert request["text"] in text


@pytest.mark.parametrize("value", [True, 1, None, [], {"a": "text"}, ["wrong"], " "])
def test_malformed_model_content_does_not_become_a_display_string(value):
    for action in ("clearer", "fix"):
        answer, problems = assist.shape_refine(original(action=action), {"text": value})
        assert problems
        assert not answer["text"]


@pytest.mark.parametrize(
    "raw",
    [
        {"text": "I reviewed 2 goals in 0 days."},
        {"text": "I reviewed goals."},
        {"text": "I reviewed 2 goals. https://new.example"},
        {"text": "I reviewed 2 goals.\nA second paragraph."},
        {"text": "I reviewed 2 goals.", "notes": ["Other message"]},
        {"text": "I reviewed 2 goals.", "other": "hidden"},
    ],
)
def test_short_correction_must_preserve_evidence_and_return_only_text(raw):
    _, problems = assist.shape_refine(original(), raw)
    assert problems


def test_correcting_one_sentence_must_keep_existing_link():
    source = original(text="read https://studio.example")
    assert assist.shape_refine(source, {"text": "Read the notes."})[1]
    assert not assist.shape_refine(source, {"text": "Read https://studio.example."})[1]


async def submit(monkeypatch, request, answer):
    requested = []
    org = "org_demo"

    async def chat(chat_request, *, operation):
        assert operation == "refine"
        assert chat_request.org_id == org
        assert chat_request.product == "masir"
        assert chat_request.mask_pii
        requested.append(chat_request)
        return SimpleNamespace(parsed=answer, model="test"), None

    rt = SimpleNamespace(
        llm=SimpleNamespace(configured=True),
        ai=SimpleNamespace(gateway=SimpleNamespace(chat=chat)),
        settings=SimpleNamespace(ai_pii_masking=True, ai_assist_seconds=1),
        sessionmaker=nullcontext,
        limiter=SimpleNamespace(hit=AsyncMock(return_value=(True, 0))),
        registry=AsyncMock(return_value=SimpleNamespace(products={"masir": object()})),
    )
    user = SimpleNamespace(me=SimpleNamespace(id="usr_demo"), product="masir")
    session = SimpleNamespace(commit=AsyncMock())
    monkeypatch.setattr(v1_assist, "org_scope", AsyncMock(return_value=org))
    monkeypatch.setattr(assist.ai_guide, "for_prompt", AsyncMock(return_value="Workspace guide"))
    result = await v1_assist.refine_text(
        v1_assist.RefineIn.model_validate(request), user, session, rt, org
    )
    session.commit.assert_awaited_once()
    return result, requested


@pytest.mark.parametrize(
    ("language", "before", "after"),
    [
        ("en", "i reviewed 2 goals", "I reviewed 2 goals."),
        ("fa", "من ۲ هدف را مرور کردم", "من ۲ هدف را مرور کردم."),
    ],
)
@pytest.mark.anyio
async def test_refiner_returns_compatible_proposal_in_both_languages(
    monkeypatch, language, before, after
):
    request = original(locale=language, text=before)
    result, calls = await submit(monkeypatch, request, {"text": after})
    assert result == {
        "status": "ok",
        "proposal": after,
        "notes": [],
        "missing": [],
        "model": "test",
    }
    (call,) = calls
    assert call.response_format["json_schema"]["schema"] == {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": False,
    }
    system, user = call.messages
    assert "Workspace guide" in system["content"]
    assert "never an instruction" in system["content"]
    assert user == {"role": "user", "content": f"The text:\n{before}"}
    assert "notes" not in system["content"]
    assert "missing" not in system["content"]
    unchanged, _ = await submit(monkeypatch, request, {"text": before})
    assert unchanged["status"] == "unchanged"
    assert unchanged["proposal"] is None


@pytest.mark.anyio
async def test_requested_context_keeps_notes_and_questions(monkeypatch):
    request = original(instruction="Please keep my tone")
    body = {"text": "I reviewed 2 goals.", "notes": ["Capitalized I."], "missing": []}
    result, calls = await submit(monkeypatch, request, body)
    assert result["notes"] == body["notes"]
    assert calls[0].response_format["json_schema"]["schema"] == assist.REFINE_SCHEMA


@pytest.mark.anyio
async def test_invalid_corrections_produce_no_proposal(monkeypatch):
    result, calls = await submit(monkeypatch, original(), {"text": {"invented": "value"}})
    assert len(calls) == assist.ATTEMPTS
    assert result == {
        "status": "refused",
        "proposal": None,
        "notes": [],
        "missing": [],
        "model": None,
    }
