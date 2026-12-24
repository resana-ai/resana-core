"""Publish the bilingual, offline-first product walkthroughs from the checked-in references."""

import argparse
import base64
import json
import re
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
STATIC = ROOT / "src/resana_core/web/static"
REFERENCES = STATIC / "reference"
CONFIG = yaml.safe_load((SCRIPTS / "product-guides.yaml").read_text())
METHODS = {"get", "post", "put", "head", "delete", "patch", "options", "trace"}
ENV = Environment(
    loader=FileSystemLoader(SCRIPTS), autoescape=select_autoescape(), undefined=StrictUndefined
)


@cache
def reference(product: str) -> dict:
    text = (REFERENCES / f"{product}.js").read_text().strip()
    payload = json.loads(text.removeprefix("window.ResanaReference(").removesuffix(");"))
    if payload["meta"]["id"] != product:
        raise ValueError(f"Wrong catalogue for {product}")
    return payload


def repo_name(product: str) -> str:
    if product == "core":
        return ROOT.name
    return product if CONFIG[product]["group"] == "Talent" else product + "-temp"


def viewer(product: str) -> str:
    if product == "core":
        return "src/resana_core/web/static/reference"
    web = {
        "fori": "apps/manager",
        "jaryan": "services/jaryan-web",
        "masir": "masir-web",
    }.get(product, "apps/web")
    return f"{web}/public/reference"


@cache
def fieldbook() -> dict:
    books = yaml.safe_load((SCRIPTS / "fieldbook.yaml").read_text())
    if set(books) != set(CONFIG):
        raise ValueError("Every product needs a working example")
    return books


@cache
def manual_notes() -> dict:
    notes = {}
    for path in sorted((SCRIPTS / "manual-notes").glob("*.json")):
        volume = json.loads(path.read_text())
        if notes.keys() & volume.keys():
            raise ValueError(f"Duplicate product in {path}")
        notes.update(volume)
    if set(notes) != set(CONFIG):
        raise ValueError("Each product must have exactly one set of notes")
    return notes


@cache
def cloud_commands(chart: str) -> dict:
    home = "python3 deploy/cloud/run.py"
    target = "\n".join(
        [
            "set -eu",
            "umask 077",
            'test -f "$VALUES" && test -f "$KUBE_CONFIG" || exit 1',
            'test -n "$CONTEXT" && test -n "$NAMESPACE" && test -n "$STATE_NAMESPACE" || exit 1',
            'test "$NAMESPACE" != "$STATE_NAMESPACE" || exit 1',
            'test -n "$STAGE" && test ! -e "$STAGE" || exit 1',
        ]
    )
    continuation = " " + chr(92) + "\n  "
    plans = {}
    for engine in ("tofu", "terraform"):
        prepare = continuation.join(
            [
                f"{home} prepare {engine}",
                '--namespace "$NAMESPACE" --state-namespace "$STATE_NAMESPACE"',
                '--context "$CONTEXT" --kubeconfig "$KUBE_CONFIG"',
                '--values "$VALUES" --output "$STAGE" --kube-version 1.35.0',
            ]
        )
        cli = engine + ' -chdir="$STAGE" '
        plans[engine] = {
            "preview": f"{home} preview {engine} --kube-version 1.35.0",
            "prepare": target + "\n" + prepare,
            "plan": "\n".join(
                [
                    "set -eu",
                    "umask 077",
                    'test -f "$STAGE/state.hcl" || exit 1',
                    cli + "init -backend-config=state.hcl -lockfile=readonly",
                    cli + "plan -lock-timeout=2m -out=reviewed.tfplan",
                    cli + "show -no-color reviewed.tfplan",
                ]
            ),
            "apply": cli + "apply -lock-timeout=2m reviewed.tfplan",
        }
    return {
        "engines": plans,
        "baseline": json.loads((SCRIPTS / "chart-inventory.json").read_text())[chart],
        "lab": "\n".join(
            [
                "set -eu",
                "sh deploy/cloud/lab/pack.sh",
                "(cd deploy/cloud && vagrant validate)",
            ]
        ),
        "boot": "(cd deploy/cloud && vagrant up --provider=virtualbox)",
        "guest": (
            "(cd deploy/cloud && vagrant ssh -c 'cd ~/.local/share/resana-lab/current && "
            'PATH="$HOME/.local/share/resana-lab/bin:$PATH" TF_PLUGIN_CACHE_DIR="$HOME/.local/share/resana-lab/plugins" '
            f"{home} preview tofu')"
        ),
        "qemu": (
            "set -eu\nvagrant plugin install vagrant-qemu --plugin-version 0.8.0\n"
            "(cd deploy/cloud && vagrant up --provider=qemu)"
        ),
        "halt": "(cd deploy/cloud && vagrant halt)",
        "flux": "set -eu\numask 077\n"
        + continuation.join(
            [
                f'{home} flux --namespace "$NAMESPACE"',
                f"--source {chart} --service-account {chart}-release",
                f"--values-secret {chart}-values > {chart}-release.json",
            ]
        ),
        "inspect": "\n".join(
            [
                f'kubectl --context "$CONTEXT" -n "$NAMESPACE" get gitrepository {chart}',
                f'kubectl --context "$CONTEXT" -n "$NAMESPACE" describe helmrelease {chart}',
                'kubectl --context "$CONTEXT" -n "$NAMESPACE" get pods,svc,jobs',
            ]
        ),
    }


