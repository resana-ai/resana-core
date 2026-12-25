"""The user approves the version of the résumé sent to one particular opening."""

import secrets
from urllib.parse import urlsplit

import pytest
from harness import Core, Person, new_org, service, sign_up
from sqlalchemy import select

from resana_core.models import MarketApplication, MarketJob, StoredFile, User
from resana_core.services import files, marketplace

V1 = "/platform/v1"


async def _save(core: Core, who: Person, name: str) -> str:
    async with core.rt.sessionmaker() as db, db.begin():
        user = await db.get_one(User, who.user_id)
        stored = await files.store_bytes(
            db,
            core.rt,
            org_id=None,
            product="core",
            name=name,
            content_type="text/plain",
            data=b"QA CV",
            owner_user_id=user.id,
        )
        user.default_resume_file_id = stored.id
        return stored.id


async def test_preview_is_private_and_has_no_download_url(core: Core) -> None:
    uri = f"{V1}/me/application-resume"
    person = await sign_up(
        core, "Resume owner", client_id="jooya-web", scope="openid email profile core.me:read"
    )
    empty = await core.http.get(uri, headers=person.auth())
    assert empty.status_code == 200
    assert empty.json() == {"resume": None}
    file_id = await _save(core, person, "private.txt")
    view = await core.http.get(uri, headers=person.auth())
    assert "no-store" in view.headers["cache-control"]
    resume = view.json()["resume"]
    assert set(resume) == {"id", "filename", "created_at"}
    assert resume["filename"] == "private.txt"
    assert resume["id"] == file_id
    assert resume["created_at"]
    other = await sign_up(core, "Different application", scope="openid email profile core.me:read")
    assert (await core.http.get(uri, headers=other.auth())).status_code == 403
    assert (await core.http.get(uri, headers=await service(core, "jooya-api"))).status_code == 403


