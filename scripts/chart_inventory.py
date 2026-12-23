"""Refresh public resource counts from each chart, without connecting to a cluster.

Run from a directory with the 18 sibling repositories.
    python resana-core-temp/scripts/chart_inventory.py . [--check]

Each product compares a temporary, read-only provider plan against Helm first.
Only the reviewed counts are published. No values, manifests, state or plans.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from product_guides import CONFIG, SCRIPTS, repo_name

VERSION = "1.35.0"


def preview(workspace: Path, product: str, engine: str) -> dict:
    repo = workspace / repo_name(product)
    chart = "resana-core" if product == "core" else product
    cmd = [sys.executable, "deploy/cloud/run.py", "preview", engine, "--kube-version", VERSION]
    raw = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=720, check=False)
    if raw.returncode:
        raise SystemExit(f"Run the {engine} preview in {repo.name} and resolve the error there.")
    result = json.loads(raw.stdout)
    kinds = result["kinds"]
    if (
        result["mode"] != "preview"
        or result["engine"] != engine
        or result["chart"] != chart
        or result["kube_version"] != VERSION
        or result["namespace"] != "resana"
        or not isinstance(kinds, dict)
        or not kinds.get("Deployment")
        or any(
            not re.fullmatch(r"[A-Z][A-Za-z0-9.-]{0,100}", key)
            or type(value) is not int
            or value < 1
            for key, value in kinds.items()
        )
        or type(result["total"]) is not int
        or result["total"] != sum(kinds.values())
    ):
        raise ValueError(f"Review the preview inventory for {product}")
    return {key: result[key] for key in ("chart", "kube_version", "kinds", "total")}


def collect(workspace: Path) -> dict:
    catalogue = {}
    for code in CONFIG:
        checked = preview(workspace, code, "tofu")
        if checked != preview(workspace, code, "terraform"):
            raise ValueError(f"Resource counts differ for {code}")
        catalogue[checked["chart"]] = checked
        print(code, checked["total"], flush=True)
    return catalogue


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workspace", type=Path)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    destination = SCRIPTS / "chart-inventory.json"
    records = collect(args.workspace.resolve())
    body = json.dumps(records, sort_keys=True, indent=2) + "\n"
    if args.check:
        if destination.read_text() != body:
            raise SystemExit(
                "Resource counts changed. Refresh the preview inventory and the guides."
            )
    else:
        destination.write_text(body)
    print(len(records), "charts", sum(item["total"] for item in records.values()), "objects")
