"""Opt-in check against a complete, isolated loopback deployment.

Run separately with CORE_TEST_PRODUCT_FLEET=1 and the Core integration dependencies.
Products must use disposable data, point at 127.0.0.1:25190 and listen on the
ports below. The server order is shared with the sandbox startup guide.
"""

import json
import os
import secrets
import string
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import fleet_hiring
import fleet_personal
import fleet_personal_actions
import fleet_recruiting
import fleet_shared
import fleet_talent
import fleet_workflows
import httpx
import pytest
from harness import Core, Person, authorize, new_org, sign_up

from resana_core import scopes
from resana_core.mcp.gateway import Principal
from resana_core.models import User
from resana_core.registry import expand
from resana_core.services import billing, search

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("CORE_TEST_PRODUCT_FLEET") != "1", reason="requires all product APIs"
    ),
]
PRODUCTS = (
    "kadr",
    "pazira",
    "ahanroba",
    "fori",
    "moaref",
    "niroo",
    "vaght",
    "tik",
    "tavan",
    "shafaf",
    "sohbat",
    "vitrin",
    "jooya",
    "jaryan",
    "masir",
    "separ",
    "tajrobe",
)


@pytest.fixture(scope="session")
def core_port() -> int:
    return 25190


@pytest.fixture(scope="session")
def manifests(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return fleet_manifests(tmp_path_factory)


def fleet_manifests(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Retain the registered MCP paths, audiences, tools and grant restrictions.
    manifests = tmp_path_factory.mktemp("fleet")
    source = Path(__file__).resolve().parents[2] / "deploy" / "products"
    assert {p.stem for p in source.glob("*.yaml")} == set(PRODUCTS)
    for port, name in enumerate(PRODUCTS, 25201):
        path = manifests / (name + ".yaml")
        path.write_text(
            expand(
                (source / path.name).read_text(),
                {f"{name.upper()}_API_URL": f"http://127.0.0.1:{port}"},
            )
        )
    return manifests


async def test_core_can_reach_the_installed_product_apis(core: Core) -> None:
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    gateway = core.rt.ai.tools
    registry = await core.rt.registry()
    for port, product in enumerate(PRODUCTS, 25201):
        assert registry.products[product].mcp["url"].rstrip("/") == f"http://127.0.0.1:{port}/mcp"

    owner = await sign_up(core, "Fleet Review")
    org = await new_org(core, owner, "Fleet " + secrets.token_hex(5))
    # The trial does not include MCP. Grant this test org an eligible plan through
    # Core's subscription service. No payment provider or production data is used.
    async with core.rt.sessionmaker() as session, session.begin():
        await billing.change_plan(
            session,
            org_id=org,
            product="fori",
            plan_id="fori-chain",
            actor={"type": "user", "id": owner.user_id},
        )
    # Niroo requires membership in a linked business as well as Core membership.
    token = await authorize(
        core,
        owner.browser,
        "niroo-web",
        "openid profile email niroo.hires:read niroo.settings:write",
    )
    async with httpx.AsyncClient(base_url="http://127.0.0.1:25206") as client:
        created = await client.post(
            "/v1/business",
            headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org},
            json={"name": "Fleet Review", "city": "تهران"},
        )
        assert created.status_code == 201, created.text[:160]
    principal = Principal(
        user_id=owner.user_id,
        org_id=org,
        agent="resana.hire_copilot",
        client_id=core.rt.settings.copilot_client_id,
        scope=" ".join(sorted(scopes.AGENT)),
    )
    assert set(await gateway.used(principal)) == set(PRODUCTS)
    gateway.federation.forget()
    specs = await gateway.tools(principal)
    states = {s.product.id: s for s in await gateway.seen()}
    inventory: dict[str, dict[str, object]] = {}
    for name in PRODUCTS:
        observed = states[name]
        inventory[name] = {
            "up": observed.up,
            "listed": len(gateway.federation.cached(name) or []),
            "visible": sum(spec.product == name for spec in specs),
            "declared": len(observed.product.tools),
            "unnamed": observed.unnamed,
            "missing": observed.missing,
            "changed": observed.changed,
        }
    print("FLEET_INVENTORY", json.dumps(inventory, sort_keys=True), flush=True)

    query = "ساندباکس " + secrets.token_hex(6)
    results = await search.products(gateway, principal, query)
    print(
        "FLEET_SEARCH",
        json.dumps({k: results[k] for k in ("searched", "silent", "without")}),
        flush=True,
    )
    interview = await gateway.call(principal, "sohbat.list_interviews", {"status": "open"})
    print("FLEET_INTERVIEWS", interview.status, interview.error, flush=True)
    for name, state in states.items():
        assert state.up, name
        assert not state.unnamed, name
        assert not state.changed, name
        # The isolated test stack disables execution of arbitrary code.
        assert state.missing == (("run_code_snippet",) if name == "tavan" else ()), name
    assert {s.product for s in specs} >= set(PRODUCTS)
    assert not results["silent"]
    assert set(results["searched"]) == {
        p for p in PRODUCTS if registry.products[p].tools.get(search.TOOL) == "read"
    }
    assert results["without"] == []
    assert not results["found"]
    assert interview.status == "ok"
    assert isinstance(interview.result["items"], list)

    # Search real private records through Core, including totals beyond the
    # preview limit. A cached catalogue must not keep access after uninstall.
    personal = await authorize(
        core,
        owner.browser,
        "vitrin-web",
        "openid profile email vitrin.resumes:read vitrin.resumes:write",
    )
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:25212", headers={"Authorization": f"Bearer {personal}"}
    ) as client:
        ids = set()
        for number in range(search.EACH + 1):
            saved = await client.post(
                "/v1/resumes", json={"title": f"رزومهٔ شركت‌های نمونه ۱۲ — {number}"}
            )
            assert saved.status_code == 201, saved.text[:120]
            ids.add(saved.json()["id"])
        term = "شرکتهای نمونه 12"
        matched = await search.products(gateway, principal, term, only="vitrin")
        (group,) = matched["found"]
        assert group["total"] == search.EACH + 1
        assert len(group["items"]) == search.EACH
        for item in group["items"]:
            assert item["id"] in ids
            assert item["link"].endswith("/resumes/" + item["id"])
        sample = group["items"][0]
        opened = await client.get("/v1/resumes/" + sample["id"])
        assert opened.status_code == 200
    params = {"q": term, "org": org, "kind": "product:vitrin", "lang": "fa"}
    page = await owner.browser.get("/search", params=params)
    assert page.status_code == 200
    assert sample["link"] in page.text
    removed = await core.http.delete(
        f"/platform/v1/orgs/{org}/products/vitrin", headers=owner.auth()
    )
    assert removed.status_code == 204
    assert "vitrin" not in await gateway.used(principal)
    denied = await owner.browser.get("/search", params=params)
    assert denied.status_code == 200
    assert sample["id"] not in denied.text
    await owner.browser.aclose()