def request_totals(components: dict) -> dict:
    """Count enabled application containers using exact millicores and MiB."""
    totals = {
        k: {"pods": 0, "milliCPU": 0, "memoryMiB": 0} for k in ("single", "minimum", "maximum")
    }
    for name, unit in components.items():
        if not unit["enabled"]:
            continue
        cpu = re.fullmatch(r"(\d+(?:\.\d+)?)(m?)", str(unit.get("cpu")))
        memory = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", str(unit.get("memory")))
        if not cpu or not memory:
            raise ValueError(f"Review the resource units for {name}")
        milli = Decimal(cpu[1]) * (1 if cpu[2] else 1000)
        mib = Decimal(memory[1]) * (1024 if memory[2] == "Gi" else 1)
        if any(amount <= 0 or amount != int(amount) for amount in (milli, mib)):
            raise ValueError(f"Expected positive whole millicores and MiB for {name}")
        low = unit.get("minimum" if unit["scaling"] else "replicas")
        high = unit.get("maximum" if unit["scaling"] else "replicas")
        if type(low) is not int or type(high) is not int or not 0 <= low <= high:
            raise ValueError(f"Review the replica counts for {name}")
        for key, count in (("single", 1), ("minimum", low), ("maximum", high)):
            totals[key]["pods"] += count
            totals[key]["milliCPU"] += count * int(milli)
            totals[key]["memoryMiB"] += count * int(mib)
    return totals


@cache
def capacity_catalog() -> dict:
    profiles = json.loads((SCRIPTS / "chart-settings.json").read_text())
    return {
        code: {
            "chart": profiles[code]["chart"],
            "name": reference(code)["meta"]["name"],
            "group": CONFIG[code]["group"],
            **request_totals(profiles[code]["resources"]),
        }
        for code in CONFIG
    }


