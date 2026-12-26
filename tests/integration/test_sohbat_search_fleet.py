"""Verify shipped recruiter metadata search and a Core registry that omits it."""

import os
from pathlib import Path

import fleet_shared
import pytest
from harness import Core
from test_product_fleet import _organization, _private_marker, fleet_manifests
from test_product_fleet import core_port as core_port

from resana_core.errors import ProblemError
from resana_core.services import search

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        any(
            os.environ.get(name) != "1"
            for name in (
                "CORE_TEST_PRODUCT_FLEET",
                "CORE_TEST_POPULATED_FLEET",
                "CORE_TEST_SOHBAT_SEARCH",
            )
        ),
        reason="requires a private Sohbat instance with metadata search",
    ),
]


@pytest.fixture(scope="session")
def opted_in() -> bool:
    # Give each Core registry its own database, cache and signing keys.
    choice = os.environ["CORE_TEST_SOHBAT_SCOPE"]
    assert choice in {"product_only", "both"}
    return choice == "both"


@pytest.fixture(scope="session")
def manifests(tmp_path_factory: pytest.TempPathFactory, opted_in: bool) -> Path:
    directory = fleet_manifests(tmp_path_factory)
    path = directory / "sohbat.yaml"
    source = path.read_text()
    anchor = "  search_records: read\n"
    assert source.count(anchor) == 1
    if not opted_in:
        path.write_text(source.replace(anchor, ""))
    return directory


async def test_sohbat_search_returns_only_the_callers_interview_metadata(
    core: Core, opted_in: bool, manifests: Path
) -> None:
    marker = await _private_marker(core)
    title = f"{marker} ری‌اکت ۱۲"
    owner, org, reader = await _organization(core, "Private recruiter")
    other, other_org, peer = await _organization(core, "Other recruiter")
    gateway = core.rt.ai.tools
    try:
        await fleet_shared._interview(core, owner, org, title)
        assert (manifests / "sohbat.yaml").is_file()
        tools = (await core.rt.registry()).products["sohbat"].tools
        assert tools.get(search.TOOL) == ("read" if opted_in else None)
        if not opted_in:
            with pytest.raises(ProblemError) as refused:
                await search.products(gateway, reader, marker, only="sohbat")
            assert refused.value.status == 422
            for lang in ("fa", "en"):
                page = await owner.browser.get(
                    "/search",
                    params={
                        "org": org,
                        "kind": "product:sohbat",
                        "q": marker,
                        "lang": lang,
                    },
                )
                assert page.status_code == 200
                assert 'data-result="product:' not in page.text
                assert title not in page.text
            return
        identifiers = set()
        for lang, term in (("fa", marker + " ري‌اكت 12"), ("en", marker.upper())):
            result = await search.products(gateway, reader, term, only="sohbat", locale=lang)
            assert result["searched"] == ["sohbat"]
            assert result["without"] == result["silent"] == []
            [group] = result["found"]
            assert group["product"] == "sohbat"
            assert group["total"] == len(group["items"]) == 2
            assert {item["kind"] for item in group["items"]} == {"kit", "interview"}
            page = await owner.browser.get(
                "/search",
                params={
                    "org": org,
                    "kind": "product:sohbat",
                    "q": term,
                    "lang": lang,
                },
            )
            assert page.status_code == 200
            assert page.text.count('data-result="product:sohbat:') == 2
            for item in group["items"]:
                assert set(item) == {"id", "kind", "title", "note", "link"}
                kind, identifier = item["kind"], item["id"]
                assert item["title"] == title
                assert item["note"] == {"kit": "published", "interview": "open"}[kind]
                prefix = "/en" if lang == "en" else ""
                assert item["link"] == f"http://localhost:3800{prefix}/org/{kind}s/{identifier}"
                assert f'href="{item["link"]}"' in page.text
                assert f'data-result="product:sohbat:{kind}:{identifier}"' in page.text
                identifiers.add(identifier)
            assert "access@example.test" not in page.text
            assert "Private fleet" not in page.text
            unseen = await search.products(gateway, peer, term, only="sohbat", locale=lang)
            assert unseen == {"searched": ["sohbat"], "without": [], "silent": [], "found": []}
            unrelated = await other.browser.get(
                "/search",
                params={
                    "org": other_org,
                    "kind": "product:sohbat",
                    "q": term,
                    "lang": lang,
                },
            )
            assert unrelated.status_code == 200
            assert all(i not in unrelated.text for i in identifiers)
        assert len(identifiers) == 2
    finally:
        await owner.browser.aclose()
        await other.browser.aclose()
