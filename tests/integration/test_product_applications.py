"""A product hands a consented referral to an organization's job (POST /applications), and only
an open job takes one: once the job is paused or closed, Core answers 409 ``job_not_open``."""

import json
import secrets
from typing import Any

from harness import Core, Person, new_org, service, sign_up
from sqlalchemy import select
from test_company_verification import _national_id

from resana_core.kit.events import CloudEvent
from resana_core.models import MarketApplication, OutboxEvent
from resana_core.workers import events

V1 = "/platform/v1"


async def _refer(
    core: Core, moaref: dict[str, str], org: str, job_id: str, candidate: Person
) -> Any:
    grant = await core.http.post(
        f"{V1}/grants",
        json={"subject": candidate.user_id, "audience": org, "purpose": "moaref.referral"},
        headers={**moaref, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert grant.status_code == 201, grant.text
    return await core.http.post(
        f"{V1}/applications",
        json={
            "org_id": org,
            "job_id": job_id,
            "candidate_user_id": f"user:{candidate.user_id}",
            "grant_id": grant.json()["id"],
            "note": "Worked with her for three years.",
        },
        headers={**moaref, "Idempotency-Key": secrets.token_hex(8)},
    )


async def test_applications_reach_only_open_jobs(core: Core, staff: Person) -> None:
    owner = await sign_up(core, "Referral Owner")
    org = await new_org(core, owner, f"Referral Works {secrets.token_hex(2)}")
    asked = await core.http.post(
        f"{V1}/orgs/{org}/verification",
        json={"legal_name": "Referral Works PJS", "national_id": _national_id()},
        headers=owner.auth(org),
    )
    assert asked.status_code == 201, asked.text
    decided = await core.http.post(
        f"{V1}/admin/orgs/{org}/verification", json={"approve": True}, headers=staff.auth()
    )
    assert decided.status_code == 200, decided.text
    kadr = await service(core, "kadr", org)
    moaref = await service(core, "moaref-api", org)
    external = f"ref-{secrets.token_hex(4)}"
    published = await core.http.post(
        f"{V1}/jobs",
        json={
            "external_id": external,
            "title": "Backend engineer",
            "description_fa": "Build and run the services our customers rely on, full time.",
            "city": "Tehran",
        },
        headers=kadr,
    )
    assert published.status_code == 201, published.text
    job_id = published.json()["id"]
    salary_search = await core.http.get(
        f"{V1}/search/jobs",
        params={"q": "Backend engineer", "fields": "salary", "per_page": 50},
        headers=await service(core, "niroo-api", org),
    )
    assert salary_search.status_code == 200, salary_search.text[:120]
    indexed = next(row for row in salary_search.json()["items"] if row["id"] == job_id)
    assert indexed["posted_at"]
    assert indexed["salary_min"] is None
    assert indexed["salary_max"] is None
    assert "description_fa" not in indexed
    assert "url" not in indexed
    posting = await core.http.get(
        f"{V1}/search/jobs",
        params={"q": "Backend engineer", "fields": "salary, posting", "per_page": 50},
        headers=await service(core, "jooya-api"),
    )
    visible = next(row for row in posting.json()["items"] if row["id"] == job_id)
    assert (
        visible["description_fa"] == "Build and run the services our customers rely on, full time."
    )
    assert visible["url"].endswith(f"/jobs/{job_id}")
    assert visible["salary_min"] is None
    assert "questions" not in visible
    assert set(visible) - set(indexed) == {"description_fa", "description_en", "url"}

    first = await _refer(core, moaref, org, job_id, await sign_up(core, "Open Referral"))
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "submitted"

    # Only the receiving product on the right tenant and topic can advance a referral.
    app_id = first.json()["id"]

    def change(product: str, tenant: str | None) -> CloudEvent:
        return CloudEvent(
            source=f"urn:resana:{product}",
            type=f"{product}.application.stage_changed",
            tenantid=tenant,
            data={
                "application_id": "external-12",
                "resana_application_id": app_id,
                "core_status": "interview",
            },
        )

    for topic, event in [
        ("fori.application", change("fori", org)),
        ("kadr.application", change("kadr", None)),
        ("kadr.application", change("kadr", "other-workspace")),
        ("fori.application", change("kadr", org)),
    ]:
        await events.handle(core.rt, topic, event)
    async with core.rt.sessionmaker() as session:
        row = await session.get(MarketApplication, app_id)
        assert row
        assert row.status == "submitted"
        assert row.product_ref != "external-12"

    good = change("kadr", org)
    await events.handle(core.rt, "kadr.application", good)
    await events.handle(core.rt, "kadr.application", good)
    async with core.rt.sessionmaker() as session:
        row = await session.get(MarketApplication, app_id)
        assert row
        assert row.status == "interview"
        assert row.product_ref == "external-12"
        assert sum(item["status"] == "interview" for item in row.timeline) == 1

    # The applicant sees the interview's time and the offer's last day, and nothing else of either.
    def kadr_event(kind: str, /, **data: Any) -> CloudEvent:
        return CloudEvent(source="urn:resana:kadr", type=f"kadr.{kind}", tenantid=org, data=data)

    interview = {
        "interview_id": "iv-9", "application_id": "external-12", "job_id": external,
        "resana_application_id": app_id, "kind": "panel with the CTO, doubts about her English",
        "starts_at": "2027-01-10T09:30:00+03:30",
    }  # fmt: skip
    await events.handle(
        core.rt,
        "kadr.application",
        kadr_event("interview.scheduled", **interview, status="scheduled"),
    )  # another topic: refused
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(MarketApplication, app_id)).step == {}
    for state in ("scheduled", "rescheduled", "rescheduled"):
        await events.handle(
            core.rt, "kadr.interview", kadr_event("interview.scheduled", **interview, status=state)
        )
    async with core.rt.sessionmaker() as session:
        row = await session.get_one(MarketApplication, app_id)
        assert row.step == {
            "kind": "interview", "state": "rescheduled", "starts_at": "2027-01-10T06:00:00+00:00",
        }  # fmt: skip
        assert row.status == "interview"
        sent = await session.scalars(
            select(OutboxEvent).where(OutboxEvent.key == app_id).order_by(OutboxEvent.id)
        )
        told = [
            e.payload["data"]
            for e in sent
            if e.payload.get("type") == "core.application.status_changed"
        ]
        assert [d.get("step", {}).get("state") for d in told] == [None, "scheduled", "rescheduled"]
        assert "English" not in json.dumps(told)
    offer = {
        "offer_id": "of-1",
        "application_id": "external-12",
        "expires_at": "2027-01-20T12:00:00Z",
    }
    await events.handle(core.rt, "kadr.offer", kadr_event("offer.sent", **offer))
    moved = await core.http.post(
        f"{V1}/applications/{app_id}/status", json={"status": "offer"}, headers=kadr
    )
    assert moved.json() == {"changed": True}, moved.text
    async with core.rt.sessionmaker() as session:
        row = await session.get_one(MarketApplication, app_id)
        assert (
            row.step["respond_by"] == "2027-01-20T12:00:00+00:00"
        )  # kept: it is this stage's step
    noted = await core.http.post(
        f"{V1}/applications/{app_id}/status",
        json={"status": "offer", "step": {"kind": "offer", "state": "sent", "respond_by": "soon"}},
        headers=kadr,
    )
    assert noted.status_code == 422
    closed = await core.http.post(
        f"{V1}/applications/{app_id}/status", json={"status": "rejected"}, headers=kadr
    )
    assert closed.json() == {"changed": True}
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(MarketApplication, app_id)).step == {}

    for status in ("paused", "closed"):
        changed = await core.http.patch(
            f"{V1}/jobs/{job_id}", json={"status": status}, headers=kadr
        )
        assert changed.status_code == 200, changed.text
        # by Core's job id and by the product's own id alike
        for named in (job_id, external):
            late = await _refer(core, moaref, org, named, await sign_up(core, "Late Referral"))
            assert late.status_code == 409, late.text
            problem = late.json()
            assert problem["type"].endswith("job_not_open")
            assert problem["job_status"] == status