@cache
def operations_for(product: str) -> dict:
    service = json.loads((SCRIPTS / "service-map.json").read_text())[product]
    info = json.loads((SCRIPTS / "chart-settings.json").read_text())[product]
    chart = info["chart"]
    if set(service["components"]) != set(info["resources"]):
        raise ValueError(f"Outdated chart map for {product}")
    preview = ' -f "$chart/ci/minimal-values.yaml"' if product == "core" else ""
    deps = ['helm dependency build "$chart" --skip-refresh'] if info["local"] else []
    render = "\n".join(
        [
            "set -eu",
            "umask 077",
            f"chart=deploy/helm/{chart}",
            *deps,
            f'helm lint "$chart"{preview}',
            "preview=$(mktemp)",
            f'helm template {chart} "$chart" --namespace resana{preview} > "$preview"',
            """grep '^kind:' "$preview" | sort | uniq -c""",
            """printf 'Review %s locally\\n' "$preview" """.strip(),
        ]
    )
    install = "\n".join(
        [
            "python3.13 -m venv .release-venv",
            ". .release-venv/bin/activate",
            "python -m pip install ansible==13.8.0",
            "ansible-galaxy collection list kubernetes.core",
            "helm version --short",
        ]
    )
    ansible = "ansible-playbook -i localhost, deploy/ansible/release.yml"
    check = ansible + " --check"
    validate = check + ' \\\n  -e resana_values="$VALUES"'
    apply = (
        'test -n "$CONTEXT" && test -n "$NAMESPACE" && test -f "$VALUES" && \\\n'
        + ansible
        + ' \\\n  -e resana_context="$CONTEXT" \\\n  -e resana_namespace="$NAMESPACE" \\\n'
        + '  -e resana_values="$VALUES" -e resana_apply=true'
    )
    helm_install = "\n".join(
        [
            "set -eu",
            f"chart=deploy/helm/{chart}",
            *deps,
            'test -n "$CONTEXT" && test -n "$NAMESPACE" && test -f "$VALUES" || exit 1',
            'helm lint "$chart" -f "$VALUES"',
            f'helm upgrade --install {chart} "$chart" \\\n  --kube-context "$CONTEXT" --namespace "$NAMESPACE" \\\n  -f "$VALUES" --atomic --wait --timeout 15m',
        ]
    )
    status = "\n".join(
        [
            'test -n "$CONTEXT" && test -n "$NAMESPACE" || exit 1',
            f'helm status {chart} --kube-context "$CONTEXT" -n "$NAMESPACE"',
            f'helm history {chart} --kube-context "$CONTEXT" -n "$NAMESPACE"',
            'kubectl --context "$CONTEXT" -n "$NAMESPACE" get pods,svc,jobs',
        ]
    )
    cli = {
        "core": "docker compose -p resana-core",
        "vaght": "docker compose -f compose.yaml -f compose.core.yaml",
        "jaryan": "docker compose --profile app",
    }.get(product, "docker compose")
    extras = {
        "vaght": "test -f .env.dev || cp .env.dev.example .env.dev",
        "tavan": "uv run python scripts/gen_dev_env.py",
        "ahanroba": "make models",
        "jaryan": "export JARYAN_POSTGRES_PORT=5433",
        "jooya": "export JOOYA_POSTGRES_PORT=5434 JOOYA_VALKEY_PORT=6381",
    }.get(product, "")
    if CONFIG[product]["setup"] in ("niroo", "account", "network"):
        extras = "\n".join(filter(None, ("test -f .env || cp .env.example .env", extras)))
    return {
        **service,
        **info,
        "cloud": cloud_commands(chart),
        "capacity": (
            capacity_catalog() if product == "core" else {product: capacity_catalog()[product]}
        ),
        "prepareCommand": extras,
        "config": cli + " config --services",
        "inspect": cli + " ps\n" + cli + " logs --tail=60 " + " ".join(service["logs"]),
        "stop": cli + " stop",
        "render": render,
        "install": install,
        "check": check,
        "validate": validate,
        "apply": apply,
        "upgrade": helm_install,
        "status": status,
    }


@cache
def feature_examples(product: str) -> dict:
    book = "core" if product == "core" else CONFIG[product]["group"].lower()
    volume = json.loads((SCRIPTS / "examples" / (book + ".json")).read_text())
    guide = json.loads((SCRIPTS / "manual-notes" / (book + ".json")).read_text())
    if set(volume) != set(guide) or product not in volume:
        raise ValueError(f"Check the registered products in {book}")
    return volume[product]


def checked_case(product: str, slug: str, example: dict) -> dict:
    """Keep the exact product paths and tools used by a worked example."""
    label = f"{product}/{slug}"
    if not isinstance(example, dict) or set(example) != {"example", "check", "api", "tools"}:
        raise ValueError(f"Missing fields in {label}")
    for name, entries in example.items():
        if not isinstance(entries, list) or not all(
            isinstance(x, str) and x.strip() and x == x.strip() for x in entries
        ):
            raise ValueError(f"Invalid {name} for {label}")
        if len(entries) != len(set(entries)):
            raise ValueError(f"Duplicate {name} in {label}")
        if name in {"example", "check"} and (
            len(entries) != 2
            or not re.search(r"[a-zA-Z]", entries[0])
            or re.search(r"[\u0600-\u06ff]", entries[0])
            or not re.search(r"[\u0600-\u06ff]", entries[1])
        ):
            raise ValueError(f"Translate both versions of {name} in {label}")
    data = reference(product)
    for route in example["api"]:
        method, _, path = route.partition(" ")
        if (
            method != method.upper()
            or method.lower() not in METHODS
            or method.lower() not in data["doc"]["paths"].get(path, {})
        ):
            raise ValueError(f"Operation {route} missing from {label}")
    tools = data["meta"]["tools"]
    qualified = []
    for tool in example["tools"]:
        short = tool.removeprefix(product + ".")
        full = f"{product}.{short}"
        if (short not in tools and full not in tools) or full in qualified:
            raise ValueError(f"Tool {tool} missing or repeated in {label}")
        qualified.append(full)
    return {**example, "tools": qualified}


def chapters_for(product: str, chapters: dict) -> list[dict]:
    notes = manual_notes()[product]
    examples = feature_examples(product)
    if set(examples) != set(chapters):
        raise ValueError(f"Check examples for {product}: {set(chapters) ^ set(examples)}")
    if set(chapters) != set(notes):
        raise ValueError(
            f"Match handbook and manual notes for {product}: {set(chapters) ^ set(notes)}"
        )
    result = []
    for slug, row in chapters.items():
        tip = notes[slug]
        if len(tip) != 2 or any(len(row[lang]) != 4 or not all(row[lang]) for lang in ("en", "fa")):
            raise ValueError(f"Missing bilingual chapter for {product}/{slug}")
        case = checked_case(product, slug, examples[slug])
        result.append({**row, "tip": tip, "case": case})
    return result


