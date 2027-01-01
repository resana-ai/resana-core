"""Gate the published project introductions and both text versions of the reader."""

import importlib
import itertools
import re
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = {p.stem for p in (ROOT / "deploy/products").glob("*.yaml")} | {"core"}
SECTIONS = [
    "Start with a real task",
    "AI agents and human review",
    "System design",
    "Install with Docker",
    "Kubernetes and Helm",
    "Ansible release checks",
    "OpenTofu, Terraform and GitOps",
    "Explore the guides",
]


@pytest.fixture(scope="module")
def repository() -> ModuleType:
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "scripts"))
        return importlib.import_module("repository_guides")


def test_assignment_and_examples_cover_the_same_products(repository: ModuleType) -> None:
    assert set(repository.EXAMPLES) == PRODUCTS == set(repository.CONFIG)
    assert set(repository.SCENARIOS) == PRODUCTS
    assert len({s[1] for s in repository.SCENARIOS.values()}) == len(PRODUCTS)
    assert len(set(repository.logo(code).split("/mark.svg")[0] for code in PRODUCTS)) > 1
    assert len({repository.name(code) for code in PRODUCTS}) == len(PRODUCTS)
    for data in repository.EXAMPLES.values():
        assert len(data) == 7
        assert all(str(value).strip() for value in data)


@pytest.mark.parametrize("code", sorted(PRODUCTS))
def test_readme_separates_maintenance_notes_and_illustrates_the_task(
    repository: ModuleType, code: str
) -> None:
    engineering = "## What Core owns" if code == "core" else "## Using the API"
    seed = f"# Outdated\n\n{engineering}\n\nA deployment caveat.\n\n![Old](history.png)\n"
    page = repository.home(code, seed)
    assert page == repository.home(code, page)
    assert "A deployment caveat." not in page
    assert "Engineering reference" not in page
    assert "Product architecture, configuration, tests and operating notes" not in page
    assert "#engineering-reference" not in page
    assert repository.START not in page
    assert repository.maintenance(code, seed).count("A deployment caveat.") == 1
    assert "DEVELOPMENT.md" in page
    chips = re.findall(r'<a href="[^"]+"><img src="docs/guide/badges/([\w-]+)\.svg"', page)
    assert len(chips) == len(set(chips)) == 20
    assert {key + ".svg" for key in chips} == set(repository.badges(repository.describe(code)))
    screenshots = [
        "resana-dark",
        "workspace",
        "workflow",
        "detail",
        "assistant-guide",
        "manual-dark",
    ]
    opening = repository.OPENINGS[code]
    if "page" in opening:
        screenshots.insert(4, "page")
        screenshots.insert(6, "context")
        for field in ("heading", "advice", "page", "context"):
            assert opening[field] in page
    if opening.get("workspace_position") == "before_page":
        screenshots.remove("workspace")
        screenshots.insert(screenshots.index("page"), "workspace")
        assert page.index(f"### {opening['heading']}") < page.index("docs/images/workspace.png")
    if code == "kadr":
        screenshots.insert(screenshots.index("detail") + 1, "spreadsheet")
        screenshots.insert(screenshots.index("page") + 1, "interview-guide")
        screenshots.insert(screenshots.index("assistant-guide") + 1, "automation")
    assert "Interactive manual (open from checkout)" in page
    assert set(opening["shot_topics"]) == set(screenshots) - {
        "resana-dark",
        "assistant-guide",
        "manual-dark",
    }
    chapters = {row["id"] for row in repository.describe(code)["chapters"]}
    for shot, topic in opening["shot_topics"].items():
        assert shot in screenshots
        assert topic in chapters
        text = opening[shot]
        caption = f"**[{text}](docs/guide/en/features.md#topic-{topic})**"
        assert f"{caption}\n\n![{text}](docs/images/{shot}.png)" in page
    assert "https://github.com/orgs/resana-ai/packages" in page
    assert "Download the release package" in page
    positions = [page.index(f"docs/images/{key}.png") for key in screenshots]
    assert positions == sorted(positions)
    assert min(b - a for a, b in itertools.pairwise(positions)) >= 125
    assert opening["intro"] in page.split("<picture>")[0]
    assert len(opening["intro"].split()) >= 27
    assert opening["workflow"] in page
    assert opening["detail"] in page
    for label in ("features", "interfaces", "agents", "kubernetes"):
        assert f"docs/guide/badges/{label}.svg" in page
    assert "docs/guide/figures/guide-" in page
    assert "docs/guide/figures/ai.svg" in page
    assert "docs/guide/figures/kubernetes.svg" in page
    for callout in ("TIP", "NOTE", "WARNING", "IMPORTANT", "CAUTION"):
        assert f"> [!{callout}]" in page
    assert f"### {repository.SCENARIOS[code][0]}" in page
    assert repository.SCENARIOS[code][1] in page
    steps = {item["id"] for item in repository.describe(code)["tour"]}
    assert steps == set(repository.CHECKS[code])
    for text in repository.CHECKS[code].values():
        assert text in page
        assert len(text) < 125
    assert "](docs/releases.md)" in page
    assert "history.png" not in page
    assert "guide-fa.png" not in page
    assert repository.ENGLISH.search(page) is None
    assert repository.logo(code) in page
    assert "docs/guide/fa/" not in page
    assert "docs/images/journey.gif" in page
    assert 'media="(prefers-reduced-motion: reduce)"' in page
    assert 'srcset="docs/images/journey.png"' in page
    assert "docs/images/system-design.png" in page
    assert "docs/architecture/explore.html" in page
    assert "docs/architecture/system.py" in page
    if code == "core":
        assert "docs/images/ecosystem.png" in page
        assert "docs/images/ecosystem.svg" in page
        assert "docs/architecture/ecosystem.py" in page
    assert "docs/architecture/system.json" in page
    for item in ("preview tofu", "preview terraform", "deploy/cloud/Vagrantfile", "Flux"):
        assert item in page
    assert "docs/explore.html?lang=en#kubernetes" in page
    assert "application pods request" in page
    assert page.count("```mermaid") == 2
    assert "flowchart LR" in page
    assert "sequenceDiagram" in page
    assert re.findall(r"^## (.+)$", page.split(repository.START)[0], re.MULTILINE) == SECTIONS
    for shot in repository.SCREENSHOTS:
        assert page.count(f"docs/images/{shot}.png") == 1
    for section in repository.SECTIONS:
        assert f"docs/guide/en/{section}.md" in page