async def _organization(core: Core, name: str) -> tuple[Person, str, Principal]:
    owner = await sign_up(core, name)
    org = await new_org(core, owner, "Workspace " + secrets.token_hex(5))
    async with core.rt.sessionmaker() as session, session.begin():
        # Both accounts get identical eligibility. A mission now needs an active plan.
        for product, plan in (("fori", "fori-chain"), ("ahanroba", "ahanroba-recruiter")):
            await billing.change_plan(
                session,
                org_id=org,
                product=product,
                plan_id=plan,
                actor={"type": "user", "id": owner.user_id},
            )
        user = await session.get_one(User, owner.user_id)
        return owner, org, search.reader(core.rt, user=user, org_id=org)


def _complete(response: dict[str, Any], expected: set[str]) -> dict[str, dict[str, Any]]:
    assert response["without"] == []
    assert not response["silent"], response["silent"]
    assert set(response["searched"]) == set(PRODUCTS)
    groups = {r["product"]: r for r in response["found"]}
    assert groups.keys() == expected
    assert len(response["found"]) == len(expected)
    return groups


async def _private_marker(core: Core) -> str:
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert "OPENROUTER_API_KEY" not in os.environ
    registry = await core.rt.registry()
    for port, product in enumerate(PRODUCTS, 25201):
        assert registry.products[product].mcp["url"].rstrip("/") == f"http://127.0.0.1:{port}/mcp"
    return "review" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(12))


