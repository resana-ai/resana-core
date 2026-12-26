"""Only the selected participant can see and approve verified Tajrobe details."""

from typing import Any

import httpx
import pytest

from resana_core.mcp.gateway import Principal
from resana_core.mcp.tajrobe_review import Review, SlotUnavailableError, matches, resolve
from resana_core.models import AgentToolCall, Approval

pytestmark = pytest.mark.anyio

OFFER = "11111111-1111-1111-1111-111111111112"
URL = "https://tajrobe.test"
BASE: dict[str, Any] = dict(
    action="book_session",
    target=OFFER,
    user_id="u",
    org_id="o",
    mentor_id="11111111-1111-1111-1111-111111111111",
    mentor="Mentor",
    title="Roadmap",
    price_toman=400_000,
    minutes=30,
    start="2027-01-04T13:30:00Z",
)
ARGS = {"offering_id": OFFER, "start": "2027-01-04T17:00:00+03:30", "goal": "private goal"}
ACTION = "tajrobe.book_session"


async def lookup(
    terms: dict[str, Any], *, url: str = URL, status: int = 200, args: dict[str, Any] = ARGS
) -> Review | None:
    def route(request: httpx.Request) -> httpx.Response:
        import json

        assert request.url == URL + "/v1/agent/review"
        assert request.headers["Authorization"] == "Bearer one"
        assert request.headers["X-Resana-Org"] == "o"
        assert json.loads(request.content) == {
            "action": "book_session",
            "target": OFFER,
            "start": ARGS["start"],
        }
        return httpx.Response(status, json=terms, headers={"Location": "https://elsewhere.test"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(route), follow_redirects=True
    ) as http:
        return await resolve(
            http,
            api_url=url,
            mcp_url=URL + "/mcp/",
            token="one",
            user_id="u",
            org_id="o",
            action=ACTION,
            args=args,
        )


@pytest.mark.parametrize(
    "alter",
    [
        {"org_id": "other"},
        {"user_id": "other"},
        {"target": BASE["mentor_id"]},
        {"action": "cancel_session"},
        {"start": "2027-01-04T13:31:00Z"},
        {"price_toman": -1},
        {"mentor": "\u202e"},
        {"title": ""},
        {"minutes": None},
        {"extra": "unknown"},
    ],
)
async def test_unrelated_or_malformed_record_fails_closed(alter: dict[str, Any]) -> None:
    assert await lookup(BASE | alter) is None


async def test_delegation_never_follows_links_or_other_origins() -> None:
    for status in (302, 403, 404, 409, 503):
        assert await lookup(BASE, status=status) is None
    for url in ("https://other.test", "file:///tmp/local", "https://tajrobe.test?url=other"):
        assert await lookup(BASE, url=url) is None
    assert await lookup(BASE, args=ARGS | {"start": "2027-01-04T17:00"}) is None


async def test_only_a_verified_booking_conflict_reports_an_unavailable_slot() -> None:
    with pytest.raises(SlotUnavailableError):
        await lookup({"code": "slot_unavailable"}, status=409)
    assert await lookup({"code": "unverified"}, status=409) is None
    assert await lookup({"code": "slot_unavailable"}, status=403) is None
    assert await lookup({"code": "slot_unavailable"}, status=503) is None


async def test_cancellation_uses_the_mcp_session_id_and_verified_refund() -> None:
    def route(request: httpx.Request) -> httpx.Response:
        import json

        assert json.loads(request.content) == {"action": "cancel_session", "target": OFFER}
        return httpx.Response(
            200,
            json=BASE
            | {
                "action": "cancel_session",
                "code": "B32",
                "refund_toman": 200_000,
                "role": "mentee",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as http:
        review = await resolve(
            http,
            api_url=URL,
            mcp_url=URL + "/mcp/",
            token="one",
            user_id="u",
            org_id="o",
            action="tajrobe.cancel_session",
            args={"session_id": OFFER, "reason": "personal"},
        )
    assert review
    assert "B32" in review.summary()["fa"]
    assert "200,000 toman" in review.summary()["en"]
    assert "personal" not in review.summary()["en"]


async def test_verified_terms_bind_original_approval_and_principal() -> None:
    review = await lookup(BASE)
    assert review
    summary = review.summary()
    assert "Roadmap" in summary["fa"]
    assert "17:00 Tehran" in summary["en"]
    assert "\u20662027-01-04 17:00\u2069 تهران" in summary["fa"]
    assert "400,000 toman" in summary["en"]
    assert "Mentor" in summary["en"]
    person = Principal(user_id="u", org_id="o", agent="helper", client_id="resana-core")
    call = AgentToolCall(
        id="t",
        org_id="o",
        tool=ACTION,
        approval_id="a",
        result={"review": review.fingerprint(ARGS)},
    )
    card = Approval(
        id="a",
        status="approved",
        tool_call_id="t",
        org_id="o",
        action=ACTION,
        agent=person.agent,
        subject_only=True,
        on_behalf_of="u",
        summary_i18n=summary,
        payload=ARGS,
    )
    assert matches(review, card, call, person, ACTION, ARGS)
    assert not matches(None, card, call, person, ACTION, ARGS)
    assert not matches(review, card, call, person, ACTION, ARGS | {"goal": "A different goal"})
    changed = await lookup(BASE | {"price_toman": 450_000})
    assert not matches(changed, card, call, person, ACTION, ARGS)
    card.edited_payload = ARGS
    assert not matches(review, card, call, person, ACTION, ARGS)
    card.edited_payload = None
    person.org_id = "other"
    assert not matches(review, card, call, person, ACTION, ARGS)
