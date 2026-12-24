"""Render the integrated platform map. Run in the Core checkout with system.py."""

from __future__ import annotations

import argparse
import json
import tempfile
from html import escape
from pathlib import Path

import resvg_py
import yaml
from defusedxml import ElementTree
from diagrams import Edge, Node
from system import ServiceMap, icon, logo, text

FAMILY = {
    "Hire": "From an opening to a first week",
    "Shared": "Evidence for both sides of a hire",
    "Talent": "A personal path through the job market",
}
PRODUCT = {
    "kadr": "Applicant tracking",
    "niroo": "Hiring plans and costs",
    "fori": "Shift hiring",
    "ahanroba": "Talent sourcing",
    "moaref": "Employee referrals",
    "pazira": "Onboarding",
    "vaght": "Scheduling",
    "shafaf": "Pay and company research",
    "tik": "Consented checks",
    "tavan": "Skills assessments",
    "sohbat": "Structured interviews",
    "jaryan": "Job discovery",
    "vitrin": "Résumés and portfolios",
    "separ": "Contract and offer review",
    "jooya": "Application drafts",
    "masir": "Career planning",
    "tajrobe": "Mentoring",
}
PLATFORM = {
    "client": (
        "users",
        "Workspace",
        "Signed-in members and candidates",
        "Copilot or a product screen",
    ),
    "core": (
        "gateway",
        "Resana Core",
        "Identity, consent and tool access",
        "Approvals, events and audit history",
    ),
    "model": (
        "model",
        "Model router",
        "Eligible models and budgets",
        "Optional inference for a task",
    ),
}
COLUMNS = (268, 768, 1268)
ROOT = Path(__file__).resolve().parents[2]


def geometry():
    """Diagrams emits six named boundaries and the five platform paths."""
    with tempfile.TemporaryDirectory() as tmp:
        prefix = str(Path(tmp) / "platform")
        with ServiceMap(
            "",
            filename=prefix,
            show=False,
            outformat="svg",
            graph_attr={
                "notranslate": "true",
                "pad": "0",
                "margin": "0",
                "splines": "line",
                "outputorder": "edgesfirst",
            },
            node_attr={
                "fixedsize": "true",
                "shape": "box",
                "style": "filled,rounded",
                "margin": "0",
                "color": "#454a51",
                "fillcolor": "#121416",
                "penwidth": "1.5",
            },
            edge_attr={"color": "#ebedef", "penwidth": "2", "arrowsize": "1.15"},
        ) as graph:
            services = {}
            for col, name in enumerate(PLATFORM):
                services[name] = Node(
                    "",
                    nodeid=name,
                    width=str(404 / 72),
                    height=str(128 / 72),
                    pos=f"{COLUMNS[col]},-184!",
                    pin="true",
                    color="#e2e5e9" if name == "core" else "#454a51",
                    fillcolor="#202326" if name == "core" else "#121416",
                )
            for col, family in enumerate(FAMILY):
                services[family] = Node(
                    "",
                    nodeid=family,
                    width=str(448 / 72),
                    height=str(96 / 72),
                    pos=f"{COLUMNS[col]},-381!",
                    pin="true",
                )
            graph.connect(services["client"], services["core"], Edge(forward=True))
            graph.connect(
                services["core"],
                services["model"],
                Edge(forward=True, reverse=True, style="dashed"),
            )
            for family in FAMILY:
                graph.connect(services["core"], services[family], Edge(forward=True, reverse=True))
        xml = ElementTree.parse(prefix + ".svg")
        parts = {}
        for elem in xml.iter():
            elem.tag = elem.tag.split("}")[-1]
        for group in xml.findall(".//g"):
            if group.get("class") not in {"node", "edge"}:
                continue
            parts[group.findtext("title")] = "".join(
                ElementTree.tostring(item, encoding="unicode")
                for item in group.iter()
                if item.tag in {"path", "polygon", "rect", "polyline"}
            )
        if len(parts) != 11 or not all(parts.values()):
            raise ValueError("Check the platform geometry")
        return parts