async def _seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    expected: dict[str, str] = {}
    for source in (fleet_hiring, fleet_recruiting, fleet_shared, fleet_personal, fleet_talent):
        added = await source.seed(core, owner, org, marker)
        assert expected.keys().isdisjoint(added)
        assert all(added.values())
        expected.update(added)
        print("FLEET_SEEDED", sorted(added), flush=True)
    assert set(expected) == set(PRODUCTS)
    return expected


@pytest.mark.skipif(
    os.environ.get("CORE_TEST_POPULATED_FLEET") != "1", reason="requires private fixture databases"
)
async def test_workspace_finds_only_the_current_users_visible_records(core: Core) -> None:
    """Both organizations have every app installed. No model, mail or publishing worker runs."""
    marker = await _private_marker(core)
    gateway = core.rt.ai.tools
    registry = await core.rt.registry()
    owner, org, reader = await _organization(core, "Product reader")
    other, other_org, peer = await _organization(core, "Independent reader")
    assert org != other_org
    assert owner.user_id != other.user_id
    try:
        expected = await _seed(core, owner, org, marker)
        # Niroo requires a local business, even to read an empty list.
        token = await authorize(
            core,
            other.browser,
            "niroo-web",
            "openid profile email niroo.hires:read niroo.settings:write",
        )
        async with httpx.AsyncClient(base_url="http://127.0.0.1:25206", trust_env=False) as api:
            created = await api.post(
                "/v1/business",
                headers={"Authorization": f"Bearer {token}", "X-Resana-Org": other_org},
                json={"name": "Other organization", "city": "تهران"},
            )
            assert created.status_code == 201
        gateway.federation.forget()
        await gateway.tools(reader)
        for lang in ("fa", "en"):
            started = time.monotonic()
            result = await search.products(gateway, reader, marker.upper(), locale=lang)
            groups = _complete(result, set(expected))
            elapsed = time.monotonic() - started
            page = await owner.browser.get(
                "/search", params={"org": org, "lang": lang, "kind": "products", "q": marker}
            )
            assert page.status_code == 200
            assert page.text.count('data-result="product:') == len(expected)
            assert page.text.count("data-record-kind=") == len(expected)
            for product, identifier in expected.items():
                group = groups[product]
                assert group["total"] == 1, product
                (item,) = group["items"]
                assert item["id"] == identifier, product
                assert item["title"], product
                link = item["link"]
                home = registry.products[product].public_url
                assert home, product
                assert link.startswith(home.rstrip("/") + "/"), product
                path = urlsplit(link).path
                if lang == "en" and product != "ahanroba":
                    assert path.startswith("/en/"), product
                if lang == "fa" and product in {"ahanroba", "kadr", "niroo"}:
                    assert path.startswith("/fa/"), product
                assert f'data-result="product:{product}:{item["kind"]}:{identifier}"' in page.text
                assert f'href="{link}"' in page.text
            print("FLEET_MATCHED", lang, len(groups), round(elapsed, 3), flush=True)
        # The directory entry is public. Every private job, goal or question must
        # stay out of the second organization's result, even with warm caches.
        outside = await search.products(gateway, peer, marker, locale="fa")
        visible = _complete(outside, {"shafaf"})
        assert visible["shafaf"]["items"][0]["id"] == expected["shafaf"]
        other_page = await other.browser.get(
            "/search", params={"org": other_org, "lang": "en", "kind": "products", "q": marker}
        )
        assert other_page.status_code == 200
        assert other_page.text.count('data-result="product:') == 1
        for name, key in expected.items():
            if name != "shafaf":
                assert key not in other_page.text, name
        print("FLEET_BOUNDARY", len(expected) - 1, "private records withheld", flush=True)
        # Scope the same term to one product at a time. Changing a filter cannot
        # leave another app's private row on screen.
        for name in sorted(expected):
            page = await owner.browser.get(
                "/search",
                params={"org": org, "kind": f"product:{name}", "q": marker, "lang": "en"},
            )
            assert page.status_code == 200
            assert page.text.count('data-result="product:') == 1, name
            assert f'data-result="product:{name}:' in page.text
            assert expected[name] in page.text
        print("FLEET_SCOPED", len(expected), flush=True)
    finally:
        await owner.browser.aclose()
        await other.browser.aclose()