@pytest.mark.anyio
@pytest.mark.parametrize("withdraw", [False, True])
async def test_stale_approval_cannot_disclose_a_different_resume(
    core: Core, withdraw: bool
) -> None:
    person = await sign_up(core, "Candidate Jooya", client_id="jooya-web")
    org = await new_org(core, await sign_up(core, "Hiring Team"), "QA " + secrets.token_hex(5))
    job_id = "mjob_" + secrets.token_hex(9)
    async with core.rt.sessionmaker() as db, db.begin():
        db.add(
            MarketJob(
                id=job_id,
                org_id=org,
                product="kadr",
                external_id=job_id + "ext",
                title="Developer",
                description_fa="توسعه‌دهنده",
                status="published",
            )
        )
    auth = await service(core, "jooya-api", org)

    async def grant(resource: str, with_cv: bool = True) -> str:
        scope = ["profile.basic", "contact"]
        if with_cv:
            scope.append("resume")
        r = await core.http.post(
            f"{V1}/grants",
            json={
                "purpose": "application",
                "org_id": org,
                "user_id": person.user_id,
                "resource": resource,
                "scope": scope,
            },
            headers={**auth, "Idempotency-Key": secrets.token_hex(12)},
        )
        assert r.status_code == 201, r.text
        return str(r.json()["grant_id"])

    old = await _save(core, person, "approved.txt")
    current = await _save(core, person, "new.txt")
    consent = await grant(job_id)
    base = {
        "job_id": job_id,
        "candidate_user_id": person.user_id,
        "org_id": org,
        "grant_id": consent,
        "note": "Reviewed",
    }
    for changes, status in [
        ({"expected_resume_id": old}, 409),
        ({"expected_resume_id": None}, 409),
        ({}, 422),
        ({"expected_resume_id": current, "grant_id": await grant("other-opening")}, 403),
        ({"expected_resume_id": current, "grant_id": await grant(job_id, False)}, 403),
    ]:
        reply = await core.http.post(
            f"{V1}/applications",
            json=base | changes,
            headers={**auth, "Idempotency-Key": secrets.token_hex(12)},
        )
        assert reply.status_code == status
        if status == 409:
            assert reply.json()["type"].endswith("resume_changed")
            assert current not in reply.text
    query = select(MarketApplication).where(MarketApplication.job_id == job_id)
    async with core.rt.sessionmaker() as db:
        assert await db.scalar(query) is None
    approved = {**base, "expected_resume_id": current}
    headers = {**auth, "Idempotency-Key": secrets.token_hex(12)}
    ok = await core.http.post(f"{V1}/applications", json=approved, headers=headers)
    assert ok.status_code == 201, ok.text
    intake = await service(core, "kadr-intake", org)
    file_path = f"{V1}/files/{current}"
    intent = {"application_id": ok.json()["application_id"]}
    view = await core.http.get(file_path + "/url", headers=intake, params=intent)
    assert view.status_code == 200
    signed = urlsplit(view.json()["url"])
    link = f"{signed.path}?{signed.query}"
    assert (await core.http.get(link)).content == b"QA CV"
    different = {**intake, "X-Resana-Org": "org_other"}
    assert (await core.http.get(file_path, headers=different, params=intent)).status_code == 404
    assert (
        await core.http.get(file_path + "/content", headers=different, params=intent)
    ).status_code == 404
    assert (await core.http.delete(file_path, headers=intake, params=intent)).status_code == 404
    latest = await _save(core, person, "after-confirmation.txt")
    retry = await core.http.post(f"{V1}/applications", json=approved, headers=headers)
    assert retry.json()["application_id"] == ok.json()["application_id"]
    async with core.rt.sessionmaker() as db, db.begin():
        [row] = list(await db.scalars(query))
        assert row.file_id == current
        assert row.grant_id == consent
        if withdraw:
            await marketplace.withdraw(
                db, application=row, user=await db.get_one(User, person.user_id)
            )

    async def resubmit(grant_id: str) -> int:
        attempt = await core.http.post(
            f"{V1}/applications",
            json={**base, "grant_id": grant_id, "expected_resume_id": latest, "note": "Revised"},
            headers={**auth, "Idempotency-Key": secrets.token_hex(12)},
        )
        return attempt.status_code

    if withdraw:
        assert (await core.http.get(link)).status_code == 404
        assert (await core.http.get(file_path, headers=intake, params=intent)).status_code == 404
        assert await resubmit(consent) == 409
    next_grant = await grant(job_id)
    assert await resubmit(next_grant) == (201 if withdraw else 409)
    async with core.rt.sessionmaker() as db:
        [final] = list(await db.scalars(query))
        assert final.file_id == (latest if withdraw else current)
        assert final.grant_id == (next_grant if withdraw else consent)
        assert final.cover_letter == ("Revised" if withdraw else "Reviewed")
        final_id, actual_file, actual_grant = final.id, final.file_id, final.grant_id
    new_path = f"{V1}/files/{actual_file}"
    intent = {"application_id": final_id}
    active_url = await core.http.get(new_path + "/url", headers=intake, params=intent)
    assert active_url.status_code == 200
    parts = urlsplit(active_url.json()["url"])
    revoked = await core.http.delete(f"{V1}/grants/{actual_grant}", headers=auth)
    assert revoked.status_code == 204
    assert (await core.http.get(f"{parts.path}?{parts.query}")).status_code == 404
    for suffix in ("", "/content", "/url", "/text"):
        assert (
            await core.http.get(new_path + suffix, headers=intake, params=intent)
        ).status_code == 404
    # The Jooya public client can only preview metadata. The original upload
    # remains in the candidate's account after access is revoked.
    assert (await core.http.get(new_path, headers=person.auth())).status_code == 403
    async with core.rt.sessionmaker() as db, db.begin():
        original = await db.get_one(StoredFile, actual_file)
        assert original.owner_user_id == person.user_id
        assert await files.read(core.rt, original) == b"QA CV"
        assert not await marketplace.sync_status(
            db,
            application_id=final_id,
            product="kadr",
            org_id=org,
            product_ref="late",
            product_status="interview",
        )


