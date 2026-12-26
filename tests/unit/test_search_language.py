"""Only the browser's known record pages opt in to workspace language routing."""

import pytest

from resana_core.registry import ProductEntry
from resana_core.services.search import _records

ORIGIN = "https://product.example.test"


def result(product: str, kind: str, link: str, locale: str | None = "en") -> str | None:
    entry = ProductEntry(
        id=product,
        name={"fa": product, "en": product},
        public_url=ORIGIN,
        api_url=None,
        mcp={},
        scopes=[],
        publishes=[],
        consumes=[],
        public_data=[],
        tools={},
        agents=[],
    )
    item = {"id": "row_1", "kind": kind, "title": "Sample", "url": link}
    items = _records(entry, {"items": [item]}, locale=locale)["items"]
    return str(items[0]["link"]) if items else None


@pytest.mark.parametrize(
    ("product", "kind", "route"),
    [
        ("fori", "branch", "branches/row_1"),
        ("moaref", "referral_job", "jobs/row_1"),
        ("pazira", "onboarding", "new-hires/row_1"),
        ("tik", "verification_request", "requests/row_1"),
        ("sohbat", "interview", "org/interviews/row_1"),
        ("sohbat", "kit", "org/kits/row_1"),
        ("tavan", "assessment", "org/assessments/row_1"),
        ("tavan", "test", "tests/word-skills"),
        ("vaght", "booking", "app/bookings/row_1"),
        ("vaght", "event_type", "app/event-types/row_1"),
        ("shafaf", "company", "companies/research"),
        ("shafaf", "role", "salaries/team-lead"),
        ("niroo", "hire", "hires/row_1"),
        ("kadr", "job", "jobs/row_1"),
        ("ahanroba", "mission", "missions/row_1"),
        ("jooya", "opportunity", "opportunities/row_1"),
        ("masir", "goal", "goals/row_1"),
        ("jaryan", "application", "tracker/row_1"),
        ("vitrin", "resume", "resumes/row_1"),
        ("separ", "case", "cases/row_1"),
        ("separ", "lawyer", "lawyers/row_1"),
        ("tajrobe", "mentor", "mentors/row_1"),
        ("tajrobe", "session", "sessions/row_1"),
        ("tajrobe", "question", "questions/row_1"),
    ],
)
def test_each_record_opens_in_the_workspace_language(product: str, kind: str, route: str) -> None:
    link = f"{ORIGIN}/{route}"
    assert result(product, kind, link, None) == link
    en_path = route if product == "ahanroba" else "en/" + route
    fa_path = "fa/" + route if product in {"niroo", "ahanroba", "kadr"} else route
    assert result(product, kind, link, "en") == f"{ORIGIN}/{en_path}"
    assert result(product, kind, link, "fa") == f"{ORIGIN}/{fa_path}"


@pytest.mark.parametrize(
    "path",
    [
        "/branches/row_1?sig=signed%2Fvalue&same=one&same=two",
        "/branches/row_1#proof",
        "/branches/row_1/confirm",
        "/branches/other",
        "/fa/branches/row_1",
        "/en/branches/row_1",
        "/branches/row%5F1",
        "/invitations/row_1",
        "/api/branches/row_1",
    ],
)
def test_leave_unfamiliar_localized_and_opaque_routes_intact(path: str) -> None:
    assert result("fori", "branch", ORIGIN + path) == ORIGIN + path


@pytest.mark.parametrize(
    "path",
    ["/cases/another", "/cases/row_1/file", "/cases/row_1?attachment=1", "/fa/cases/row_1"],
)
def test_indirect_or_already_localized_case_urls_are_unchanged(path: str) -> None:
    assert result("separ", "case", ORIGIN + path) == ORIGIN + path


def test_mismatched_origin_or_unknown_routes_cannot_opt_in() -> None:
    link = ORIGIN + "/branches/row_1"
    assert result("fori", "branch", "https://elsewhere.example/branches/row_1") is None
    assert result("fori", "branch", ORIGIN + ".other.test/branches/row_1") is None
    assert result("fori", "branch", ORIGIN + "\\/branches/row_1") is None
    assert result("fori", "branch", link, "..") == link
    assert result("unregistered", "branch", link) == link
    assert result("fori", "other", link) == link
