"""The signs of the pages: the script that puts them before labels and buttons draws what the
templates draw, and what a manager reads in the change log and the workflows has words."""

import json
import re
from pathlib import Path

import pytest

from resana_core.agents.definitions import load_builtin
from resana_core.services.event_names import ACTIONS, action_label, tool_label

WEB = Path(__file__).parents[2] / "src/resana_core/web"


def test_the_script_draws_the_same_signs_as_the_templates() -> None:
    macros = (WEB / "templates/_macros.html").read_text()
    drawn = dict(re.findall(r"^ '([a-z]+)':'([^']+)'", macros, re.MULTILINE))
    script = (WEB / "static/signs.js").read_text()
    block = script.split("const ICONS = ", 1)[1].split(";\n  // </icons>", 1)[0]
    icons = json.loads(block)
    assert icons == {name: drawn[name] for name in icons}
    assert set(re.findall(r'/i, "([a-z]+)"\]', script)) == set(icons)


def test_every_recorded_action_has_words_in_both_languages() -> None:
    source = Path(WEB).parent
    recorded: set[str] = set()
    for path in source.rglob("*.py"):
        for call in re.findall(r"audit\.record\((.{0,400})", path.read_text(), re.DOTALL):
            recorded |= set(re.findall(r'"([a-z_]+(?:\.[a-z_]+)+)"', call.split("\n    )")[0]))
    assert {"member.invited", "org.created", "webhook.updated"} <= recorded
    unnamed = sorted(name for name in recorded if name not in ACTIONS and "." in name)
    assert not [name for name in unnamed if action_label(name, "fa").isascii()], unnamed


@pytest.mark.parametrize(
    ("action", "fa", "en"),
    [
        ("member.invited", "دعوت همکار", "Colleague invited"),
        ("agent.core.search_jobs", "کار دستیار: جست‌وجوی شغل‌ها", "Agent: Search jobs"),
        ("kadr.mcp.list_jobs", "ابزار: List jobs", "Tool: List jobs"),
        ("masir.ops.new_thing", "Masir ops new thing", "Masir ops new thing"),
    ],
)
def test_rows_of_the_change_log_are_words(action: str, fa: str, en: str) -> None:
    assert (action_label(action, "fa"), action_label(action, "en")) == (fa, en)


@pytest.mark.parametrize("agent", ["resana.hire_copilot", "resana.talent_copilot"])
def test_every_step_of_a_ready_workflow_has_words(agent: str) -> None:
    steps = {step.tool for play in load_builtin()[agent].playbooks for step in play.steps}
    assert steps
    assert not [name for name in sorted(steps) if tool_label(name, "fa").isascii()]
    for name in steps:
        caption = tool_label(name, "en")
        assert caption.strip()
        assert "_" not in caption
        assert caption != name
