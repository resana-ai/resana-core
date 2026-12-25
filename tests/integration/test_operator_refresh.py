"""Operator decisions survive product registration, retries and file reloads."""

import pytest
from harness import Core

from resana_core import registry
from resana_core.models import Plan
from resana_core.services import products

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_vitrin_registration_keeps_internal_and_staff_grants(core: Core) -> None:
    settings = core.rt.settings
    configured = registry.load_file(registry.manifest_dir(settings) / "vitrin.yaml")
    expected = [s.name for s in configured.scope_specs() if s.agent]
    external = {s.name for s in configured.scope_specs() if s.agent and s.outside}
    assert set(expected) - external == {
        "vitrin.facts:read",
        "vitrin.facts:write",
        "vitrin.imports:write",
    }
    # v1 clients omit staff flags and assistant-only boundaries on refresh.
    names = [*configured.scope_names(), "vitrin.export_v2:read"]
    legacy = {
        "scopes": [{"name": key, "description_en": "Updated caption"} for key in names],
        "agent_scopes": names,
    }
    async with core.rt.sessionmaker() as session:
        for i in range(4):
            if i % 2 == 0:
                row = await products.register(
                    session, settings, product_id="vitrin", client_product="vitrin", manifest=legacy
                )
            else:
                row = await registry.apply(session, configured, settings, source="file")
            assert set(row.agent_scopes) == set(expected)
            assert set(registry.outside_scopes(row)) == external
            rules = {s.name: s for s in registry.parse_manifest(row.manifest).scope_specs()}
            assert rules["vitrin.ops:read"].staff_only
            caption = rules["vitrin.facts:read"].description
            assert caption
            assert caption.en == "Updated caption"
            assert not rules["vitrin.export_v2:read"].agent


@pytest.mark.parametrize(
    ("product", "size", "guarded", "action"),
    [
        ("vitrin", 76, "add_career_fact", "critical"),
        ("jooya", 60, "prepare_application", "write"),
    ],
)
async def test_approved_personal_tool_classes_survive_refresh(
    core: Core, product: str, size: int, guarded: str, action: str
) -> None:
    settings = core.rt.settings
    installed = registry.load_file(registry.manifest_dir(settings) / f"{product}.yaml")
    assert len(installed.tools) == size
    assert installed.tools[guarded] == action
    outdated = {
        "name": {"en": product.title(), "fa": installed.name.fa},
        "tools": {guarded: "read", "unreviewed_tool": "write"},
    }
    async with core.rt.sessionmaker() as session:
        for _ in range(2):
            row = await products.register(
                session, settings, product_id=product, client_product=product, manifest=outdated
            )
            assert row.tools == installed.tools
            assert registry.parse_manifest(row.manifest).tools == installed.tools
            after = await registry.apply(session, installed, settings, source="file")
            assert after.tools == installed.tools


async def test_approved_kadr_catalogue_survives_an_old_registration(core: Core) -> None:
    settings = core.rt.settings
    spec = registry.load_file(registry.manifest_dir(settings) / "kadr.yaml")
    legacy = {
        "name_en": "Kadr",
        "limits": {"ai_screenings_month": {"kind": "count"}},
        "plans": [
            {"id": "kadr-free", "limits": {"ai_screenings_month": 9999}, "default": True},
            {"id": "kadr-team", "price_month_irr": 42},
        ],
        "status_map": {"interviewing": "scheduled"},
    }
    async with core.rt.sessionmaker() as session:
        for i in range(3):
            if i == 0:
                row = await products.register(
                    session, settings, product_id="kadr", client_product="kadr", manifest=legacy
                )
            else:
                row = await registry.apply(session, spec, settings, source="file")
            assert row.status_map["interviewing"] == "scheduled"
            assert row.limits["ai_screenings_month"]["unit"] == "ai_screening"
            assert (await session.get_one(Plan, "kadr-free")).limits["ai_screenings_month"] == 100
            assert (await session.get_one(Plan, "kadr-team")).price_month_irr == 39_000_000
