"""Package the public OpenAPI contracts and manifests into Core and standalone references.

Run in OpenSandbox. Supply a directory with one public OpenAPI JSON per product.
Use the actual running versions' schemas, never private deployment configuration.
For handbook edits, use --refresh-guides WORKSPACE to keep the published contracts.
"""

import argparse
import json
import re
import shutil
from pathlib import Path

import yaml

from resana_core.agents.guidance import BY_AGENT
from resana_core.scopes import CORE_SCOPES, STAFF_ONLY

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/resana_core/web/static"
SOURCE = STATIC / "reference"
PRODUCTS = [
    "core",
    "kadr",
    "niroo",
    "fori",
    "ahanroba",
    "moaref",
    "pazira",
    "vaght",
    "tavan",
    "sohbat",
    "tik",
    "shafaf",
]
# These write their own catalog.js from their code; Core shows a copy of it and gives them the viewer.
TALENT = {
    "tajrobe": "apps/web",
    "jooya": "apps/web",
    "separ": "apps/web",
    "masir": "masir-web",
    "jaryan": "services/jaryan-web",
    "vitrin": "apps/web",
}
VIEWER = ("index.html", "reference.js", "art.js")
PUBLIC = ("id", "name", "summary", "scopes", "roles", "events", "tools", "webhook_events")


def check_public_paths(key: str, doc: dict) -> None:
    """Keep service-only operations out of both viewers and the offline guide."""
    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError(f"Missing public paths for {key}")
    for path in paths:
        if "internal" in path.split("/"):
            raise ValueError(f"Remove the internal operation from the public {key} schema")


def tool_attachment(key: str, meta: dict, contracts: Path, ref: Path, dest: Path) -> None:
    """Keep public request shapes separate from the service's permission manifest."""
    source = contracts / f"{key}tools.json"
    if not source.is_file():
        raise ValueError(f"Missing registered tool schemas for {key}")
    tools = json.loads(source.read_text())
    policy = meta["tools"]
    gated = set(meta.get("requires_activation", []))
    if not (gated <= policy.keys() and policy.keys() - gated <= tools.keys() <= policy.keys()):
        raise ValueError(f"Unmatched tool set in {key}")
    for name, schema in tools.items():
        if (
            schema.get("class") != policy[name]
            or not isinstance(schema.get("description"), str)
            or not schema["description"].strip()
            or not isinstance(schema.get("parameters"), dict)
        ):
            raise ValueError(f"Invalid public definition {key}.{name}")
    data = json.dumps({"product": key, "tools": tools}, ensure_ascii=False, separators=(",", ":"))
    if re.search(r"sk-or-v1-|postgres(?:ql)?(?:\+\w+)?://|bearer [a-z0-9_-]{24}", data, re.I):
        raise ValueError(f"Private configuration in public tools for {key}")
    js = f"window.ResanaToolSchema={data};\n"
    (dest / "tools.js").write_text(js)
    (ref / f"{key}.tools.js").write_text(js)


def workflow_catalogue() -> list[dict]:
    """Keep request examples synchronized with both registered Copilots."""
    workflows = []
    for kind in ("hire", "talent"):
        path = STATIC.parents[1] / "agents/builtin" / f"{kind}_copilot.yaml"
        agent = yaml.safe_load(path.read_text())
        for playbook in agent["playbooks"]:
            steps = [step["tool"] for step in playbook.get("steps", [])]
            if not steps:
                continue
            workflows.append(
                {
                    "id": playbook["id"],
                    "agent": agent["id"],
                    "title": playbook["title"],
                    "inputs": playbook.get("inputs", []),
                    "steps": steps,
                    "model": bool(playbook.get("prompt")),
                    "guidance": playbook["id"] in BY_AGENT[agent["id"]],
                }
            )
    return workflows


