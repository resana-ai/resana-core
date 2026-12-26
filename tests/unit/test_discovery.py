"""A discovery provider must never control a navigation target or choose a write tool."""

from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr

from resana_core.errors import ProblemError
from resana_core.services import discovery
from resana_core.settings import Settings


def test_provider_links_encode_international_search_terms() -> None:
    query = "پایتون + C# & R/SQL"
    links = discovery.links(query)
    assert parse_qs(urlsplit(links["linkedin"]).query) == {"keywords": [query]}
    assert parse_qs(urlsplit(links["x"]).query) == {"q": [query], "f": ["live"]}
    assert "%2F" in links["jobvision"]


@pytest.mark.parametrize(
    "url",
    [
        "http://jobinja.ir/jobs/2",
        "https://jobinja.ir.example.org/",
        "https://jobinja.ir@elsewhere.org",
        "https://jobvision.ir/jobs/2",
        "javascript:open()",
        "//jobinja.ir/jobs",
    ],
)
def test_only_active_official_listings_are_linked(url: str) -> None:
    job = {"title": "پایتون", "url": "https://jobinja.ir/jobs/1"}
    result = discovery.cards(
        "jobinja", {"jobs": [job, {**job, "url": url}, {**job, "expired": True}]}
    )
    assert [card["url"] for card in result] == [job["url"]]


@pytest.mark.anyio
async def test_opt_in_sources() -> None:
    config = Settings(market_stdio=[], market_mcp_urls={}, x_bearer_token=None, _env_file=None)
    for source in discovery.TOOLS:
        result = await discovery.search(config, source, "Database", {})
        assert result["status"] == "not_connected"
        assert not result["items"]
    for source in ("linkedin", "x"):
        result = await discovery.search(config, source, "Database", {})
        assert result["status"] == "open_source"
        assert not result["items"]
    config.market_mcp_urls = {"ponisha": SecretStr("http://localhost")}
    assert (await discovery.search(config, "ponisha", "Database", {}))["status"] == "unavailable"


@pytest.mark.anyio
async def test_research_limits_disclosure_and_capabilities() -> None:
    config = Settings(_env_file=None)
    with pytest.raises(ProblemError, match="research operation"):
        await discovery.research(config, "jobvision", "jj_search_jobs", {})
    for term in ["person@example.test", "09123456789", "https://example.test/profile"]:
        with pytest.raises(ProblemError, match="public"):
            await discovery.research(config, "jobvision", "jv_search", {"keyword": term})
        with pytest.raises(ProblemError, match="public"):
            await discovery.search(config, "x", term, {})