@pytest.mark.parametrize("code", sorted(PRODUCTS))
def test_both_languages_use_real_chapters_and_registered_workflows(
    repository: ModuleType, code: str
) -> None:
    data = repository.describe(code)
    ids = [row["id"] for row in data["chapters"]]
    assert ids
    assert len(ids) == len(set(ids))
    for lang, other in (("fa", "en"), ("en", "fa")):
        pages = {
            section: repository.render_locale(data, section, lang)
            for section in repository.SECTIONS
        }
        for section, page in pages.items():
            assert f"../{other}/{section}.md" in page
            assert page.count("```") % 2 == 0
            assert "<!--" not in page
        for row in data["chapters"]:
            assert pages["features"].count(f'id="topic-{row["id"]}"') == 1
            assert f"?lang={lang}#guide/{row['id']}" in pages["features"]
            assert row["tip"][lang == "fa"] in pages["features"]
            case = row["case"]
            assert case["example"][lang == "fa"] in pages["features"]
            assert case["check"][lang == "fa"] in pages["features"]
            for name in case["api"] + case["tools"]:
                assert f"[`{name}`]" in pages["features"]
        # GitHub shows the Markdown, so every chapter needs a local visual
        # and a readable anchor even without opening the interactive reader.
        for topic in ("docker", "kubernetes", "ansible", "infrastructure", "vagrant", "flux"):
            assert f'id="deploy-{topic}"' in pages["deployment"]
            assert f"deployment.md#deploy-{topic}" in pages["index"]
            assert f"../figures/{topic}.svg" in pages["deployment"]
        for page, topics in {
            "features": ["features", *(f"guide-{slug}" for slug in ids)],
            "interfaces": ["connections", "tools"],
            "agents": ["ai", "access"],
        }.items():
            for topic in topics:
                assert pages[page].count(f"../figures/{topic}.svg") == 1
        if lang == "fa":
            assert "چارت" in pages["deployment"]
            assert "نمودار" not in pages["deployment"]
        for workflow in data["flows"]:
            assert workflow["title"][lang] in pages["agents"]
        assert all(
            value in pages["deployment"]
            for value in (
                "helm",
                "kubectl",
                "ansible-playbook",
                "deploy/cloud/run.py prepare tofu",
                "deploy/cloud/run.py prepare terraform",
                "state.hcl",
                "vagrant validate",
                "vagrant up --provider=qemu",
                "deploy/cloud/run.py flux",
                "describe helmrelease",
            )
        )


def test_invalid_engineering_delimiters_cannot_truncate_a_readme(repository: ModuleType) -> None:
    for text in (
        "title only",
        repository.START,
        repository.STOP + repository.START,
        repository.START * 2 + repository.STOP,
        "## Section\n" + repository.STOP,
    ):
        with pytest.raises(ValueError, match="engineering"):
            repository.clean_engineering("kadr", text)


def test_original_language_is_never_silently_discarded(repository: ModuleType) -> None:
    with pytest.raises(ValueError, match="needs English"):
        repository.home("vitrin", "# Vitrin\n\n## API\n\nنکتهٔ نصب\n")


def test_retired_brand_assets_stay_outside_readmes(repository: ModuleType) -> None:
    legacy = (
        "# Brand\n\n## Art\n\n"
        "| [Legacy](brand/vitrin-logo-fa.svg) | Light |\n"
        "| [Legacy](brand/vitrin-logo-fa-on-dark.svg) | Dark |\n"
        "| [Header](brand/banner.svg) | Banner |\n"
        "| [Mark](brand/vitrin-icon.svg) | Icon |\n"
    )
    generated = repository.home("vitrin", legacy)
    assert "banner.svg" not in generated
    assert "-logo-fa" not in generated
    assert "brand/vitrin-icon.svg" in repository.maintenance("vitrin", legacy)


