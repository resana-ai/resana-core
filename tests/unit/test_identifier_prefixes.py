"""Fail at build time if a new persistence path will reject its own generated IDs."""

import ast
from pathlib import Path

from resana_core.kit.ids import PREFIXES


def test_every_literal_id_prefix_is_registered() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "resana_core"
    missing = []
    for source in root.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func, prefix = node.func, node.args[0]
            name = getattr(func, "id", None) or getattr(func, "attr", None)
            if (
                name == "new_id"
                and isinstance(prefix, ast.Constant)
                and prefix.value not in PREFIXES
            ):
                missing.append(f"{source.relative_to(root)}:{node.lineno} {prefix.value!r}")
    assert not missing, missing