def handbook(key: str) -> tuple[list[dict], list[dict]]:
    guides = json.loads((ROOT / "scripts/guides" / f"{key}.json").read_text())
    if not isinstance(guides, list) or not guides:
        raise ValueError(f"Empty guide for {key}")
    slugs: set[str] = set()
    chapters = []
    for guide in guides:
        slug = guide["id"]
        if not re.fullmatch(r"[a-z0-9-]+", slug) or slug in slugs:
            raise ValueError(f"Invalid or duplicate guide {key}/{slug}")
        slugs.add(slug)
        for locale in ("en", "fa"):
            parts = guide.get(locale)
            if (
                not isinstance(parts, list)
                or len(parts) != 4
                or not all(isinstance(text, str) and text.strip() for text in parts)
            ):
                raise ValueError(f"Incomplete guide {key}/{slug}/{locale}")
        chapters.append({"id": slug, "en": guide["en"][0], "fa": guide["fa"][0]})
    return guides, chapters


def chapter_menu(key: str, chapters: list[dict]) -> str:
    # The five Shared menus are formatted TypeScript. The other generated menus
    # are also consumed as JSON, so retain their strict JSON literals.
    if key in {"shafaf", "sohbat", "tavan", "tik", "vaght"}:
        lines = ["["]
        for chapter in chapters:
            lines.append("  {")
            for field in ("id", "en", "fa"):
                value = json.dumps(chapter[field], ensure_ascii=False)
                lines.append(f"    {field}: {value},")
            lines.append("  },")
        lines.append("]")
        names = "\n".join(lines)
    else:
        names = json.dumps(chapters, ensure_ascii=False, indent=2)
    banner = "// Generated by Core scripts/build_reference.py from the bilingual guides.\n"
    return ("" if key == "kadr" else banner) + f"export const chapters = {names} as const;\n"


def reference_script(catalog: dict) -> str:
    body = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    return f"window.ResanaReference({body});\n"


def refresh_guides(workspace: Path, only: list[str] | None = None) -> None:
    """Update just the handbook and menus after checking all selected public snapshots."""
    ref = workspace / "resana-core-temp/src/resana_core/web/static/reference"
    updates: dict[Path, str] = {}
    prefix, suffix = "window.ResanaReference(", ");\n"
    for key in only or PRODUCTS:
        if key not in PRODUCTS:
            raise ValueError(f"Unknown product {key}")
        origin = ref / f"{key}.js"
        raw = origin.read_bytes()
        text = raw.decode("utf-8")
        if not text.startswith(prefix) or not text.endswith(suffix):
            raise ValueError(f"Unexpected catalogue wrapper for {key}")
        catalog = json.loads(text.removeprefix(prefix).removesuffix(suffix))
        if catalog["meta"]["id"] != key:
            raise ValueError(f"Catalogue for wrong product in {origin}")
        check_public_paths(key, catalog["doc"])
        guides, chapters = handbook(key)
        catalog["meta"]["handbook"] = guides
        updates[origin] = reference_script(catalog)
        if key != "core":
            app = "manager" if key == "fori" else "web"
            root = workspace / f"{key}-temp/apps" / app
            copy = root / "public/reference/catalog.js"
            if copy.read_bytes() != raw:
                raise ValueError(
                    f"Catalogue drift for {key}. Reconcile the public snapshots first."
                )
            updates[copy] = updates[origin]
            updates[root / "src/components/feature-chapters.ts"] = chapter_menu(key, chapters)
    changed = {path: text for path, text in updates.items() if path.read_text() != text}
    for path, text in changed.items():
        path.write_text(text, encoding="utf-8")


