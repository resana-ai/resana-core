"""A checkout and the extracted bundle should lead to the same public reference."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = {p.stem for p in (ROOT / "deploy/products").glob("*.yaml")} | {"core"}


@pytest.fixture(scope="module")
def guide() -> ModuleType:
    spec = importlib.util.spec_from_file_location("walkthrough", ROOT / "scripts/product_guides.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_registered_products_and_core_have_distinct_entry_points(guide: ModuleType) -> None:
    assert set(guide.CONFIG) == PRODUCTS
    assert len({guide.repo_name(code) for code in PRODUCTS}) == len(PRODUCTS)
    for spec in guide.CONFIG.values():
        assert spec["port"] in spec["host_ports"]
        assert sorted(set(spec["host_ports"])) == spec["host_ports"]
    # These products are intended to run together with a single external Core.
    connected = [spec for spec in guide.CONFIG.values() if spec["group"] in ("Core", "Talent")]
    ports = [port for spec in connected for port in spec["host_ports"]]
    assert len(ports) == len(set(ports))


@pytest.mark.parametrize("code", sorted(PRODUCTS))
def test_reference_events_are_preserved_in_both_directions(guide: ModuleType, code: str) -> None:
    data = guide.describe(code)
    assert data["api"]
    assert data["run"]
    assert len(data["tour"]) == 3
    meta = guide.reference(code)["meta"]
    for key in ("publishes", "consumes"):
        assert data[key] == (meta.get("events", {}).get(key) or [])
    assert data["webhooks"] == (meta.get("webhook_events") or [])
    assert all(
        isinstance(event, str)
        for group in ("publishes", "consumes", "webhooks")
        for event in data[group]
    )
    html = guide.render(code, combined=False)
    assert "images/resana-dark.png" in html
    assert "../" + guide.viewer(code) + "/index.html" in html
    manual = (
        "../README.md#install"
        if code in {"jaryan", "masir", "jooya"}
        else ("from-source.md" if code in {"ahanroba", "kadr", "pazira"} else "getting-started.md")
    )
    assert f'href="{manual}"' in html
    for lang in ("en", "fa"):
        page = guide.render(code, combined=True, locale=lang)
        assert f"static/previews/{code}.png" in page
        assert "static/reference/index.html" in page
        assert "../README.md" not in page
        assert f'href="{manual}"' not in page


def test_directory_matches_the_published_reference(guide: ModuleType) -> None:
    data = guide.directory()
    assert {item["id"] for item in data} == PRODUCTS
    for product in data:
        assert product["icon"].endswith(".svg")
        assert (ROOT / "src/resana_core/web/static/img" / product["icon"]).is_file()
        reference = guide.describe(product["id"])
        assert product["name"] == reference["name"]
        assert product["guides"] == reference["guides"]
        assert product["api"] == reference["api"]
        assert product["tools"] == reference["tools"]
        assert set(product["events"]) == {
            (direction, value)
            for direction in ("consumes", "publishes", "webhooks")
            for value in reference[direction]
        }
        assert all(row[0] for row in product["flows"])
    page = guide.render_directory()
    assert "static/iso.js" in page
    assert "https://" not in page.split('<script id="directory-data"', 1)[0]
    assert "../README.md" not in page
    assert 'id="lookup"' in page


@pytest.mark.parametrize("code", sorted(PRODUCTS))
def test_complete_localized_manual_and_served_assets(guide: ModuleType, code: str) -> None:
    data = guide.describe(code)
    book = data["book"]
    expected = guide.reference(code)["meta"]["handbook"]
    assert [chapter["id"] for chapter in data["chapters"]] == [r["id"] for r in expected]
    assert len(expected) >= 10
    assert set(book["peers"]) <= PRODUCTS - {code}
    assert any(flow["id"] == book["flow"] for flow in data["flows"])
    for pair in (book[k] for k in ("hook", "prompt", "checkpoint", "connect", "example")):
        assert all(pair)
        assert len(pair) == 2
    for row in data["chapters"]:
        en, fa = row["tip"]
        assert len(en) > 36
        assert len(fa) > 24
        assert not any("\u0600" <= c <= "\u06ff" for c in en)
        assert any("\u0600" <= c <= "\u06ff" for c in fa)
    ops = data["ops"]
    assert ops["chart"] == ("resana-core" if code == "core" else code)
    assert "api" in ops["components"]
    assert "--check" in ops["check"]
    assert "resana_apply" not in ops["check"]
    assert "helm template " in ops["render"]
    assert "upgrade" not in ops["render"]
    assert "ci/minimal-values.yaml" not in ops["apply"]
    for hosted in (False, True):
        html = guide.render(code, combined=False, hosted=hosted)
        assert "workspace.png" in html
        assert 'id="chapters"' in html
        assert 'href="#kubernetes"' in html
        assert 'href="#ai"' in html
        if hosted:
            assert "<style>" not in html
            assert "<script>" not in html
            assert 'src="manual.js"' in html
            assert 'href="manual.css"' in html
            assert "README.md" not in html
            assert "index.html" in html
            assert 'id="manual"' not in html
        else:
            assert 'id="manual"' in html
            assert 'href="manual.css"' not in html
    combined = guide.render(code, combined=True, locale="fa")
    assert f"static/previews/{code}-workspace.png" in combined
    assert 'id="switch"' in combined
    assert 'href="../README.md"' not in combined


def test_kubernetes_planner_uses_the_same_requests_as_the_helm_renders(guide: ModuleType) -> None:
    rows = guide.describe("core")["ops"]["capacity"]
    assert set(rows) == PRODUCTS
    for code in PRODUCTS:
        ops = guide.operations_for(code)
        assert rows[code]["chart"] == ops["chart"]
        assert rows[code]["group"] == guide.CONFIG[code]["group"]
        assert rows[code]["single"]["pods"] == sum(
            int(u["enabled"]) for u in ops["resources"].values()
        )
        for key in ("pods", "milliCPU", "memoryMiB"):
            assert rows[code]["maximum"][key] >= rows[code]["minimum"][key]
        if code != "core":
            assert ops["capacity"] == {code: rows[code]}

    # A deliberate change to the charts calls for a fresh comparison with Helm.
    assert [sum(row["single"][key] for row in rows.values()) for key in ("pods", "milliCPU")] == [
        99,
        16_500,
    ]
    assert sum(row["minimum"]["pods"] for row in rows.values()) == 193
    assert sum(row["minimum"]["milliCPU"] for row in rows.values()) == 33_900
    assert sum(row["single"]["memoryMiB"] for row in rows.values()) == 24_640
    assert sum(row["minimum"]["memoryMiB"] for row in rows.values()) == 48_160


@pytest.mark.parametrize(
    ("field", "value"), [("cpu", None), ("memory", "1banana"), ("replicas", -1)]
)
def test_missing_resources_are_never_silently_counted_as_zero(
    guide: ModuleType, field: str, value: object
) -> None:
    unit = {"cpu": "150m", "memory": "1Gi", "replicas": 2, "enabled": True, "scaling": False}
    with pytest.raises(ValueError, match="worker"):
        guide.request_totals({"worker": {**unit, field: value}})


def test_planner_can_model_a_paused_autoscaler(guide: ModuleType) -> None:
    jobs = {
        "optional": {"enabled": False},
        "queue": {
            "enabled": True,
            "cpu": "0.25",
            "memory": "0.5Gi",
            "replicas": 2,
            "scaling": True,
            "minimum": 0,
            "maximum": 5,
        },
    }
    assert guide.request_totals(jobs) == {
        "single": {"pods": 1, "milliCPU": 250, "memoryMiB": 512},
        "minimum": {"pods": 0, "milliCPU": 0, "memoryMiB": 0},
        "maximum": {"pods": 5, "milliCPU": 1250, "memoryMiB": 2560},
    }


def test_infrastructure_guide_uses_only_a_checked_inventory(guide: ModuleType) -> None:
    count = 0
    for code in PRODUCTS:
        ops = guide.operations_for(code)
        preview = ops["cloud"]["baseline"]
        assert set(preview) == {"chart", "kube_version", "kinds", "total"}
        assert preview["chart"] == ops["chart"]
        assert preview["kube_version"] == "1.35.0"
        assert preview["total"] == sum(preview["kinds"].values())
        assert all(type(value) is int and value > 0 for value in preview["kinds"].values())
        assert preview["kinds"]["Deployment"] == ops["capacity"][code]["single"]["pods"]
        count += preview["total"]
        for name, commands in ops["cloud"]["engines"].items():
            assert commands["preview"].endswith(f"preview {name} --kube-version 1.35.0")
            assert 'test "$NAMESPACE" != "$STATE_NAMESPACE"' in commands["prepare"]
    assert count == 823
