"""Each worked example and its reference links should match the installed product."""

import importlib
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = {p.stem for p in (ROOT / "deploy/products").glob("*.yaml")} | {"core"}


@pytest.fixture(scope="module")
def manual() -> ModuleType:
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "scripts"))
        return importlib.import_module("product_guides")


@pytest.mark.parametrize("product", sorted(PRODUCTS))
def test_examples_for_each_feature(manual: ModuleType, product: str) -> None:
    data = manual.describe(product)
    paths = {f"{method} {path}" for method, path, _ in data["api"]}
    names = {name for _, name, _ in data["tools"]}
    scenarios = [chapter["case"] for chapter in data["chapters"]]
    assert all(scenarios)
    assert len(scenarios) == len(data["guides"])
    assert any(s["api"] for s in scenarios)
    for example in scenarios:
        assert set(example["api"]) <= paths
        assert set(example["tools"]) <= names
    for index in (0, 1):
        assert len({s["example"][index] for s in scenarios}) == len(scenarios)
        assert len({s["check"][index] for s in scenarios}) == len(scenarios)


@pytest.mark.parametrize(
    ("key", "bad_value"),
    [
        ("api", ["GET /does-not-exist"]),
        ("api", ["DELETE /platform/v1/entitlements"]),
        ("tools", ["jooya.list_members"]),
        ("example", ["One language"]),
        ("check", ["Check the second record", ""]),
        ("check", ["یک", "دو"]),
        ("example", ["A detailed example", "no translation here"]),
        ("tools", ["list_members", "list_members"]),
    ],
)
def test_bad_chapter_examples_stop_publication(
    manual: ModuleType, key: str, bad_value: list[str]
) -> None:
    valid = {
        "api": ["GET /platform/v1/entitlements"],
        "tools": ["list_members"],
        "example": ["Open the hiring team’s roster.", "فهرست اعضای تیم استخدام را باز کنید."],
        "check": ["Compare the member identifiers.", "شناسهٔ اعضا را بسنجید."],
    }
    with pytest.raises(ValueError, match="core/members"):
        manual.checked_case("core", "members", {**valid, key: bad_value})