def render(root: Path) -> str:
    scripts = root / "scripts"
    charts = json.loads((scripts / "chart-settings.json").read_text())
    names = yaml.safe_load((scripts / "product-guides.yaml").read_text())
    if set(charts) != set(names) or set(charts) != (set(PRODUCT) | {"core"}):
        raise ValueError("Update the platform map for the product list")
    assets = root / "src/resana_core/web/static/img"
    graph = geometry()
    rows = [
        '<svg xmlns="http://www.w3.org/2000/svg" lang="en" width="1536" height="1024" '
        'viewBox="0 0 1536 1024" role="img" aria-labelledby="caption details">',
        '<title id="caption">Resana Core and the 17 connected products</title>',
        '<desc id="details">A signed-in person can ask Core for a permitted action. The optional model '
        "route is dashed. Hire, Shared and Talent services keep their own records.</desc>",
        "<style>.product:is(:hover,:focus) rect{fill:#202327}.product:focus{outline:none}.product:focus rect{stroke:#ddd}</style>",
        '<rect width="100%" height="100%" fill="#090a0b"/>',
        '<g font-family="Liberation Sans,Arial,sans-serif">',
        logo(assets / "resana-mark.svg").replace("translate(55 35)", "translate(48 27)"),
        text("Resana  /  Platform architecture", 123, 48, 30, "#fff", 700, tracking=-0.65),
        text(
            "Each product owns its records. Access follows the person and workspace.",
            123,
            79,
            19,
            "#c1c4c8",
        ),
        icon("chart", 1214, 35, "#cfd3da", 32),
        text(f"{len(charts)} Helm charts", 1266, 46, 20, "#fff", 700),
    ]
    settings = [w for data in charts.values() for w in data["resources"].values()]
    live = sum(int(w["enabled"]) for w in settings)
    rows.append(text(f"{live} of {len(settings)} on by default", 1266, 75, 17, "#c1c4c8"))
    for name, part in graph.items():
        if "->" in name:
            rows.append(
                '<g class="transfer"><title>'
                + escape(name.replace("->", " to "))
                + "</title>"
                + part
                + "</g>"
            )
    for col, (name, (code, title, first, second)) in enumerate(PLATFORM.items()):
        x = COLUMNS[col] - 176
        rows += [
            graph[name],
            icon(code, x, 141, "#fafafa", 27),
            text(title, x + 41, 163, 24, "#fff", 700),
            text(first, x, 197, 19),
            text(second, x, 224, 19),
        ]
    rows += [
        text("Sign in", 517, 168, 16, "#e0e3e7", 500, "middle"),
        text("As needed", 1019, 168, 16, "#e0e3e7", 500, "middle"),
    ]
    for col, (family, summary) in enumerate(FAMILY.items()):
        x = COLUMNS[col] - 224
        members = [k for k, v in names.items() if v["group"] == family]
        rows += [
            graph[family],
            text(family, x + 22, 373, 26, "#fff", 700),
            text(summary, x + 22, 406, 18, "#c6cad1"),
            text(f"{len(members)} products", x + 424, 373, 18, "#b7bbc0", 400, "end"),
        ]
        for i, code in enumerate(members):
            y = 443 + i * 76
            mark = logo(assets / f"{code}-icon.svg")
            mark = mark.replace("translate(55 35)", f"translate({x + 14} {y + 12})")
            label = code.capitalize()
            spoken = escape(label + ". " + PRODUCT[code])
            rows += [
                f'<g class="product" id="app-{code}" tabindex="0" role="group" aria-label="{spoken}">',
                f"<title>{spoken}</title>",
                f'<rect x="{x}" y="{y}" width="448" height="75" rx="7" fill="#090a0b"/>',
                f'<path d="M{x + 12} {y + 75}h424" stroke="#2b2e31" stroke-width="1"/>',
                mark,
                text(label, x + 85, y + 46, 21, "#f5f6f7", 700),
                text(PRODUCT[code], x + 427, y + 46, 18, "#c4c8ce", 400, "end"),
                "</g>",
            ]
        if family == "Shared":
            rows += [
                icon("shield", x + 27, 846, "#a9adb4", 26),
                text("Personal and organization access", x + 72, 850, 17, "#c4c8ce"),
                text("are checked separately.", x + 72, 874, 17, "#c4c8ce"),
            ]
    rows += [
        '<path d="M44 932h1448" stroke="#454950" stroke-width="1"/>',
        icon("bot", 49, 960, "#f4f4f4", 30),
        text(
            "A model can draft a proposal. The tool gateway checks access. A person decides when review is required.",
            97,
            984,
            21,
            "#e8e9eb",
            500,
        ),
        "</g></svg>",
    ]
    result = "".join(rows)
    doc = ElementTree.fromstring(result)
    ids = [el.get("id") for el in doc.iter() if el.get("id")]
    if len(ids) != len(set(ids)) or {k[4:] for k in ids if k.startswith("app-")} != set(PRODUCT):
        raise ValueError("Expected a single mark for each product")
    return result


def export_platform(root: Path, out: Path):
    out.mkdir(exist_ok=True, parents=True)
    svg = render(root)
    (out / "ecosystem.svg").write_text(svg + "\n")
    (out / "ecosystem.png").write_bytes(resvg_py.svg_to_bytes(svg_string=svg, zoom=1.5))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/images")
    export_platform(ROOT, parser.parse_args().output)
