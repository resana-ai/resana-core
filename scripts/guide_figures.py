"""Render the guide's original vector drawings as standalone GitHub images.

The browser and the static renderer share geometry, drawing order and chart
inventory. The exported SVG files contain no animation, scripts or remote assets.
"""

from __future__ import annotations

import json
import re
import subprocess
from html import escape
from pathlib import Path

SOURCE = Path(__file__).with_name("manual-art.js")
TOPICS = {
    "features": "Feature guide",
    "ai": "Ask the assistant",
    "tools": "Tool calls",
    "access": "Review permissions",
    "connections": "Integrations",
    "docker": "Docker Compose",
    "kubernetes": "Kubernetes and Helm",
    "ansible": "Ansible releases",
    "infrastructure": "OpenTofu and Terraform",
    "vagrant": "Vagrant lab",
    "flux": "GitOps with Flux",
}

# Human-readable descriptions of the objects in the three-stage drawings.
OBJECTS = {
    "terminal": "terminal",
    "sheet": "document",
    "board": "work board",
    "kubernetes": "Kubernetes",
    "cluster": "workload group",
    "reconcile": "reconciliation",
    "chart": "Helm chart",
    "docker": "Docker",
    "containers": "containers",
    "ansible": "Ansible",
    "racks": "servers",
    "bridge": "service connection",
    "branch": "branch history",
    "terraform": "Terraform",
    "tofu": "OpenTofu",
    "vagrant": "Vagrant",
    "ledger": "record",
    "shield": "privacy shield",
    "lock": "lock",
    "key": "access key",
    "calendar": "calendar",
    "clock": "clock",
    "mail": "envelope",
    "notebook": "written draft",
    "verified": "verified document",
    "contract": "signed document",
    "compare": "side-by-side records",
    "search": "search",
    "radar": "radar",
    "checklist": "checklist",
    "resume": "profile",
    "coins": "coins",
    "graph": "bar chart",
    "people": "people",
    "talk": "conversation",
    "video": "video meeting",
    "agent": "AI assistant",
    "chip": "processor",
    "database": "database",
    "roadmap": "roadmap",
    "pin": "map marker",
    "bag": "briefcase",
    "bell": "notification",
    "award": "certificate",
    "phone": "phone",
    "packageBox": "box",
    "link": "chain link",
    "book": "open book",
    "applicantFiles": "candidate files",
    "mentor": "mentoring session",
}

# Only checked-in program text is executable. Product data travels on stdin.
DRAW = """
const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
for (const {data, ids} of input) {
  for (const id of ids) {
    const scene = guideDrawing({data, id, t:en=>en, num:String, rtl:false});
    process.stdout.write(JSON.stringify([data.id, id, scene])+"\\n");
  }
}
"""


def filename(slug: str) -> str:
    if not re.fullmatch(r"(?:guide/)?[a-z0-9][a-z0-9_-]*", slug):
        raise ValueError(f"Invalid guide slug {slug!r}")
    return slug.replace("/", "-") + ".svg"


def artwork(title: str, scene: dict) -> str:
    subjects = scene["subjects"]
    if len(set(subjects)) != 3 or scene["shapes"].count('class="plate-part"') != 3:
        raise ValueError(f"Expected three distinct subjects in {title}")
    details = ", ".join(OBJECTS[s] for s in subjects)
    shapes = scene["shapes"]
    # Use concrete colors so GitHub previews also work with SVG viewers
    # that lack CSS custom properties. No embedded fonts or external files.
    for key, color in {
        "paper": "#090909",
        "lid": "#272727",
        "face": "#181818",
        "side": "#0b0b0b",
        "edge": "#dadada",
        "wire": "#888",
        "signal": "#fff",
    }.items():
        shapes = shapes.replace(f"var(--{key})", color)
    shapes = shapes.replace('class="plate-wire"', 'stroke-dasharray="3.5 5" opacity=".76"')
    shapes = shapes.replace(
        'class="plate-pulse"', 'stroke-dasharray="8 166" stroke-dashoffset="87"'
    )
    shapes = shapes.replace('fill="currentColor"', 'fill="#363636"')
    shapes = re.sub(r' (?:class|data-workload)="[^"]*"', "", shapes)
    if "var(--" in shapes or "undefined" in shapes or "NaN" in shapes:
        raise ValueError(title)
    # Leave the browser's hover room around the top of the Kubernetes wheel.
    _, y, _, height = map(int, scene["viewBox"].split())
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" '
        f'width="704" height="{height}" viewBox="-16 {y} 704 {height}" '
        'stroke-linecap="round" stroke-linejoin="round">\n'
        f'<title id="title">{escape(title)}</title>\n'
        f'<desc id="desc">From left to right, {escape(details)}.</desc>\n'
        f"{shapes}\n</svg>\n"
    )


