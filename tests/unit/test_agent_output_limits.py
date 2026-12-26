"""Per-turn output limits keep private model tuning inside the per-call ceiling."""

import pytest
from pydantic import ValidationError

from resana_core.ai.config import AiLayerSettings


def test_turn_limits_keep_defaults_and_allow_a_longer_first_read() -> None:
    default = AiLayerSettings()
    assert default.agent_turn_limit(report=False, lookup=True) == 2048
    assert default.agent_turn_limit(report=True, lookup=False) == 1536
    configured = AiLayerSettings(agents_lookup_max_output_tokens=4096)
    assert configured.agent_turn_limit(report=False, lookup=True) == 4096
    assert configured.agent_turn_limit(report=False, lookup=False) == 8192
    assert configured.agent_turn_limit(report=True, lookup=True) == 1536


def test_explicit_turn_limits_cannot_exceed_the_model_call_ceiling() -> None:
    configured = AiLayerSettings(
        agents_max_output_tokens=1100,
        agents_lookup_max_output_tokens=4096,
        agents_report_max_output_tokens=8192,
    )
    for report in [False, True]:
        for lookup in [False, True]:
            assert configured.agent_turn_limit(report=report, lookup=lookup) == 1100
    with pytest.raises(ValidationError):
        AiLayerSettings(agents_lookup_max_output_tokens=0)
