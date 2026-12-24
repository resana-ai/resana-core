"""Bundle the real handbook and OpenAPI payloads with local, bilingual navigation."""

import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

TEMPLATES = Path(__file__).resolve().parents[1] / "src/resana_core/web/templates"
# the devices of each product's picture, for its handbook, workflows and API; iso.js draws them
ART = {
    "kadr": ("board", "agent", "tools"),
    "niroo": ("review", "agent", "metrics"),
    "fori": ("broadcast", "agent", "bridge"),
    "ahanroba": ("search", "agent", "tools"),
    "moaref": ("network", "agent", "bridge"),
    "pazira": ("mail", "agent", "tools"),
    "vaght": ("meeting", "agent", "tools"),
    "sohbat": ("talk", "agent", "tools"),
    "tik": ("shield", "agent", "bridge"),
    "tavan": ("review", "agent", "tools"),
    "shafaf": ("billing", "agent", "metrics"),
    "jaryan": ("search", "agent", "bridge"),
    "vitrin": ("gallery", "agent", "tools"),
    "separ": ("lock", "agent", "review"),
    "jooya": ("mail", "agent", "tools"),
    "masir": ("path", "agent", "metrics"),
    "tajrobe": ("people", "agent", "meeting"),
}
STATIC = TEMPLATES.parent / "static"
REFERENCE = STATIC / "reference"
METHODS = {"get", "post", "put", "head", "delete", "patch", "options", "trace"}


def _add(archive: ZipFile, name: str, data: str | bytes) -> None:
    # Generated pages and checked-out assets must not depend on the build clock,
    # checkout order, local permissions or the platform used to extract them.
    entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def build(destination: Path, workspace: Path | None = None) -> None:
    if workspace is not None:
        from product_guides import CONFIG, render, render_directory, repo_name

        missing = [code for code in CONFIG if not (REFERENCE / f"{code}.js").is_file()]
        if missing:
            raise ValueError(f"Missing product references for {missing}")
        for code in CONFIG:
            preview = workspace / repo_name(code) / "docs/images/resana-dark.png"
            if not preview.is_file() or preview.is_symlink():
                raise ValueError(f"Missing dark-mode screenshot for {code}")
    env = Environment(
        loader=FileSystemLoader([TEMPLATES, Path(__file__).parent]),
        autoescape=select_autoescape(),
        undefined=StrictUndefined,
    )
    # The shared icon library also defines the avatar macro.
    env.filters["initial"] = lambda name: name[:1]
    template = env.get_template("guide_index.html")
    products = []
    # a product joins the offline guide once its reference is built
    for product in (p for p in ("core", *ART) if (REFERENCE / f"{p}.js").is_file()):
        source = (REFERENCE / f"{product}.js").read_text().strip()
        payload = json.loads(source.removeprefix("window.ResanaReference(").removesuffix(");"))
        meta = payload["meta"]
        count = sum(method in METHODS for row in payload["doc"]["paths"].values() for method in row)
        meta["totals"] = [len(meta["handbook"]), len(meta.get("workflows") or []), count]
        products.append(meta)
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        assets = {
            "img": {"resana-mark.svg", *(f"{code}-icon.svg" for code in ART)},
            "fonts": {"Estedad.woff2", "Estedad-OFL.txt", "Sora-Latin.woff2", "OFL-Sora.txt"},
            "reference": {
                "index.html",
                "reference.js",
                "reference.css",
                "art.js",
                "core.js",
                *(f"{code}.js" for code in ART),
                *(f"{code}.tools.js" for code in ART),
            },
        }
        for folder, names in assets.items():
            for name in sorted(names):
                file = STATIC / folder / name
                if not file.is_file() or file.is_symlink():
                    raise ValueError(f"Missing documentation asset {folder}/{name}")
                data = file.read_bytes()
                if name == "index.html":
                    flag = b' data-manual="true"' if workspace is not None else b""
                    data = data.replace(b"<html ", b'<html data-offline="true"' + flag + b" ", 1)
                _add(archive, f"Resana/static/{folder}/{name}", data)
        for file in ("section-art.css", "section-art.js", "iso.js"):
            _add(archive, "Resana/static/" + file, (STATIC / file).read_bytes())
        for item in products:
            code = item["id"]
            if workspace is not None:
                preview = workspace / repo_name(code) / "docs/images/resana-dark.png"
                _add(archive, f"Resana/static/previews/{code}.png", preview.read_bytes())
                screen = preview.with_name("workspace.png")
                if not screen.is_file() or screen.is_symlink():
                    raise ValueError(f"Missing workspace screenshot for {code}")
                _add(archive, f"Resana/static/previews/{code}-workspace.png", screen.read_bytes())
                for language in ("en", "fa"):
                    page = render(code, combined=True, locale=language)
                    _add(archive, f"Resana/{code}-{language}.html", page)
                    if code == "core" and language == "fa":
                        _add(archive, "Resana/index.html", render_directory())
                continue
            devices = ART.get(code, ("board", "agent", "bridge"))
            for lang in ("en", "fa"):
                fa = lang == "fa"
                labels = (
                    ("راهنمای امکانات", "گردش کار", "مرجع API")
                    if fa
                    else ("Handbook", "Workflows", "API reference")
                )
                words = {
                    "desk.expand": "بزرگ‌تر" if fa else "Expand",
                    "desk.reduce": "بستن" if fa else "Close",
                    "suite.scene": item["name"][lang],
                }
                base = f"static/reference/index.html?product={code}&lang={lang}&section="
                links = [
                    (key, label, base + part)
                    for key, label, part in zip(
                        (devices[1], devices[0], devices[2]),
                        (labels[1], labels[0], labels[2]),
                        ("workflows", "handbook", "api"),
                        strict=True,
                    )
                ]
                h, w, a = item["totals"]
                if not w:  # a product without playbooks shows no link to an empty list
                    links = links[1:]
                counts = [
                    str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if fa else str(n)
                    for n in ((w, h, a) if w else (h, a))
                ]
                page = template.render(
                    lang=lang,
                    fa=fa,
                    links=links,
                    base=base,
                    counts=counts,
                    t=words.__getitem__,
                    products=products,
                    item=item,
                )
                _add(archive, f"Resana/{code}-{lang}.html", page)
                if code == "core" and fa:
                    _add(archive, "Resana/index.html", page)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--workspace",
        type=Path,
        help="Include interactive tours and screenshots from sibling product repositories",
    )
    args = parser.parse_args()
    build(args.destination, args.workspace)