async def test_personal_file_does_not_inherit_permission_from_a_different_application(
    core: Core,
) -> None:
    person = await sign_up(core, "Candidate")
    org_a = await new_org(core, await sign_up(core, "First"), "One " + secrets.token_hex(5))
    org_b = await new_org(core, await sign_up(core, "Second"), "Two " + secrets.token_hex(5))
    cv = await _save(core, person, "same.txt")
    async with core.rt.sessionmaker() as db, db.begin():
        owner = await db.get_one(User, person.user_id)
        stored = await db.get_one(StoredFile, cv)
        ids = []
        for org in (org_a, org_a, org_b):
            job_id = "mjob_" + secrets.token_hex(9)
            job = MarketJob(
                id=job_id,
                org_id=org,
                product="kadr",
                external_id=job_id + "ext",
                title="Analyst",
                description_fa="تحلیلگر",
                status="published",
            )
            db.add(job)
            await db.flush()
            form = await marketplace.apply(
                db, job=job, user=owner, file=stored, cover_letter=None, answers=[], phone=None
            )
            ids.append(form.id)
    a, other_a, b = ({"application_id": value} for value in ids)
    path = f"{V1}/files/{cv}"
    intake = await service(core, "kadr-intake", org_a)
    no_team = await service(core, "kadr-intake")
    wrong_org = {**intake, "X-Resana-Org": org_b}
    assert (await core.http.get(path, headers=intake)).status_code == 404
    assert (await core.http.get(path, headers=no_team, params=a)).status_code == 404
    assert (await core.http.get(path, headers=wrong_org, params=a)).status_code == 404
    response = await core.http.get(path + "/url", headers=intake, params=a)
    assert response.status_code == 200
    link = urlsplit(response.json()["url"])
    assert (await core.http.get(f"{link.path}?{link.query}")).content == b"QA CV"
    async with core.rt.sessionmaker() as db, db.begin():
        await marketplace.withdraw(
            db,
            application=await db.get_one(MarketApplication, ids[0]),
            user=await db.get_one(User, person.user_id),
        )
    assert (await core.http.get(f"{link.path}?{link.query}")).status_code == 404
    for suffix in ("", "/text", "/content", "/url"):
        assert (await core.http.get(path + suffix, headers=intake, params=a)).status_code == 404
        assert (
            await core.http.get(path + suffix, headers=intake, params=other_a)
        ).status_code == 200
        assert (await core.http.get(path + suffix, headers=wrong_org, params=b)).status_code == 200
    for query, keep in ((a, True), (other_a, False)):
        rejected = await core.http.post(
            f"{V1}/documents/parse",
            headers=intake,
            params=query,
            json={"file_id": cv, "retain": keep},
        )
        assert rejected.status_code == 404
    assert (
        await core.http.get(path + "/content", headers=intake, params=other_a)
    ).content == b"QA CV"


async def test_referral_without_resume_permission_never_attaches_default(core: Core) -> None:
    person = await sign_up(core, "Referred Candidate")
    org = await new_org(core, await sign_up(core, "Team Lead"), "Referral " + secrets.token_hex(5))
    job_id = "mjob_" + secrets.token_hex(9)
    async with core.rt.sessionmaker() as db, db.begin():
        db.add(
            MarketJob(
                id=job_id,
                org_id=org,
                product="kadr",
                external_id=job_id + "ext",
                title="Engineer",
                description_fa="مهندس",
                status="published",
            )
        )
    auth = await service(core, "moaref-api", org)
    await _save(core, person, "do-not-share.txt")
    consent = await core.http.post(
        f"{V1}/grants",
        json={
            "org_id": org,
            "purpose": "referral",
            "subject": person.user_id,
            "data": ["name", "email", "mobile"],
        },
        headers={**auth, "Idempotency-Key": secrets.token_hex(12)},
    )
    assert consent.status_code == 201
    response = await core.http.post(
        f"{V1}/applications",
        json={
            "org_id": org,
            "candidate_user_id": person.user_id,
            "grant_id": consent.json()["id"],
            "job_id": job_id,
        },
        headers={**auth, "Idempotency-Key": secrets.token_hex(12)},
    )
    assert response.status_code == 201
    async with core.rt.sessionmaker() as db:
        app = await db.get_one(MarketApplication, response.json()["id"])
        assert app.file_id is None


