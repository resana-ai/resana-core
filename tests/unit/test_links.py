"""Every address Core writes into a page, a mail, a notice or an answer of the assistant is a page
that exists. Addresses of other sites are not looked at here."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from starlette.routing import Match, Mount

from resana_core.main import create_app
from resana_core.settings import Settings

SRC = Path(__file__).parents[2] / "src/resana_core"
FILLED = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{[^{}]*\}|\$\{[^}]*\}")
# an address in a template (href, action, a data- attribute) or in a line of code
TEMPLATE = re.compile(r"""(?:href|action|src|data-[\w-]*(?:url|href))=(["'])(/(?!/).*?)\1""")
CODE = re.compile(
    # A prefix in a path dispatch condition is not a navigation destination.
    r"""(?<!\.startswith\()"""
    r"""(?:public_url(?:\.rstrip\(['"]/['"]\))?\}|["'`])"""
    r"""(/(?:account|orgs|copilot|calendar|jobs|products|signin|signup|invitations|share|guide)"""
    r"""(?:[/?#][^"'`\s]*)?)["'`]"""
)


def _written() -> Iterator[tuple[str, str]]:
    for path in sorted(SRC.rglob("*")):
        if path.suffix in (".html", ".txt", ".xml") and "static" not in path.parts:
            for _, found in TEMPLATE.findall(path.read_text()):
                yield str(path.relative_to(SRC)), found
        elif path.suffix == ".py" and not path.name.startswith(
            ("routes_", "v1_", "scopes", "actions")
        ):
            for found in CODE.findall(path.read_text()):
                yield str(path.relative_to(SRC)), found


def _path(address: str) -> str:
    filled = FILLED.sub("x1", address)
    return re.split(r"[?#]", filled)[0].rstrip("/") or "/"


@pytest.fixture(scope="module")
def paths() -> tuple[object, ...]:
    return tuple(create_app(Settings(env="test")).routes)


def test_every_written_address_is_a_page(paths: tuple[object, ...]) -> None:
    def exists(path: str) -> bool:
        for route in paths:
            for method in ("GET", "POST"):
                scope = {"type": "http", "path": path, "method": method, "headers": []}
                if route.matches(scope)[0] is Match.FULL and not isinstance(route, Mount):  # type: ignore[attr-defined]
                    return True
                if isinstance(route, Mount) and path.startswith(route.path + "/"):
                    rest = SRC / "web/static" / path.removeprefix("/static/")
                    return route.path != "/static" or "x1" in path or rest.is_file()
        return False

    lost = sorted(
        {
            (p, where)
            for where, a in _written()
            # what is filled in at the end may be the query ("/signin{{ query }}")
            if not (exists(p := _path(a)) or (p.endswith("x1") and exists(p.removesuffix("x1"))))
        }
    )
    assert not lost, "\n".join(f"{p}  <- {where}" for p, where in lost)