def pack(contracts: Path, output: Path, only: list[str] | None = None) -> None:
    workflows = workflow_catalogue()
    for key in only or PRODUCTS:
        if key == "core":
            meta = {
                "id": key,
                "name": {"fa": "رسانا", "en": "Resana Core"},
                "summary": {
                    "en": "Manage accounts, organisations, hiring, delegated access and agents.",
                    "fa": "مدیریت حساب، سازمان، استخدام، دسترسی و دستیارهای هوشمند.",
                },
                "events": {
                    "publishes": sorted(
                        p.stem for p in (STATIC.parents[1] / "contracts/events").glob("core.*.json")
                    )
                },
                "scopes": [
                    {
                        "name": key_name,
                        "description": {"en": en, "fa": fa},
                        "staff_only": key_name in STAFF_ONLY,
                    }
                    for key_name, (en, fa) in CORE_SCOPES.items()
                ],
                "tools": dict(json.loads((contracts / "coretools.json").read_text())),
            }
        else:
            source = yaml.safe_load((ROOT / "deploy/products" / (key + ".yaml")).read_text())
            meta = {field: source[field] for field in PUBLIC if field in source}
        if key == "tavan":
            meta["requires_activation"] = ["run_code_snippet"]
        meta["workflows"] = [
            task
            for task in workflows
            if key == "core" or any(tool.startswith(key + ".") for tool in task["steps"])
        ]
        guides, chapters = handbook(key)
        meta["handbook"] = guides
        doc = json.loads((contracts / (key + ".json")).read_text())
        check_public_paths(key, doc)
        # Exclude runtime hostnames. Preserve the full specification of each public operation.
        doc.pop("servers", None)
        js = reference_script({"meta": meta, "doc": doc})
        ref = output / "resana-core-temp/src/resana_core/web/static/reference"
        ref.mkdir(exist_ok=True, parents=True)
        (ref / (key + ".js")).write_text(js)
        if key != "core":
            client = "manager" if key == "fori" else "web"
            dest = output / (key + "-temp") / "apps" / client / "public/reference"
            dest.mkdir(exist_ok=True, parents=True)
            menu = dest.parents[1] / "src/components"
            menu.mkdir(parents=True, exist_ok=True)
            (menu / "feature-chapters.ts").write_text(chapter_menu(key, chapters))
            css = (SOURCE / "reference.css").read_text().replace("../fonts/", "")
            (dest / "reference.css").write_text(css)
            for file in VIEWER:
                if key == "kadr" and file == "art.js":
                    banner = "/* Built from scripts/iso by scripts/iso/build.sh. Do not edit. */\n"
                    generated = (SOURCE / file).read_text().removeprefix(banner)
                    (dest / file).write_text(generated)
                else:
                    shutil.copyfile(SOURCE / file, dest / file)
            tool_attachment(key, meta, contracts, ref, dest)
            (dest / "catalog.js").write_text(js)
            for font in ("Sora-Latin.woff2", "Estedad.woff2", "OFL-Sora.txt", "Estedad-OFL.txt"):
                shutil.copyfile(STATIC / "fonts" / font, dest / font)
            shutil.copyfile(STATIC / "img" / (key + "-icon.svg"), dest / "mark.svg")


def talent(repos: Path, contracts: Path | None = None) -> None:
    """Copy each talent product's catalogue into Core, and the viewer into the product."""
    css = (SOURCE / "reference.css").read_text().replace("../fonts/", "")
    for key, web in TALENT.items():
        folder = repos / key / web / "public/reference"
        catalog = folder / "catalog.js"
        if not catalog.is_file():
            raise SystemExit(f"{catalog} is missing: run the product's own reference script first")
        encoded = catalog.read_text().strip()
        data = json.loads(encoded.removeprefix("window.ResanaReference(").removesuffix(");"))
        check_public_paths(key, data["doc"])
        if contracts:
            tool_attachment(key, data["meta"], contracts, SOURCE, folder)
        else:
            shutil.copyfile(folder / "tools.js", SOURCE / f"{key}.tools.js")
        shutil.copyfile(catalog, SOURCE / f"{key}.js")
        (folder / "reference.css").write_text(css)
        for file in VIEWER:
            shutil.copyfile(SOURCE / file, folder / file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contracts", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--refresh-guides", type=Path, metavar="WORKSPACE", help="refresh handbook and menus"
    )
    mode.add_argument("--talent", type=Path, help="folder that holds the talent repositories")
    parser.add_argument("--only", nargs="+", choices=PRODUCTS)
    args = parser.parse_args()
    if args.refresh_guides:
        if args.contracts or args.output:
            parser.error("--refresh-guides takes only a workspace and an optional --only list")
        refresh_guides(args.refresh_guides, args.only)
    elif args.talent:
        talent(args.talent, args.contracts)
    elif args.contracts and args.output:
        pack(args.contracts, args.output, args.only)
    else:
        parser.error("give the contracts and output folders, or --talent")
