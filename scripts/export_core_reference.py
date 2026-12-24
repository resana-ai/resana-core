"""Build Core's public documentation inputs using the same app and tools as the gateway."""

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from resana_core.main import create_app
from resana_core.mcp import actions
from resana_core.mcp.core_tools import CORE_TOOLS


def public_schema(value: Any, *, fields: bool = False) -> Any:
    """Omit private deployment details and supplied examples without deleting named input fields."""
    if isinstance(value, list):
        return [public_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    output = {}
    for key, child in value.items():
        if not fields and key in {"servers", "example", "examples", "x-examples", "$comment"}:
            continue
        if not fields and key == "default" and isinstance(child, str) and "://" in child:
            continue
        if (
            not fields
            and key in {"authorizationUrl", "tokenUrl", "refreshUrl"}
            and isinstance(child, str)
        ):
            child = urlsplit(child).path
        output[key] = public_schema(
            child,
            fields=not fields and key in {"properties", "schemas", "patternProperties", "$defs"},
        )
    return output


def export(directory: Path) -> None:
    specs = [tool.spec for tool in [*CORE_TOOLS, *actions.tools()]]
    tools = {
        spec.tool: {
            "class": spec.tool_class,
            "description": spec.description,
            "parameters": spec.input_schema,
        }
        for spec in specs
    }
    if len(tools) != len(specs) or any(spec.name != f"core.{spec.tool}" for spec in specs):
        raise ValueError("Unexpected Core tool registration")
    directory.mkdir(exist_ok=True, parents=True)
    for name, value in (("coretools", tools), ("core", create_app().openapi())):
        data = json.dumps(public_schema(value), ensure_ascii=False, indent=2)
        if re.search(r"sk-or-v1-|postgres(?:ql)?(?:\+\w+)?://|bearer [a-z0-9_-]{24}", data, re.I):
            raise ValueError("Unsafe public reference input")
        (directory / f"{name}.json").write_text(data + "\n", encoding="utf-8")
        print(name, len(value.get("paths", value)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    export(parser.parse_args().output)
