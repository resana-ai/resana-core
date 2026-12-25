"""The public product theme never grants access to an organization's private profile."""

import re
from datetime import UTC, datetime

import pytest
from harness import Core, new_org, sign_up

from resana_core.api.v1_identity import _brand_tokens
from resana_core.models import Org

PATH = "/platform/v1/public/orgs/{org}/appearance"


async def test_only_an_active_verified_organization_can_publish_theme_tokens(core: Core) -> None:
    owner = await sign_up(core, "Theme Owner")
    try:
        org = await new_org(core, owner, "Private Profile", install=False)
        path = PATH.format(org=org)
        missing = await core.http.get(PATH.format(org="org_unknown"))
        assert missing.status_code == 404
        async with core.rt.sessionmaker.begin() as session:
            company = await session.get(Org, org)
            assert company is not None
            company.brand_color = "#0f766e"
            company.settings = {"private": "never public"}
        unverified = await core.http.get(path)
        assert unverified.status_code == 404
        assert "Private Profile" not in unverified.text
        async with core.rt.sessionmaker.begin() as session:
            company = await session.get(Org, org)
            assert company is not None
            company.verified_at = datetime.now(UTC)
        branded = await core.http.get(path)
        assert branded.status_code == 200
        assert branded.headers["cache-control"] == "public, max-age=300"
        assert set(branded.json()) == {"apply_brand", "tokens"}
        assert branded.json()["apply_brand"] is True
        tokens = branded.json()["tokens"]
        assert set(tokens) == {"light", "dark"}
        assert tokens["light"]["accent_strong"] == "#0F766E"
        assert tokens["dark"]["accent_soft"] == "rgb(15 118 110 / 0.16)"
        assert "Private Profile" not in branded.text
        assert "never public" not in branded.text
        for color, enabled in ((None, True), ("#123;abc", True), ("#0F766E", False)):
            async with core.rt.sessionmaker.begin() as session:
                company = await session.get(Org, org)
                assert company is not None
                company.brand_color = color
                company.settings = {"workspace": {"apply_brand": enabled}}
            response = await core.http.get(path)
            assert response.status_code == 200
            assert response.json() == {"apply_brand": False, "tokens": None}
        async with core.rt.sessionmaker.begin() as session:
            company = await session.get(Org, org)
            assert company is not None
            company.deleted_at = datetime.now(UTC)
        assert (await core.http.get(path)).status_code == 404
    finally:
        await owner.browser.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("org", ["too.long", "org_bad;css", "A" * 65])
async def test_public_org_ids_match_the_product_allowlist(core: Core, org: str) -> None:
    assert (await core.http.get(PATH.format(org=org))).status_code == 422


def _contrast(color: str, surface: str) -> float:
    def luminance(value: str) -> float:
        def linear(channel: int) -> float:
            x = channel / 255
            return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

        r, g, b = map(linear, bytes.fromhex(value[1:]))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    low, high = sorted([luminance(color), luminance(surface)])
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(
    "color", ["#FFFFFF", "#000000", "#808080", "#FACC15", "#0369A1", "#6D28D9"]
)
def test_token_colors_are_safe_for_css_and_readable_in_both_themes(color: str) -> None:
    pair = _brand_tokens(color)
    for shade, background in ((pair.light, "#F6F6F6"), (pair.dark, "#1B1B1B")):
        assert set(shade.model_dump()) == {
            "accent",
            "accent_strong",
            "accent_fg",
            "accent_soft",
            "on_accent",
        }
        for value in (shade.accent, shade.accent_strong, shade.accent_fg, shade.on_accent):
            assert re.fullmatch(r"#[0-9A-F]{6}", value)
        assert re.fullmatch(r"rgb\(\d{1,3} \d{1,3} \d{1,3} / 0\.1[26]\)", shade.accent_soft)
        assert _contrast(shade.accent_strong, shade.on_accent) >= 4.5
        assert _contrast(shade.accent_fg, background) >= 4.5
        assert _contrast(shade.accent, background) >= 3.0