def styles_and_script(fonts: str) -> tuple[str, str]:
    fonts_css = "\n".join(
        f"@font-face{{font-family:{family};src:url('{fonts}/{file}.woff2');"
        f"font-weight:{weight};font-display:swap}}"
        for family, file, weight in (
            ("Sora", "Sora-Latin", "100 800"),
            ("Estedad", "Estedad", "100 900"),
        )
    )
    styles = "\n".join(
        (
            fonts_css,
            (STATIC / "section-art.css").read_text(),
            (SCRIPTS / "product-guide.css").read_text(),
            (SCRIPTS / "manual.css").read_text(),
        )
    )
    script = (STATIC / "iso.js").read_text() + "\n;\n" + (SCRIPTS / "product-guide.js").read_text()
    script = (REFERENCES / "art.js").read_text() + "\n;\n" + script
    script += "\n;\n" + (SCRIPTS / "manual-art.js").read_text()
    script += "\n;\n" + (SCRIPTS / "manual.js").read_text()
    if re.search(r"</script", script, re.I) or re.search(r"</style", styles, re.I):
        raise ValueError("Unexpected HTML in embedded assets")
    # Kadr checks distributable .js and .css for source annotations. Remove
    # only complete comment lines from our own sources, never strings or URLs.
    styles = re.sub(r"(?m)^[ \t]*/\*[^\n]*?\*/[ \t]*$", "", styles)
    script = re.sub(r"(?m)^[ \t]*(?://[^\n]*|/\*[^\n]*?\*/)[ \t]*$", "", script)
    return styles, script


def describe(product: str) -> dict:
    spec = CONFIG[product]
    data = reference(product)
    meta = data["meta"]
    chapters = {row["id"]: row for row in meta["handbook"]}
    selected = [chapters[name] for name in spec["path"]]
    book = fieldbook()[product]
    if not any(flow["id"] == book["flow"] for flow in meta.get("workflows", [])):
        raise ValueError(f"Unregistered workflow for {product}")
    if not set(book["peers"]) <= CONFIG.keys() - {product}:
        raise ValueError(f"Unregistered linked product for {product}")
    if len(selected) != 3 or len(set(spec["art"])) != 3:
        raise ValueError(f"Expected three distinct steps in {product}")
    for row in selected:
        if any(len(row[loc]) != 4 or not all(row[loc]) for loc in ("en", "fa")):
            raise ValueError(f"Missing content for {product}/{row['id']}")
    operations = [
        (method.upper(), path, op.get("summary", ""))
        for path, methods in data["doc"]["paths"].items()
        for method, op in methods.items()
        if method in METHODS
    ]
    if not operations or not all(path.startswith("/") for _, path, _ in operations):
        raise ValueError("Missing operation paths")
    terms = spec["records"][0].split("-")
    operations.sort(key=lambda row: (not any(w in row[1] for w in terms), row[1], row[0]))
    tools = []
    for name, tool in meta["tools"].items():
        kind = tool if isinstance(tool, str) else tool["class"]
        full_name = name if name.startswith(f"{product}.") else f"{product}.{name}"
        tools.append((kind, full_name, name in meta.get("requires_activation", [])))
    events = meta.get("events", {})
    return {
        **spec,
        "id": product,
        "name": meta["name"],
        "summary": meta["summary"],
        "tour": selected,
        "book": book,
        "chapters": chapters_for(product, chapters),
        "ops": operations_for(product),
        "scopes": meta.get("scopes") or [],
        "guides": [(row["id"], row["en"][0], row["fa"][0]) for row in chapters.values()],
        "api": operations,
        "tools": tools,
        "flows": meta.get("workflows", []),
        "publishes": list(events.get("publishes") or []),
        "consumes": list(events.get("consumes") or []),
        "webhooks": list(meta.get("webhook_events") or []),
        "compare": [
            [code, reference(code)["meta"]["name"], other["host_ports"]]
            for code, other in CONFIG.items()
            if code != product
        ],
        "manual": (
            "../README.md#install"
            if product in {"masir", "jooya", "jaryan"}
            else "from-source.md"
            if product in {"ahanroba", "kadr", "pazira"}
            else "getting-started.md"
        ),
    }