def render_guides(data: list[dict]) -> dict[str, dict[str, str]]:
    """Generate all figures in one deterministic Node process, with no npm dependencies."""
    requests = []
    titles = {}
    for item in data:
        code = item["id"]
        ops = item["ops"]
        labels = {**TOPICS, **{"guide/" + r["id"]: r["en"][0] for r in item["chapters"]}}
        for slug, label in labels.items():
            titles[code, slug] = f"{item['name']['en']} · {label}"
        requests.append(
            {
                "data": {"id": code, "ops": {k: ops[k] for k in ("components", "resources")}},
                "ids": list(labels),
            }
        )
    source = SOURCE.read_text(encoding="utf-8") + "\n" + DRAW
    result = subprocess.run(
        ["node", "-e", source],
        input=json.dumps(requests),
        encoding="utf-8",
        stdout=subprocess.PIPE,
        check=True,
    )
    all_images: dict[str, dict[str, str]] = {}
    for row in result.stdout.splitlines():
        code, slug, scene = json.loads(row)
        files = all_images.setdefault(code, {})
        path = filename(slug)
        if path in files:
            raise ValueError(f"Duplicate figure {code}/{path}")
        files[path] = artwork(titles.pop((code, slug)), scene)
    if titles:
        raise ValueError(f"Missing {len(titles)} guide illustrations")
    return all_images