async def test_personal_submission_to_an_employer_without_jooya(core: Core) -> None:
    """One person's interactive approval confers no organization or service access."""
    from resana_core.models import Grant
    from resana_core.services import installs

    owner = await sign_up(core, "Team hiring independently")
    org = await new_org(core, owner, "Team " + secrets.token_hex(4), install=False)
    assert (await core.http.put(f"{V1}/orgs/{org}/products/kadr", headers=owner.auth())).is_success
    job_id = "mjob_" + secrets.token_hex(9)
    async with core.rt.sessionmaker() as db, db.begin():
        assert not await installs.installed(db, org, "jooya")
        db.add(
            MarketJob(
                id=job_id,
                org_id=org,
                product="kadr",
                external_id=job_id + "ext",
                title="Engineer",
                description_fa="توسعه‌دهنده",
                status="published",
            )
        )
    person = await sign_up(
        core,
        "Personal submission",
        client_id="jooya-web",
        scope="openid email profile core.me:read core.apply:write",
    )
    cv = await _save(core, person, "cv.txt")
    uri = f"{V1}/me/applications"
    key = "review-" + secrets.token_hex(6)
    auth = {**person.auth(), "Idempotency-Key": key}
    body = {"job_id": job_id, "org_id": org, "expected_resume_id": cv, "note": "Reviewed note"}
    denied = await core.http.post(
        f"{V1}/grants",
        headers={**await service(core, "jooya-api", org), "Idempotency-Key": "blocked-" + key},
        json={
            "user_id": person.user_id,
            "org_id": org,
            "purpose": "application",
            "resource": job_id,
        },
    )
    assert denied.status_code == 403, denied.text
    assert "org_not_installed" in denied.text
    readonly = await sign_up(core, "Read only", client_id="jooya-web", scope="openid core.me:read")
    assert (await core.http.post(uri, headers=readonly.auth(), json=body)).status_code == 403
    assert (
        await core.http.post(uri, headers=await service(core, "jooya-api"), json=body)
    ).status_code == 403
    for change, status in [
        ({"candidate_user_id": owner.user_id}, 422),
        ({"org_id": "org_wrong"}, 404),
        ({"job_id": "mjob_missing"}, 404),
        ({"expected_resume_id": None}, 409),
    ]:
        response = await core.http.post(uri, headers=auth, json=body | change)
        assert response.status_code == status, response.text
    async with core.rt.sessionmaker() as db, db.begin():
        job = await db.get_one(MarketJob, job_id)
        job.questions = [{"text": "Time zone?", "required": True}]
    blocked = await core.http.post(uri, headers=auth, json=body)
    assert blocked.status_code == 409
    assert "questions_required" in blocked.text
    async with core.rt.sessionmaker() as db, db.begin():
        job = await db.get_one(MarketJob, job_id)
        job.questions = []
        assert not await db.scalar(select(Grant).where(Grant.resource == job_id))
    sent = await core.http.post(uri, headers=auth, json=body)
    assert sent.status_code == 201, sent.text
    replay = await core.http.post(uri, headers=auth, json=body)
    assert replay.status_code == 201
    assert replay.json() == sent.json()
    changed = await core.http.post(uri, headers=auth, json=body | {"note": "Unreviewed"})
    assert changed.status_code == 422
    again = await core.http.post(
        uri, headers={**auth, "Idempotency-Key": "again-" + key}, json=body
    )
    assert again.status_code == 409
    assert "already_applied" in again.text
    async with core.rt.sessionmaker() as db, db.begin():
        assert not await installs.installed(db, org, "jooya")
        app = await db.get_one(MarketApplication, sent.json()["application_id"])
        assert (app.source, app.user_id, app.cover_letter) == (
            "jooya",
            person.user_id,
            "Reviewed note",
        )
        assert app.file_id == cv
        assert app.org_id == org
        grants = await db.scalars(select(Grant).where(Grant.resource == job_id))
        grant = grants.one()
        assert grant.product == "kadr"
        assert grant.id == app.grant_id == sent.json()["grant_id"]
        assert grant.user_id == person.user_id
        job = await db.get_one(MarketJob, job_id)
        job.status = "closed"
    closed = await core.http.post(
        uri, headers={**auth, "Idempotency-Key": "closed-" + key}, json=body
    )
    assert closed.status_code in (404, 409)