@pytest.mark.skipif(
    os.environ.get("CORE_TEST_POPULATED_FLEET") != "1"
    or os.environ.get("CORE_TEST_GUIDED_FLEET") != "1",
    reason="requires isolated fixtures, all product APIs and the guided workflow opt-in",
)
async def test_guided_workflows_use_the_owners_actual_product_records(core: Core) -> None:
    marker = await _private_marker(core)
    owner, org, _ = await _organization(core, "Workflow owner")
    try:
        seeds = await _seed(core, owner, org, marker)
        owner.token = await authorize(
            core,
            owner.browser,
            core.rt.settings.copilot_client_id,
            redirect=f"{core.base_url}/copilot/callback",
        )
        await fleet_workflows.exercise(core, owner, org, marker, seeds)
    finally:
        await owner.browser.aclose()


@pytest.mark.skipif(
    os.environ.get("CORE_TEST_POPULATED_FLEET") != "1"
    or os.environ.get("CORE_TEST_PERSONAL_FLEET") != "1",
    reason="requires disposable personal accounts and explicit delegated actions opt-in",
)
async def test_personal_actions_and_decisions_round_trip_through_product_apis(core: Core) -> None:
    marker = await _private_marker(core)
    owner, org, _ = await _organization(core, "Personal workflows")
    try:
        seeds = await fleet_personal.seed(core, owner, org, marker)
        owner.token = await authorize(
            core,
            owner.browser,
            core.rt.settings.copilot_client_id,
            redirect=f"{core.base_url}/copilot/callback",
        )
        await fleet_personal_actions.exercise(core, owner, seeds)
    finally:
        await owner.browser.aclose()


@pytest.mark.browser
@pytest.mark.skipif(
    os.environ.get("CORE_TEST_POPULATED_FLEET") != "1"
    or os.environ.get("CORE_TEST_PERSONAL_FLEET") != "1"
    or not os.environ.get("CORE_TEST_CHROMIUM"),
    reason="requires disposable accounts, a real Masir API and the sandbox browser",
)
async def test_library_progress_in_copilot_is_private_and_filterable(core: Core) -> None:
    from test_agents_api import _team

    await _private_marker(core)
    owner, org, (member,) = await _team(core, "recruiter")
    try:
        member.token = await authorize(
            core,
            member.browser,
            core.rt.settings.copilot_client_id,
            redirect=f"{core.base_url}/copilot/callback",
        )
        await fleet_personal_actions.library_browser(core, member, owner, org)
    finally:
        await member.browser.aclose()
        await owner.browser.aclose()


@pytest.mark.browser
@pytest.mark.skipif(
    os.environ.get("CORE_TEST_POPULATED_FLEET") != "1"
    or os.environ.get("CORE_TEST_PERSONAL_FLEET") != "1"
    or not os.environ.get("CORE_TEST_CHROMIUM"),
    reason="requires a disposable opportunity, assisted application and sandbox browser",
)
async def test_application_tracker_uses_the_real_jooya_records_and_links(core: Core) -> None:
    marker = await _private_marker(core)
    owner, org, _ = await _organization(core, "Application tracker")
    try:
        owner.token = await authorize(
            core,
            owner.browser,
            core.rt.settings.copilot_client_id,
            redirect=f"{core.base_url}/copilot/callback",
        )
        await fleet_personal_actions.tracker_browser(core, owner, org, marker)
    finally:
        await owner.browser.aclose()
