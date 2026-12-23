"""Publish a narrow, reproducible projection of the application charts for the manuals.

Only chart structure and public sizing settings are exported. Credentials, hostnames,
environment values and delivery configuration are deliberately excluded.
"""

import argparse
import json
import re
import shlex
from pathlib import Path

import yaml
from product_guides import CONFIG, SCRIPTS, repo_name

SECTIONS = {
    "image",
    "host",
    "hosts",
    "gateway",
    "config",
    "secrets",
    "existingSecret",
    "migrations",
    "cronJobs",
    "networkPolicy",
    "serviceMonitor",
    "postgres",
    "observability",
    "metrics",
}


def projection(workspace: Path, code: str, components: list[str]) -> dict:
    chart_name = "resana-core" if code == "core" else code
    location = workspace / repo_name(code) / "deploy/helm" / chart_name
    chart = yaml.safe_load((location / "Chart.yaml").read_text())
    values = yaml.safe_load((location / "values.yaml").read_text())
    if chart["name"] != chart_name:
        raise ValueError(f"Invalid name in {location}")
    grouped = "components" in values
    source = values["components"] if grouped else {key: values[key] for key in components}
    if set(components) != set(source):
        raise ValueError(f"Update component notes for {code} in service-map.json")
    sizes = {}
    autoscaling = values.get("autoscaling") or {}
    for key, config in source.items():
        requests = (config.get("resources") or {}).get("requests") or {}
        scale = config.get("autoscaling", autoscaling.get(key)) or {}
        event_scale = config.get("keda") or {}
        if event_scale.get("enabled") and scale.get("enabled"):
            raise ValueError(f"Choose one autoscaler for {code}/{key}")
        controller = (
            "KEDA" if event_scale.get("enabled") else "HPA" if scale.get("enabled") else None
        )
        limits = event_scale if controller == "KEDA" else scale
        sizes[key] = {
            "key": ("components." if grouped else "") + key,
            "enabled": bool(config.get("enabled", True)),
            "replicas": config.get("replicas", config.get("replicaCount")),
            "cpu": requests.get("cpu"),
            "memory": requests.get("memory"),
            "scaling": controller is not None,
            "controller": controller,
            "minimum": limits.get("minReplicas") if controller else None,
            "maximum": limits.get("maxReplicas") if controller else None,
        }
        if (code, key) == ("tajrobe", "worker") and requests:
            # The worker template repeats the same container request for each process.
            template = (location / "templates/deployment-worker.yaml").read_text()
            loop = re.search(r"range [^{}]+? := dict ([^{}]+?)\s*}}", template)
            if loop is None or "toYaml $.Values.worker.resources" not in template:
                raise ValueError("Review the Tajrobe worker pod against the rendered manifests")
            fields = shlex.split(loop[1])
            containers = sorted(fields[::2])
            if not containers or len(fields) % 2 or len(containers) != len(set(containers)):
                raise ValueError("Unexpected process list in Tajrobe's worker")
            sizes[key]["containers"] = containers
            for unit, suffix in (("cpu", "m"), ("memory", "Mi")):
                value = str(requests[unit])
                if not re.fullmatch(r"[0-9]+" + suffix, value):
                    raise ValueError(f"Review Tajrobe worker {unit} units")
                sizes[key][unit] = f"{int(value.removesuffix(suffix)) * len(containers)}{suffix}"
    deps = chart.get("dependencies") or []
    return {
        "chart": chart_name,
        "local": bool(deps) and all(dep["repository"].startswith("file://") for dep in deps),
        "values": [key for key in values if key in SECTIONS],
        "resources": sizes,
    }


def build(workspace: Path, check: bool) -> None:
    notes = json.loads((SCRIPTS / "service-map.json").read_text())
    data = {c: projection(workspace, c, notes[c]["components"]) for c in CONFIG}
    path = SCRIPTS / "chart-settings.json"
    body = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if check:
        if path.read_text() != body:
            raise SystemExit("Chart settings changed. Regenerate the manuals before publishing.")
    else:
        path.write_text(body)
    print(len(data), "charts", sum(len(r["resources"]) for r in data.values()), "components")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("workspace", type=Path)
    args.add_argument("--check", action="store_true")
    opts = args.parse_args()
    build(opts.workspace.resolve(), opts.check)