def test_chart_resource_names_and_scaling_maps(repository: ModuleType, tmp_path: Path) -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "scripts"))
        projection = importlib.import_module("chart_profiles").projection

    folder = tmp_path / repository.repo_name("tajrobe") / "deploy/helm/tajrobe"
    folder.mkdir(parents=True)
    (folder / "Chart.yaml").write_text("name: tajrobe\n")
    values = folder / "values.yaml"
    values.write_text(
        "api: {replicaCount: 2}\nweb: {replicaCount: 3}\nworker: {replicas: 0}\n"
        "autoscaling: {api: {enabled: true}, web: {enabled: false}}\n"
    )
    info = projection(tmp_path, "tajrobe", ["api", "web", "worker"])
    assert [(r["replicas"], r["scaling"]) for r in info["resources"].values()] == [
        (2, True),
        (3, False),
        (0, False),
    ]
    values.write_text(
        "components: {api: {replicas: 1, autoscaling: {enabled: false}}}\n"
        "autoscaling: {api: {enabled: true}}\n"
    )
    api = projection(tmp_path, "tajrobe", ["api"])["resources"]["api"]
    assert (api["replicas"], api["scaling"], api["key"]) == (1, False, "components.api")


def test_chart_profile_preserves_tajrobe_top_level_settings(repository: ModuleType) -> None:
    info = repository.describe("tajrobe")["ops"]["resources"]
    assert info["worker"]["containers"] == ["consumer", "relay", "worker"]
    assert (info["worker"]["cpu"], info["worker"]["memory"]) == ("450m", "384Mi")
    assert {name: (item["replicas"], item["scaling"]) for name, item in info.items()} == {
        "api": (2, True),
        "web": (2, True),
        "worker": (1, False),
    }


def test_guide_reports_both_scale_controllers_and_inactive_workers(repository: ModuleType) -> None:
    worker = repository.describe("ahanroba")["ops"]["resources"]["api-worker"]
    assert (worker["controller"], worker["minimum"], worker["maximum"]) == ("KEDA", 2, 10)
    web = repository.describe("tajrobe")["ops"]["resources"]["web"]
    assert (web["controller"], web["minimum"], web["maximum"]) == ("HPA", 2, 8)
    sandbox = repository.describe("tavan")["ops"]["resources"]["sandbox"]
    assert not sandbox["enabled"]
    assert sandbox["controller"] == "KEDA"
    for code in PRODUCTS:
        for c in repository.describe(code)["ops"]["resources"].values():
            if c["scaling"]:
                assert c["controller"] in ("KEDA", "HPA")
                assert c["minimum"] <= c["replicas"] <= c["maximum"]
            else:
                assert c["controller"] is None


def test_manual_assets_meet_product_publication_requirements() -> None:
    scripts = ROOT / "scripts"
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(scripts))
        styles, _ = importlib.import_module("product_guides").styles_and_script(".")
    assert "/*" not in styles
    viewer = (scripts / "readme_art/explore.html").read_text()
    assert "<!--" not in viewer
    assert "{#" not in viewer


def test_checkout_manual_deep_links_work_without_scripts(repository: ModuleType) -> None:
    guides = importlib.import_module("product_guides")
    data = guides.describe("ahanroba")
    html = guides.render("ahanroba", combined=False)
    edition = html.split('<section class="text-edition"', 1)[-1].split("</section>", 1)[0]
    for page in ("features", "ai", "tools", "access", "connections"):
        assert edition.count(f'id="{page}"') == 1
    for chapter in data["chapters"]:
        slug = chapter["id"]
        assert edition.count(f'id="guide/{slug}"') == 1
        for lang in ("en", "fa"):
            assert f'href="guide/{lang}/features.md#topic-{slug}"' in edition
    for page in ("docker", "kubernetes", "ansible", "infrastructure", "vagrant", "flux"):
        assert edition.count(f'id="{page}"') == 1
        for lang in ("en", "fa"):
            assert f'href="guide/{lang}/deployment.md#deploy-{page}"' in edition
    for opts in ({"combined": True}, {"combined": False, "hosted": True}):
        published = guides.render("ahanroba", **opts)
        assert 'class="text-edition"' not in published
        assert 'href="guide/en/' not in published


def test_badges_show_inventory_and_illustrations_have_no_canvas(repository: ModuleType) -> None:
    data = repository.describe("vitrin")
    assets = repository.badges(data)
    assert len(assets) == 20
    assert str(len(data["tools"])) in assets["tools.svg"]
    assert (
        len({re.search(r'fill="(#[0-9a-fA-F]{6})"', value)[1] for value in assets.values()}) == 20
    )
    for drawing in repository.render_guides([data])["vitrin"].values():
        assert re.search(r'<rect\b[^>]*width="(?:704|100%)"', drawing) is None
