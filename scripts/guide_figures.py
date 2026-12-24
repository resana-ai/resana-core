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
        f'<rect x="-16" y="{y}" width="704" height="{height}" rx="14" fill="#090909"/>\n'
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


# Counts, not status claims. Every chip links to the actual inventory behind it.
BADGE_GLYPHS = {
    "features": ("Guides", "M2 3h5v5H2z M10 3h5v5h-5z M2 11h5v5H2z M10 11h5v5h-5z"),
    "interfaces": ("API", "M5 4 1 9l4 5M12 4l4 5-4 5M10 2 7 16"),
    "agents": ("Workflows", "M2 4h13M8.5 4v5M3 11V9h11v2M1 11h4v4H1zM12 11h4v4h-4z"),
    "kubernetes": ("Kubernetes", "M8.5 1 15.5 5v8l-7 4-7-4V5zM1.5 5l7 4 7-4M8.5 9v8"),
}


def badges(data: dict) -> dict[str, str]:
    stats = {
        "features": str(len(data["chapters"])),
        "interfaces": str(len(data["api"])),
        "agents": str(len(data["flows"])),
        "kubernetes": str(len(data["ops"]["components"])) + " workloads",
    }
    result = {}
    for key, (label, path) in BADGE_GLYPHS.items():
        value = stats[key]
        name_width = 41 + 7 * len(label)
        value_width = 20 + 7 * len(value)
        width = name_width + value_width
        result[key + ".svg"] = (
            '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="label" '
            f'width="{width}" height="28" viewBox="0 0 {width} 28">\n'
            f'<title id="label">{label} · {value}</title>\n'
            f'<rect x=".5" y=".5" width="{width - 1}" height="27" rx="6" fill="#111214" stroke="#3c3e42"/>\n'
            f'<path d="{path}" transform="translate(9 5)" fill="none" stroke="#e9e9eb" '
            'stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>\n'
            f'<path d="M{name_width} 5v18" stroke="#44464b"/>\n'
            '<g font-family="DejaVu Sans,Arial,sans-serif" font-size="11" text-anchor="middle">\n'
            f'<text x="{(name_width + 25) / 2}" y="18" fill="#d3d4d7">{label}</text>\n'
            f'<text x="{name_width + value_width / 2}" y="18" font-weight="bold" fill="#ffffff">{value}</text>\n'
            "</g>\n</svg>\n"
        )
    return result
