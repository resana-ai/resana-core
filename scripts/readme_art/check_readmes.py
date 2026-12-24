"""Check every shipped README and the visual inventory selected for release.

Use a clean checkout for each repository, or a directory of exported READMEs
and their assets. Image receipts refer to the original, reviewed bytes.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

EXCLUDED = {".venv", ".git", "node_modules", ".next", ".cache", "site-packages", "venv", "vendor"}
LOCALIZED = re.compile(
    r"(?:/guide/fa/|(?:[/.\\_-]fa|/persian)(?:-on-dark)?\.(?:md|svg|gif|png|webp|html|jpe?g)\b"
    r"|/fa/|(?:^|[/\x60])banner\.svg\b|copilot-(?:demo|approval|welcome|rules|automation)-en-light\.)",
    re.I,
)
IMAGES = re.compile(
    r"""!\[[^\]\n]*\]\(\s*<?([^)\s>]+)|<(?:img|source)\s+[^>]*?\b(?:srcset|src)=["']([^"']+)""",
    re.I,
)
IMAGE_LINK = re.compile(
    r"""(?:\]\(|href=['"])([^\s)'"]+\.(?:svg|png|gif|jpe?g|webp))(?:\)|['"])""", re.I
)
TEXT = re.compile(
    r"[\u0600-\u06ff\u0750-\u077f\u0870-\u08ff\ufb50-\ufdff\ufe70-\ufeff\U0001ee00-\U0001eeff]"
)
README = re.compile(r"readme(?:\.[a-z.-]+)?$", re.I)


def forbidden(content):
    content = re.sub(r"\\u([a-fA-F0-9]{4})", lambda m: chr(int(m[1], 16)), content)
    return TEXT.search(unicodedata.normalize("NFKC", html.unescape(unquote(content))))


def inventory(root: Path, *, text_only: bool = False):
    issues, pictures, count = [], {}, 0
    for file in sorted(root.rglob("[Rr][Ee][Aa][Dd][Mm][Ee]*")):
        if not file.is_file() or not README.fullmatch(file.name):
            continue
        rel = file.relative_to(root)
        if EXCLUDED.intersection(rel.parts):
            continue
        count += 1
        source = file.read_text(encoding="utf-8-sig")
        if forbidden(source):
            issues.append(f"{rel} contains non-English script")
        if LOCALIZED.search(source):
            issues.append(f"{rel} references localized or retired artwork")
        embeds = {m[1] or m[2] for m in IMAGES.finditer(source)}
        for image in sorted(embeds | set(IMAGE_LINK.findall(source))):
            url = urlparse(image)
            if url.scheme or url.netloc:
                if image in embeds:
                    issues.append(f"{rel} embeds an unverifiable remote illustration")
                continue
            path = (file.parent / unquote(url.path)).resolve()
            if not path.is_relative_to(root):
                issues.append(f"{rel} has an invalid image reference")
                continue
            key = path.relative_to(root).as_posix()
            if text_only:
                pictures[key] = ""
                continue
            if not path.is_file():
                issues.append(f"{rel} is missing {key}")
                continue
            data = path.read_bytes()
            if path.suffix.lower() == ".svg" and forbidden(data.decode("utf-8-sig")):
                issues.append(f"{key} contains non-English script")
            pictures[key] = hashlib.sha256(data).hexdigest()
    if count == 0:
        issues.append("No READMEs found")
    return count, pictures, issues


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    p.add_argument("--text-only", action="store_true")
    p.add_argument("--reviewed", type=Path)
    p.add_argument("--inventory", type=Path, help="Write a candidate list for visual review")
    args = p.parse_args()
    count, images, issues = inventory(args.workspace.resolve(), text_only=args.text_only)
    if args.inventory:
        args.inventory.write_text(json.dumps(images, sort_keys=True, indent=2) + "\n")
    if args.reviewed:
        if args.text_only:
            p.error("Image checks require the files")
        reviewed = json.loads(args.reviewed.read_text())
        for key in sorted(images.keys() | reviewed.keys()):
            if reviewed.get(key) != images.get(key):
                issues.append(f"{key} needs visual review")
    for issue in issues:
        print("CHECK", issue)
    print(f"{count} READMEs, {len(images)} images, {len(issues)} issues")
    raise SystemExit(bool(issues))
