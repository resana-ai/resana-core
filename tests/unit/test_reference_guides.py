"""The handbook and API viewer knows every product, and the offline guide copes with each of them."""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "src/resana_core/web/static/reference"
PRODUCTS = sorted(p.stem for p in (ROOT / "deploy/products").glob("*.yaml"))


@pytest.fixture
def guides() -> ModuleType:
    spec = importlib.util.spec_from_file_location("guides", ROOT / "scripts/offline_guides.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalogue(product: str) -> dict[str, object]:
    source = (REFERENCE / f"{product}.js").read_text(encoding="utf-8").strip()
    found: dict[str, object] = json.loads(
        source.removeprefix("window.ResanaReference(").removesuffix(");")
    )
    return found


@pytest.mark.parametrize("product", PRODUCTS)
def test_every_product_has_its_reference_in_the_viewer(product: str) -> None:
    viewer = (REFERENCE / "reference.js").read_text(encoding="utf-8")
    # The menu and the script loader share one product-to-file map.
    pairs = re.findall(r'([a-z0-9_]+):\s*\[\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\]', viewer)
    assert sorted(pairs) == sorted((p, f"{p}.js", f"{p}.tools.js") for p in PRODUCTS)
    assert (REFERENCE / f"{product}.js").is_file()
    assert (REFERENCE / f"{product}.tools.js").is_file()
    meta = _catalogue(product)["meta"]
    assert isinstance(meta, dict)
    assert meta["id"] == product


def test_core_reference_covers_approval_paging_and_job_imports() -> None:
    reference = _catalogue("core")
    doc = reference["doc"]
    meta = reference["meta"]
    assert isinstance(doc, dict)
    assert isinstance(meta, dict)
    paths = doc["paths"]
    listing = paths["/platform/v1/approvals"]["get"]
    assert {"actionable", "before", "limit"} <= {p["name"] for p in listing["parameters"]}
    assert "/platform/v1/job-search/imported/{job_id}" in paths
    assert "/platform/v1/usage/reservations" in paths
    assert "before" in dict(meta["tools"])["list_approvals"]["parameters"]["properties"]
    assert "waiting" in {guide["id"] for guide in meta["handbook"]}
    oauth = doc["components"]["securitySchemes"]["oauth2"]
    assert "localhost" not in json.dumps(oauth)


def test_the_offline_guide_takes_products_without_workflows(
    guides: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "reference"
    folder.mkdir()
    (folder / "index.html").write_text("<html lang=en></html>", encoding="utf-8")
    for product, workflows in (("core", "some"), ("vitrin", "empty"), ("masir", "none")):
        found = _catalogue(product)
        meta = found["meta"]
        assert isinstance(meta, dict)
        if workflows == "none":
            meta.pop("workflows", None)
        elif workflows == "empty":
            meta["workflows"] = []
        text = f"window.ResanaReference({json.dumps(found)});"
        (folder / f"{product}.js").write_text(text, encoding="utf-8")
    monkeypatch.setattr(guides, "REFERENCE", folder)
    guides.build(tmp_path / "guide.zip")
    with ZipFile(tmp_path / "guide.zip") as archive:
        names = set(archive.namelist())
        assert len(names) == len(archive.infolist())
        for entry in archive.infolist():
            assert entry.date_time == (1980, 1, 1, 0, 0, 0)
            assert entry.external_attr >> 16 == 0o100644
        guides.build(tmp_path / "again.zip")
        assert (tmp_path / "guide.zip").read_bytes() == (tmp_path / "again.zip").read_bytes()
        for product, shown in (("core", True), ("vitrin", False), ("masir", False)):
            for lang in ("en", "fa"):
                assert f"Resana/{product}-{lang}.html" in names
                page = archive.read(f"Resana/{product}-{lang}.html").decode()
                assert ("section=workflows" in page) is shown, product
                assert "section=handbook" in page
                assert "section=api" in page


@pytest.mark.parametrize("product", ["core", *PRODUCTS])
def test_tool_reference_names_match_registered_contracts(product: str) -> None:
    import yaml

    from resana_core.mcp import actions
    from resana_core.mcp.core_tools import CORE_TOOLS

    meta = _catalogue(product)["meta"]
    assert isinstance(meta, dict)
    tools = meta["tools"]
    assert isinstance(tools, dict), "The viewer must use tool names, never numeric list offsets"
    if product == "core":
        expected = {t.spec.tool: t.spec.tool_class for t in [*CORE_TOOLS, *actions.tools()]}
        details = tools
    else:
        manifest = yaml.safe_load((ROOT / "deploy/products" / f"{product}.yaml").read_text())
        expected = manifest["tools"]
        source = (REFERENCE / f"{product}.tools.js").read_text().strip()
        public = json.loads(source.removeprefix("window.ResanaToolSchema=").removesuffix(";"))
        assert public["product"] == product
        details = public["tools"]
    gated = set(meta.get("requires_activation", []))
    assert gated <= tools.keys()
    assert tools.keys() - gated <= details.keys() <= tools.keys()
    regular = {name: spec["class"] for name, spec in details.items() if name not in gated}
    assert regular == {k: v for k, v in expected.items() if k not in gated}
    for name, spec in details.items():
        assert spec["description"].strip(), name
        assert isinstance(spec["parameters"], dict), name
        assert spec["class"] == (tools[name]["class"] if product == "core" else tools[name])
    doc = _catalogue(product)["doc"]
    assert isinstance(doc, dict)
    assert "servers" not in doc


@pytest.mark.parametrize("product", ["core", *PRODUCTS])
def test_workflow_guides_match_their_agent_and_supported_briefs(product: str) -> None:
    """A copied request should use the same agent, inputs and permission gates as the UI."""
    import yaml

    from resana_core.agents import guidance

    builtin = ROOT / "src/resana_core/agents/builtin"
    expected = {}
    for kind in ("hire", "talent"):
        actor = yaml.safe_load((builtin / f"{kind}_copilot.yaml").read_text())
        for task in actor["playbooks"]:
            tools = [step["tool"] for step in task.get("steps", [])]
            if not tools or (
                product != "core" and not any(t.startswith(product + ".") for t in tools)
            ):
                continue
            assert task["id"] not in expected
            expected[task["id"]] = (actor["id"], task, tools)
    meta = _catalogue(product)["meta"]
    assert isinstance(meta, dict)
    plans = meta["workflows"]
    assert len(plans) == len(expected)
    assert {entry["id"] for entry in plans} == set(expected)
    for entry in plans:
        agent, task, steps = expected[entry["id"]]
        assert entry["inputs"] == task.get("inputs", [])
        assert entry["steps"] == steps
        assert entry["agent"] == agent
        assert entry["guidance"] is guidance.supports(agent, task["id"])
        assert entry["model"] is bool(task.get("prompt"))
        assert entry["title"]["en"].strip()
        assert entry["title"]["fa"].strip()


@pytest.fixture
def publisher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("publisher", ROOT / "scripts/build_reference.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("path", ["/internal", "/internal/sync", "/v1/internal/jobs"])
def test_public_catalogue_refuses_internal_operations(
    publisher: ModuleType, tmp_path: Path, path: str
) -> None:
    schema: dict[str, object] = {
        "paths": {"/v1/internal-candidates": {"get": {}}, path: {"post": {}}}
    }
    product = "sohbat"
    (tmp_path / f"{product}.json").write_text(json.dumps(schema))
    output = tmp_path / "output"
    with pytest.raises(ValueError, match="internal operation"):
        publisher.pack(tmp_path, output, [product])
    assert not output.exists()


def test_talent_catalogue_checked_before_copy(
    publisher: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(publisher, "TALENT", {"vitrin": "apps/web"})
    source = tmp_path / "core"
    source.mkdir()
    (source / "reference.css").write_text("")
    monkeypatch.setattr(publisher, "SOURCE", source)
    web = tmp_path / "vitrin/apps/web/public/reference"
    web.mkdir(parents=True)
    data: dict[str, object] = {"doc": {"paths": {"/v1/internal/jobs": {"get": {}}}}}
    (web / "catalog.js").write_text("window.ResanaReference(" + json.dumps(data) + ");\n")
    with pytest.raises(ValueError, match="internal operation"):
        publisher.talent(tmp_path)
    assert not (source / "vitrin.js").exists()


@pytest.mark.parametrize("product", ["core", *PRODUCTS])
def test_published_operations_are_public(product: str, publisher: ModuleType) -> None:
    doc = _catalogue(product)["doc"]
    assert isinstance(doc, dict)
    publisher.check_public_paths(product, doc)
    publisher.check_public_paths(product, {"paths": {"/v1/internal-candidates": {"get": {}}}})


def _old_guide(workspace: Path, key: str) -> tuple[Path, Path, Path]:
    core = workspace / "resana-core-temp/src/resana_core/web/static/reference" / f"{key}.js"
    app = "manager" if key == "fori" else "web"
    root = workspace / f"{key}-temp/apps" / app
    copy = root / "public/reference/catalog.js"
    menu = root / "src/components/feature-chapters.ts"
    original = _catalogue(key)
    meta = original["meta"]
    assert isinstance(meta, dict)
    meta["handbook"] = []
    for dest in (core, copy, menu):
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text("window.ResanaReference(" + json.dumps(original) + ");\n")
    return core, copy, menu


@pytest.mark.parametrize("key", ["kadr", "fori", "shafaf", "sohbat", "tavan", "tik", "vaght"])
def test_refresh_updates_only_the_handbook_and_its_menu(
    publisher: ModuleType, tmp_path: Path, key: str
) -> None:
    core, copy, menu = _old_guide(tmp_path, key)
    publisher.refresh_guides(tmp_path, [key])
    assert core.read_bytes() == copy.read_bytes()
    body = core.read_text().removeprefix("window.ResanaReference(").removesuffix(");\n")
    result = json.loads(body)
    expected = _catalogue(key)
    meta = expected["meta"]
    assert isinstance(meta, dict)
    guides = json.loads((ROOT / f"scripts/guides/{key}.json").read_text())
    meta["handbook"] = guides
    assert result == expected
    source = menu.read_text()
    assert source.startswith("export const") == (key == "kadr")
    literal = source.split("export const chapters = ")[1].removesuffix(" as const;\n")
    if key not in {"kadr", "fori"}:
        # Check each line before parsing the quoted values, including Persian text.
        assert literal.count("  },\n") == len(guides)
        for field in ("id", "en", "fa"):
            assert literal.count(f"\n    {field}: ") == len(guides)
        literal = re.sub(r"(?m)^    (id|en|fa): ", r'    "\1": ', literal)
        literal = re.sub(r",\n( *[}\]])", r"\n\1", literal)
    assert json.loads(literal) == [
        {"id": guide["id"], "en": guide["en"][0], "fa": guide["fa"][0]} for guide in guides
    ]
    snapshot = {entry: entry.read_bytes() for entry in (core, copy, menu)}
    publisher.refresh_guides(tmp_path, [key])
    assert all(entry.read_bytes() == contents for entry, contents in snapshot.items())


@pytest.mark.parametrize("problem", ["drift", "wrong product", "internal operation", "wrapper"])
def test_refresh_rejects_drift_before_changing_any_files(
    publisher: ModuleType, tmp_path: Path, problem: str
) -> None:
    earlier = _old_guide(tmp_path, "fori")
    core, copy, menu = _old_guide(tmp_path, "kadr")
    if problem == "drift":
        copy.write_text(copy.read_text() + " ")
    elif problem == "wrong product":
        core.write_bytes(earlier[0].read_bytes())
        copy.write_bytes(core.read_bytes())
    elif problem == "wrapper":
        core.write_text("alert(1);" + core.read_text())
        copy.write_bytes(core.read_bytes())
    else:
        raw = _catalogue("kadr")
        raw["doc"] = {"paths": {"/internal/jobs": {}}}
        core.write_text("window.ResanaReference(" + json.dumps(raw) + ");\n")
        copy.write_bytes(core.read_bytes())
    snapshot = {entry: entry.read_bytes() for entry in (*earlier, core, copy, menu)}
    with pytest.raises(ValueError, match=re.escape(problem)):
        publisher.refresh_guides(tmp_path, ["fori", "kadr"])
    assert all(entry.read_bytes() == contents for entry, contents in snapshot.items())


def test_core_refresh_needs_no_standalone_checkout(publisher: ModuleType, tmp_path: Path) -> None:
    ref = tmp_path / "resana-core-temp/src/resana_core/web/static/reference"
    ref.mkdir(parents=True)
    core = ref / "core.js"
    value = _catalogue("core")
    meta = value["meta"]
    assert isinstance(meta, dict)
    meta["handbook"] = []
    core.write_text(publisher.reference_script(value))
    publisher.refresh_guides(tmp_path, ["core"])
    meta["handbook"] = json.loads((ROOT / "scripts/guides/core.json").read_text())
    assert core.read_text() == publisher.reference_script(value)
    assert not (tmp_path / "core-temp").exists()


@pytest.mark.parametrize("missing", ["en", "fa"])
def test_handbook_requires_complete_translations(
    publisher: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    guides = tmp_path / "scripts/guides"
    guides.mkdir(parents=True)
    item = {
        "id": "jobs",
        "en": ["Jobs", "Find", "Open", "Read"],
        "fa": ["شغل", "ببین", "باز کن", "بخوان"],
    }
    del item[missing]
    (guides / "core.json").write_text(json.dumps([item]))
    monkeypatch.setattr(publisher, "ROOT", tmp_path)
    with pytest.raises(ValueError, match=f"Incomplete guide core/jobs/{missing}"):
        publisher.handbook("core")