def render(
    product: str, *, combined: bool, locale: str = "en", hosted: bool = False, suite: bool = False
) -> str:
    data = describe(product)
    if locale not in ("en", "fa"):
        raise ValueError(locale)
    if hosted and combined:
        raise ValueError("Choose either a served manual or an archive")
    if combined or hosted:
        data.pop("manual")  # checkout-only links have no target inside an exported guide
    data["combined"] = combined
    data["hosted"] = hosted
    data["suite"] = suite
    data["workspace"] = (
        f"static/previews/{product}-workspace.png"
        if combined
        else f"previews/{product}-workspace.png"
        if hosted
        else "images/workspace.png"
    )
    data["locale"] = locale
    data["ref"] = "static/reference/index.html" if combined else f"../{viewer(product)}/index.html"
    if hosted:
        data["ref"] = "index.html"
    data["products"] = (
        [
            [code, reference(code)["meta"]["name"], config["group"]]
            for code, config in CONFIG.items()
        ]
        if combined or suite
        else []
    )
    icon = "resana-mark" if product == "core" else product + "-icon"
    symbol = base64.b64encode((STATIC / f"img/{icon}.svg").read_bytes()).decode()
    fonts = (
        "static/fonts"
        if combined
        else (
            "../src/resana_core/web/static/fonts" if product == "core" else "../" + viewer(product)
        )
    )
    # The scene renderer is the same local build as the product pages. Only
    # trusted checked-in scripts are embedded. User-facing data goes via tojson.
    styles, script = ("", "") if hosted else styles_and_script(fonts)
    return ENV.get_template("product-guide.html").render(
        data=data,
        fonts=fonts,
        symbol=symbol,
        styles=styles,
        script=script,
        screenshot=(
            f"static/previews/{product}.png"
            if combined
            else f"previews/{product}.png"
            if hosted
            else "images/resana-dark.png"
        ),
    )


def directory() -> list[dict]:
    """Use the same catalogues and deep-link keys for search as the product guides."""
    items = []
    for code in CONFIG:
        data = describe(code)
        items.append(
            {
                **{
                    k: data[k]
                    for k in (
                        "id",
                        "name",
                        "group",
                        "headline",
                        "summary",
                        "guides",
                        "api",
                        "tools",
                    )
                },
                "icon": "resana-mark.svg" if code == "core" else code + "-icon.svg",
                "flows": [
                    (row["id"], row["title"]["en"], row["title"]["fa"]) for row in data["flows"]
                ],
                "events": [
                    (name, event)
                    for name in ("publishes", "consumes", "webhooks")
                    for event in data[name]
                ],
            }
        )
    return items


def render_directory() -> str:
    styles = "\n".join(
        (SCRIPTS / filename).read_text()
        for filename in ("product-guide.css", "product-directory.css")
    )
    script = (SCRIPTS / "product-directory.js").read_text()
    if re.search(r"</script", script, re.I) or re.search(r"</style", styles, re.I):
        raise ValueError("Unexpected HTML in embedded assets")
    return ENV.get_template("product-directory.html").render(
        directory=directory(),
        styles=styles,
        script=script,
    )


def write_assets(folder: Path, fonts: str) -> None:
    styles, script = styles_and_script(fonts)
    (folder / "manual.css").write_text(styles + "\n")
    (folder / "manual.js").write_text(script + "\n")


def publish(workspace: Path) -> None:
    suite = workspace / repo_name("core") / viewer("core")
    write_assets(suite, "../fonts")

    for product in CONFIG:
        repo = workspace / repo_name(product)
        ref = repo / viewer(product) / "index.html"
        screenshot = repo / "docs/images/resana-dark.png"
        if not ref.is_file() or not screenshot.is_file():
            raise ValueError(f"Check {ref} and {screenshot}")
        out = repo / "docs/explore.html"
        result = render(product, combined=False)
        if not out.exists() or result != out.read_text():
            out.write_text(result)
        folder = ref.parent
        if folder != suite:
            write_assets(folder, ".")
            (folder / "guide.html").write_text(render(product, combined=False, hosted=True))
        (suite / f"guide-{product}.html").write_text(
            render(product, combined=False, hosted=True, suite=True)
        )
        for dest in {folder, suite}:
            views = dest / "previews"
            views.mkdir(exist_ok=True)
            for name, ending in (("resana-dark", ""), ("workspace", "-workspace")):
                source = screenshot.parent / f"{name}.png"
                if not source.is_file() or source.is_symlink():
                    raise ValueError(f"Missing screenshot {source}")
                (views / f"{product}{ending}.png").write_bytes(source.read_bytes())
        print(product, "ready")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    publish(parser.parse_args().workspace.resolve())
