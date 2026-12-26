"""The example file names every variable and holds no value; the production files parse."""

import importlib.util
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("env_example", ROOT / "scripts/env_example.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_example_names_every_variable_and_no_value() -> None:
    written = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert written == _script().text(), "run scripts/env_example.py"
    assert not re.findall(r"^(?:# )?[A-Z][A-Z0-9_]+=.+$", written, re.M)


def test_production_compose_starts_every_role_with_named_images_and_no_default_secret() -> None:
    raw = (ROOT / "compose.coolify.production.yaml").read_text(encoding="utf-8")
    services = yaml.safe_load(raw)["services"]
    core = services["resana-core"]
    env = core["environment"]
    assert env["CORE_ENV"] == "production"
    # one process holds the API, the workers, the scheduler and the agents; migrations go first
    assert env["CORE_WORKERS_EMBEDDED"] == env["CORE_AGENTS_EMBEDDED"] == "true"
    assert core["command"] == ["resana-core migrate && exec resana-core serve --port 8080"]
    for name, service in services.items():
        assert service["healthcheck"], name
        assert service["restart"] == "unless-stopped", name
        assert "ports" not in service, name
        if "image" in service:
            assert re.search(r":\d+\.\d+\.\d+", service["image"]), name
    # a secret comes from outside: empty, required or generated, never a value of its own
    for key, value in re.findall(
        r"^\s+(\w*(?:SECRET|PASSWORD|TOKEN|API_KEY)\w*): (.*)$", raw, re.M
    ):
        assert re.fullmatch(r"\$\{\w+(?::-|:\?required)?\}", value), key
    known = set(
        re.findall(r"^(?:# )?([A-Z][A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), re.M)
    )
    assert not {k for k in env if k not in known and k != "CORE_MIGRATIONS_ROOT"}
