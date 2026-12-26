"""What production is built from: every foreign image by version and digest, every product named."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
FILES = [
    ROOT / "Dockerfile",
    *sorted((ROOT / "deploy/production").rglob("*Dockerfile")),
    *(
        ROOT / f"compose.coolify.{n}.yaml"
        for n in ["production", "data", "search", "monitor", "storage"]
    ),
]
PINNED = re.compile(r"^\S*[a-z0-9/-]+(:[\w.-]*\d[\w.-]*)?@sha256:[0-9a-f]{64}$")


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_images_carry_a_digest(path: Path) -> None:
    """An image that is not published yet has no digest: whatever stands for it stops here."""
    text = path.read_text()
    args = dict(re.findall(r"(?m)^ARG (\w+)=(\S+)", text))
    stages = set(re.findall(r"(?m)^FROM \S+ AS (\w+)", text))
    for image in re.findall(r"(?m)^\s*(?:FROM|image:) (\S+)", text):
        named = re.sub(r"\$\{(\w+)\}", lambda m: args[m[1]], image)
        assert named in stages or PINNED.match(named), f"{path.name}: {named} has no digest"


def test_the_check_after_a_start_opens_the_page_of_every_product() -> None:
    script = (ROOT / "deploy/production/check.py").read_text()
    listed = script.split("PRODUCTS = (")[1].split(")")[0]
    named = set(re.findall(r"[a-z]+", listed))
    assert named == {p.stem for p in (ROOT / "deploy/products").glob("*.yaml")}
