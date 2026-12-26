"""No generated or truncated legal propositions in the workplace-rights report."""

from typing import Any

import pytest

from resana_core.agents.definitions import load_builtin, render
from resana_core.agents.rights import answer


def test_ask_about_work_does_not_request_a_case_or_additional_tools() -> None:
    definition = load_builtin()["resana.talent_copilot"]
    task = definition.playbook("separ_rights")
    assert task
    assert task.summarize_only
    assert task.prompt
    assert task.inputs == ("question",)
    assert [step.tool for step in task.steps] == ["separ.ask_labor_law"]
    text = "حقوقم را کامل نمی‌دهند؛ چه حقی دارم؟ {title}"
    assert render(task.steps[0].arguments, {"question": text}) == {"question": text}
    assert "{question}" not in task.prompt


@pytest.mark.parametrize(
    "fact",
    [
        None,
        {},
        {"outcome": "error"},
        {"outcome": "answered", "approved_texts": []},
        {"outcome": "answered", "approved_texts": [{"text": "No source."}]},
        {
            "outcome": "answered",
            "approved_texts": [{"source": "A", "text": "ok"}],
            "cut": "partial",
        },
    ],
)
def test_incomplete_or_truncated_evidence_fails_closed(fact: Any) -> None:
    assert answer(fact, "Invented answer", "en") is None


def test_refusal_and_pending_states_do_not_disclose_generated_claims() -> None:
    made_up = "unapproved figure 71"
    fault = answer({"outcome": "refused"}, made_up, "fa")
    assert fault
    assert "وکیل کار" in fault
    assert made_up not in fault
    pending = answer({"outcome": "working"}, made_up, "en")
    assert pending
    assert "same question" in pending
    assert made_up not in pending


def test_model_can_order_but_not_change_or_drop_any_source() -> None:
    approved = [
        {"source": "Example-A", "text": "First approved text."},
        {"source": "Example-B", "text": "Second approved text."},
    ]
    reply = answer(
        {"outcome": "answered", "approved_texts": approved},
        "Example-B. unapproved figure 71",
        "en",
    )
    assert reply
    assert "71" not in reply
    assert reply.split("\n\n")[1:] == [
        "Example-B\nSecond approved text.",
        "Example-A\nFirst approved text.",
    ]
