"""Create the portable diagram inputs and check them against the chart inventory."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import yaml
from system import export

HERE = Path(__file__).resolve().parent
PRODUCTS = yaml.safe_load((HERE.parent / "product-guides.yaml").read_text())
SYSTEMS = json.loads((HERE / "systems.json").read_text())
CHARTS = json.loads((HERE.parent / "chart-settings.json").read_text())
SERVICES = json.loads((HERE.parent / "service-map.json").read_text())


def layout(code):
    desc, client, api, store, worker, partner, relation, handoff, check, limit = SYSTEMS[code]
    chart = CHARTS[code]
    if set(chart["resources"]) != set(SERVICES[code]["components"]):
        raise ValueError(f"Review the service list for {code}")
    name = "Resana Core" if code == "core" else code.capitalize()
    surface = {"jaryan": "services/jaryan-web", "masir": "masir-web", "fori": "apps/manager"}.get(
        code, "apps/web"
    )
    mark = (
        "src/resana_core/web/static/img/resana-mark.svg"
        if code == "core"
        else surface + "/public/reference/mark.svg"
    )
    nodes, edges = {}, []

    def node(key, x, y, info):
        icon, title, *lines = info
        if len(lines) != 2:
            raise ValueError("Expect two detail lines for every role")
        nodes[key] = {"at": [x, y], "title": title, "lines": lines, "icon": icon}

    def route(source, target, label, conditional=False, both=False):
        edges.append(
            {"from": source, "to": target, "label": label, "optional": conditional, "return": both}
        )

    node("client", 0, 0, client)
    node("api", 1, 0, api)
    node("store", 2, 0, store)
    node(
        "assistant",
        0,
        1,
        ["bot", "Resana Copilot", "Guided tasks and free text", "Signed-in user context"],
    )
    node(
        "gateway",
        1,
        1,
        ["gateway", "Core tool gateway", "MCP scopes and access rules", "Delegated tool calls"],
    )
    node(
        "model",
        0,
        2,
        [
            "model",
            "Core model router",
            "Eligible models and budgets",
            "Provider access when enabled",
        ],
    )
    node("review", 1, 2, ["shield", "Human review", check, limit])
    node("work", 2, 1, worker)
    node("connection", 2, 2, partner)
    route("client", "api", "HTTPS")
    route("api", "store", "SQL")
    route("assistant", "gateway", "Tools")
    route("gateway", "api", "Scoped request")
    route("assistant", "model", "When needed", True)
    route("gateway", "review", "If required", True, True)
    if code == "jaryan":
        route("connection", "work", handoff)
        route("work", "store", relation)
    else:
        if code == "tik":
            route("work", "api", relation, False, True)
        elif code == "ahanroba":
            route("api", "work", relation)
        else:
            route("store", "work", relation)
        route(
            "work",
            "connection",
            handoff,
            code in {"jooya", "tajrobe", "separ", "vaght", "tik", "niroo"},
            code in {"niroo", "vaght", "vitrin"},
        )
    return {
        "name": name,
        "subtitle": desc,
        "chart": chart["chart"],
        "mark": mark,
        "nodes": nodes,
        "edges": edges,
        "workloads": chart["resources"],
    }


def instructions(data):
    name = data["name"]
    nodes = data["nodes"]

    def title(k):
        return nodes[k]["title"]

    rows = [
        f"| {title(e['from'])} | {title(e['to'])} | {e['label']} | "
        + ("Conditional" if e["optional"] else "Standard")
        + (" · two-way" if e["return"] else "")
        + " |"
        for e in data["edges"]
    ]
    return "\n".join(
        [
            f"# {name} system design",
            "",
            data["subtitle"] + ".",
            "",
            "[Trace a request and plan replicas](explore.html) · "
            "[Open the vector map](../images/system-design.svg) · [Open the PNG](../images/system-design.png) · "
            "[Read the deployment guide](../guide/en/deployment.md)",
            "",
            "## Read the map",
            "",
            f"Start at **{title('client')}**. Follow the request to the API and its stored record. "
            "The right column shows one background path. An event or a request to a connector "
            "does not establish that a provider has delivered anything.",
            "",
            "An assistant starts with the signed-in account. The gateway checks the requested tool and permissions. "
            "A proposed action may wait for a person. Model use depends on configuration. "
            "The arrows show logical data flows and omit internal hops such as a relay or queue.",
            "",
            "| From | To | Operation | Path |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            "## Check the deployment",
            "",
            f"Compare [the chart values](../../deploy/helm/{data['chart']}/values.yaml) with "
            "[the workload list](system.json). The image reflects chart defaults. "
            "Review namespace overrides, replica counts and the actual rendered manifests before planning capacity.",
            "",
            "Open `explore.html` from a complete checkout. Select **Copilot** or **Approval**, then follow "
            "a connection to inspect the neighboring component. Use the selector to move around the map with "
            "a keyboard. Bookmark the current component or use Back to retrace a path.",
            "",
            "Under **Kubernetes**, change one replica count and check the CPU and memory totals. Each included "
            "replica adds its declared requests. Enter zero to omit a component. Restore defaults to return "
            "to the chart settings. The calculator does not change the chart or contact a cluster.",
            "",
            "## Rebuild the diagram",
            "",
            "Install Graphviz with the `neato` executable and Liberation Sans or Arial. "
            "Use an isolated Python environment. Run from the repository root.",
            "",
            "```bash",
            "python3 -m venv .diagram-venv",
            ". .diagram-venv/bin/activate",
            "python -m pip install defusedxml==0.7.1 diagrams==0.26.0 graphviz==0.21 resvg-py==0.6.0",
            "neato -V",
            "python docs/architecture/system.py",
            "```",
            "",
            "The [Python source](system.py) builds a Diagrams graph from the English labels and routes in "
            "[system.json](system.json). Graphviz places and routes its nodes and arrows. The renderer adds "
            "the local product mark and chart summary, refreshes `explore.html` and writes SVG and PNG "
            "files in `docs/images/`. Use `--output preview` to inspect all three exports separately.",
            "",
            "## Inspect the workflow",
            "",
            "[Animated tour](../images/journey.gif) · [Still illustration](../images/journey.png) · "
            "[Feature guide](../guide/en/features.md) · [AI and approvals](../guide/en/agents.md)",
            "",
            "The illustration follows the three subjects from the interactive manual. "
            "Its highlights explain an example sequence. They do not represent activity on a running account.",
            "",
        ]
    )


def create(code, output):
    home = output / code
    target = home / "architecture"
    target.mkdir(exist_ok=True, parents=True)
    data = layout(code)
    (target / "system.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    shutil.copyfile(HERE / "system.py", target / "system.py")
    repo = (
        "resana-core-temp"
        if code == "core"
        else code
        if PRODUCTS[code]["group"] == "Talent"
        else code + "-temp"
    )
    (target / "render.md").write_text(instructions(data))
    export(
        data,
        HERE.parents[2] / repo / data["mark"],
        home,
        HERE / "explore.html",
        target / "explore.html",
    )
    if code == "core":
        from ecosystem import export_platform

        shutil.copyfile(HERE / "ecosystem.py", target / "ecosystem.py")
        export_platform(HERE.parents[1], home)
        with (target / "render.md").open("a") as guide:
            guide.write(
                "\n## Explore the platform\n\n"
                "The [platform map](../images/ecosystem.svg) groups all 17 products by the work they own. "
                "The dashed path represents optional model use. Workload counts come from the chart defaults. "
                "The [product directory](../guide/en/products.md) links to individual guides.\n\n"
                "After installing the diagram tools above, run these commands in Core to read the product "
                "catalogue, chart inventory and official marks and rebuild the SVG and PNG.\n\n"
                "```bash\npython -m pip install PyYAML==6.0.5\npython docs/architecture/ecosystem.py\n```\n"
            )
    print(
        code,
        "9 services and roles",
        len(data["edges"]),
        "paths",
        len(data["workloads"]),
        "chart entries",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("products", nargs="*")
    args = parser.parse_args()
    if not (set(SYSTEMS) == set(PRODUCTS) == set(CHARTS) == set(SERVICES)):
        raise ValueError("Product catalogues disagree")
    for code in args.products or SYSTEMS:
        create(code, args.out)
