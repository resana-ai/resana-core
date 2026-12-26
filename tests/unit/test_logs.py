import json
import subprocess
import sys

# Its own process: the log setup holds for a whole process and is kept after the first use.
FAILS = """
import structlog
from resana_core.kit.telemetry import setup_logging

setup_logging("core")


def call(client_secret: str) -> None:
    raise ValueError("refused")


try:
    call("sk-" + "9" * 12)
except ValueError:
    structlog.get_logger().exception("call.failed")
"""


def test_an_error_log_holds_the_traceback_but_no_value_of_a_variable() -> None:
    run = [sys.executable, "-c", FAILS]
    out = subprocess.run(run, capture_output=True, text=True, check=True)  # noqa: S603
    line = json.loads(out.stdout)
    assert line["event"] == "call.failed"
    assert [f["name"] for f in line["exception"][0]["frames"]][-1] == "call"
    assert "sk-999999999999" not in out.stdout