# Each color identifies a different inventory or guide. No badge asserts CI health.
# Coordinates use an 18px icon cell. All paths are local for offline rendering.
BADGE_ART = {
    "features": ("Guides", "167b5c", "M2 3h5v5H2zM11 3h5v5h-5zM2 11h5v5H2zM11 11h5v5h-5z"),
    "interfaces": ("API", "155fba", "M5 4 1 9l4 5M13 4l4 5-4 5M11 2 7 16"),
    "agents": ("Workflows", "7344bc", "M2 4h14M9 4v5M3 11V9h12v2M1 11h4v4H1zM13 11h4v4h-4z"),
    "tools": ("MCP tools", "b44321", "M5 1v5m8-5v5M3 6h12v3a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5zM9 14v3"),
    "kubernetes": ("Workloads", "2453b8", "M9 1 16 5v8l-7 4-7-4V5zM2 5l7 4 7-4M9 9v8"),
    "python": (
        "Python",
        "285b82",
        "M5 5V3q0-2 4-2t4 2v4q0 2-2 2H7q-3 0-3 4H3Q1 13 1 9t2-4h6M13 13v2q0 2-4 2t-4-2m4-2h6q2 0 2-4t-2-4M8 3h.1M10 15h.1",
    ),
    "fastapi": ("FastAPI", "00766e", "M10 1 3 10h5l-1 7 8-10h-6z"),
    "postgres": (
        "PostgreSQL",
        "3853a2",
        "M2 4a7 3 0 1 0 14 0 7 3 0 1 0-14 0v10a7 3 0 0 0 14 0V4M2 9a7 3 0 0 0 14 0",
    ),
    "web": ("Next.js", "564473", "M2 3h14v12H2zM2 7h14M5 5h.2M8 5h.2M5 10h5M5 12h7"),
    "copilot": (
        "AI assistant",
        "994394",
        "M3 6h12a1 1 0 0 1 1 1v8H2V7a1 1 0 0 1 1-1zM9 6V2M7 2h4M6 10v1M12 10v1M2 9H1v3M16 9h1v3",
    ),
    "permissions": ("Permissions", "975014", "M9 1l7 3v5q0 5-7 8-7-3-7-8V4zM5.5 9l2.4 2.2L13 6"),
    "docker": (
        "Docker Compose",
        "0867a9",
        "M1 9h13q2 0 3-2-1 8-9 8-6 0-7-6zM3 9V6h9v3M6 6V3h3v6M6 6v3",
    ),
    "helm": (
        "Helm",
        "3c468e",
        "M3 9a6 6 0 1 0 12 0A6 6 0 1 0 3 9M1 9h16M9 1v16M3.5 3.5l11 11M3.5 14.5l11-11",
    ),
    "ansible": ("Ansible", "9e3439", "M1 9a8 8 0 1 0 16 0A8 8 0 1 0 1 9M5 14 9 4l4 10-6-5"),
    "tofu": (
        "OpenTofu",
        "855c0b",
        "M2 6l7-4 7 4v7l-7 4-7-4zM2 6l7 4 7-4M9 10v7M5 10.5v.6M13 10.5v.6",
    ),
    "terraform": (
        "Terraform",
        "6040b4",
        "M1 2l5 2.5v5L1 7zM7 5l5 2.5v5l-5-2.5zM7 11l5 2.5V17l-5-2.5zM13 7.5 17 5v5l-4 2.5z",
    ),
    "vagrant": ("Vagrant", "296b97", "M2 3l4-2 3 10 3-10 4 2-4 12-3 2-3-2z"),
    "flux": (
        "Flux GitOps",
        "006e83",
        "M2 9a7 7 0 0 1 12-5l2 2m0-4v4h-4m4 3a7 7 0 0 1-12 5l-2-2m0 4v-4h4",
    ),
    "ghcr": ("GHCR", "444967", "M2 5l7-4 7 4-7 4zM2 5v8l7 4 7-4V5M9 9v8M5 3l7 4v4"),
    "signatures": (
        "Signatures",
        "227147",
        "M3 7a6 6 0 1 0 12 0A6 6 0 1 0 3 7M6 7l2 2 4-4M5 12l-1 5 5-2 5 2-1-5",
    ),
}


def badge_data(data: dict) -> dict[str, tuple[str, str, str, str]]:
    stats = {
        "features": len(data["chapters"]),
        "interfaces": len(data["api"]),
        "agents": len(data["flows"]),
        "tools": len(data["tools"]),
        "kubernetes": len(data["ops"]["components"]),
    }
    return {
        key: (
            "Jinja2" if key == "web" and data["id"] == "core" else label,
            str(stats.get(key, "")),
            color,
            shape,
        )
        for key, (label, color, shape) in BADGE_ART.items()
    }


def badges(data: dict) -> dict[str, str]:
    result = {}
    for key, (label, value, color, path) in badge_data(data).items():
        name_width = 37 + 7 * len(label)
        value_width = 17 + 8 * len(value) if value else 0
        width = name_width + value_width
        title = label + (" · " + value if value else "")
        counter = ""
        if value:
            counter = (
                f'<path fill="#101821" d="M{name_width} 0h{value_width - 6}q6 0 6 6v16q0 6-6 6h-{value_width - 6}z"/>\n'
                f'<text x="{name_width + value_width / 2}" y="18.5" font-weight="bold">{value}</text>\n'
            )
        result[key + ".svg"] = (
            '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="label" '
            f'width="{width}" height="28" viewBox="0 0 {width} 28">\n'
            f'<title id="label">{escape(title)}</title>\n'
            f'<rect width="{width}" height="28" rx="6" fill="#{color}"/>\n'
            f'<path d="{path}" transform="translate(8 5)" fill="none" stroke="#ffffff" '
            'stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>\n'
            '<g font-family="DejaVu Sans,Arial,sans-serif" font-size="11.5" fill="#ffffff" text-anchor="middle">\n'
            f'<text x="{(name_width + 24) / 2}" y="18.5" font-weight="600">{escape(label)}</text>\n'
            f"{counter}</g>\n</svg>\n"
        )
    return result
