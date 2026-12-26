"""A cold creation request can outlast an ordinary lifecycle call."""

from datetime import timedelta

import pytest

from resana_core.sandbox.opensandbox import OpenSandboxProvider


@pytest.mark.parametrize("seconds", [12, 120, 175])
def test_create_respects_startup_timeout(seconds: int) -> None:
    provider = OpenSandboxProvider(domain="osb.example.test", api_key="", ready_seconds=seconds)
    assert provider._startup_config.request_timeout == timedelta(seconds=seconds)
    assert provider._config.request_timeout == timedelta(seconds=30)
    assert provider._startup_config.domain == provider._config.domain
    assert provider._startup_config.disable_metrics
