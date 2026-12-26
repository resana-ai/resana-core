"""What the assistant may do with jobs from posts: reading and saving one runs alone only when the
person let it act within limits; opening a channel to everybody asks in every mode."""

import pytest

from resana_core.agents.policy import AUTONOMY_MODES, decide
from resana_core.mcp.actions import ACTIONS
from resana_core.services.job_channels import hidden

CLASSES = {a.name: a.tool_class for a in ACTIONS}


@pytest.mark.parametrize("name", ["read_job_link", "save_imported_job"])
def test_own_jobs_run_alone_only_within_limits(name: str) -> None:
    got = {m: decide(CLASSES[name], m, caps={}, used_today=0).decision for m in AUTONOMY_MODES}
    assert got == {
        "observe": "deny",
        "suggest": "approval",
        "act_with_approval": "approval",
        "autonomous_within_limits": "allow",
    }


@pytest.mark.parametrize("name", ["connect_job_channel", "stop_job_channel"])
def test_a_channel_always_asks(name: str) -> None:
    for mode in AUTONOMY_MODES:
        assert decide(CLASSES[name], mode, caps={}, used_today=0).decision in ("approval", "deny")


def test_ways_to_reach_a_person_are_taken_out() -> None:
    said = hidden(
        "حقوق ۴۵٬۰۰۰٬۰۰۰ تومان\nتماس: ۰۹۱۲ ۱۲۳ ۴۵۶۷ یا 021-88776655، @negar_hr\n"
        "a.b@negar.example https://t.me/negar_hr +98 912 123 4567"
    )
    assert "۴۵٬۰۰۰٬۰۰۰" in said
    for way in ("۴۵۶۷", "88776655", "negar", "t.me", "4567"):
        assert way not in said
