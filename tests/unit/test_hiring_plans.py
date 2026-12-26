from pathlib import Path

import pytest
import yaml

from resana_core.errors import ProblemError
from resana_core.services.hiring_plans import ROUTES, placements, proposed_steps


def test_plan_schema_matches_product_stages() -> None:
    source = Path(__file__).parents[2] / "prompts" / "hiring_plan.yaml"
    props = yaml.safe_load(source.read_text())["output_schema"]["properties"]
    choices = props["steps"]["items"]["properties"]["placement"]["enum"]
    assert set(choices) == set(placements(set(ROUTES)))
    assert placements(set()) == ["core.in_review", "core.interview", "core.offer", "core.hired"]


def test_proposal_keeps_initial_human_check_and_orders_by_stage() -> None:
    submitted = {
        "review_title": " Review portfolio ",
        "steps": [
            {"placement": "pazira.hired", "rule": "optional", "title": "Day one"},
            {"placement": "vaght.interview", "rule": "required", "title": "Schedule"},
        ],
    }
    result = proposed_steps(submitted, {"pazira", "vaght"})
    assert result[0] == {
        "product": "core",
        "phase": "in_review",
        "rule": "required",
        "title": "Review portfolio",
    }
    assert [s["product"] for s in result] == ["core", "vaght", "pazira"]


@pytest.mark.parametrize(
    ("placement", "title"),
    [
        ("vaght.interview", "Not installed"),
        ("pazira.offer", "Wrong stage"),
        ("core.interview", " "),
        ("core.hired", "A\nB"),
        ("other.hired", "Unknown"),
    ],
)
def test_reject_invalid_proposal(placement: str, title: str) -> None:
    with pytest.raises(ProblemError):
        proposed_steps(
            {
                "review_title": "Read",
                "steps": [{"placement": placement, "title": title, "rule": "required"}],
            },
            {"pazira"},
        )
