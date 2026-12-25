"""The candidate reviews a claimed Vitrin export separately from applying."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, Person, authorize, service, sign_up
from stack import DOCX, csrf_of, make_resume

from resana_core.models import Handoff, OAuthConsent, StoredFile, User
from resana_core.services import files

pytestmark = pytest.mark.integration
V1 = "/platform/v1"


async def _export(core: Core, fmt: str = "docx") -> tuple[Person, str, str, bytes]:
    person = await sign_up(
        core,
        "Profile review",
        client_id="vitrin-web",
        scope="openid profile email vitrin.exports:write",
    )
    await authorize(core, person.browser, "jooya-web", "openid profile email jooya.settings:read")
    source = await service(core, "vitrin-api")
    if fmt == "docx":
        data = make_resume("Sample Engineer", None, None)
        uploaded = await core.http.post(
            f"{V1}/files/direct",
            headers=source,
            data={"purpose": "resume_export"},
            files={"file": ("selected.docx", data, DOCX)},
        )
        assert uploaded.status_code == 201
        file_id = uploaded.json()["file_id"]
    else:
        data = b"%PDF-1.4\n%%EOF"
        async with core.rt.sessionmaker() as session, session.begin():
            uploaded_pdf = await files.store_bytes(
                session,
                core.rt,
                product="vitrin",
                org_id=None,
                name="selected.pdf",
                content_type="application/pdf",
                data=data,
            )
            file_id = uploaded_pdf.id
    started = await core.http.post(
        f"{V1}/products/jooya/handoffs",
        json={"file_id": file_id, "purpose": "resume", "user_id": person.user_id},
        headers=source,
    )
    assert started.status_code == 201
    key = started.json()["id"]
    path = f"/account/resume/import/{key}"
    assert (await person.browser.get(path)).status_code == 404
    claimed = await core.http.get(f"{V1}/handoffs/{key}", headers=await service(core, "jooya-api"))
    assert claimed.status_code == 200
    return person, path, file_id, data


async def test_word_handoff_requires_owner_confirmation(core: Core) -> None:
    await _personal_copy(core, "docx")


async def test_pdf_handoff_requires_owner_confirmation(core: Core) -> None:
    await _personal_copy(core, "pdf")


async def _personal_copy(core: Core, fmt: str) -> None:
    person, path, file_id, data = await _export(core, fmt)
    stranger = await sign_up(core, "Other profile")
    assert (await stranger.browser.get(path)).status_code == 404
    assert (await stranger.browser.get(path + "?download=1")).status_code == 404
    page = await person.browser.get(path + "?lang=en")
    assert page.status_code == 200
    assert f"selected.{fmt}" in page.text
    assert "no-store" in page.headers["cache-control"]
    assert (await person.browser.get(path + "?download=1")).content == data
    form = {
        "csrf": csrf_of(page.text),
        "version": hashlib.sha256(data).hexdigest(),
        "previous": "none",
    }
    assert (await person.browser.post(path, data=form)).status_code == 422
    form["confirm"] = "yes"
    assert (await person.browser.post(path, data={**form, "csrf": "bad"})).status_code == 403
    assert (await person.browser.post(path, data={**form, "version": "bad"})).status_code == 409
    assert (await person.browser.post(path, data=form)).status_code == 303
    assert (await person.browser.post(path, data=form)).status_code == 409
    async with core.rt.sessionmaker() as session:
        saved = await session.get_one(User, person.user_id)
        current = await files.application_resume(session, core.rt, saved)
        assert current
        assert current.product == "core"
        assert current.id != file_id
        assert current.owner_user_id == person.user_id
        assert await files.read(core.rt, current) == data
        assert (await session.get_one(StoredFile, file_id)).product == "vitrin"


async def test_revoked_and_unavailable_evidence_stops_a_review(core: Core) -> None:
    person, path, file_id, data = await _export(core)
    page = await person.browser.get(path)
    assert page.status_code == 200
    form = {
        "csrf": csrf_of(page.text),
        "version": hashlib.sha256(data).hexdigest(),
        "previous": "none",
        "confirm": "yes",
    }
    now = datetime.now(UTC)
    for model, key, field, value in (
        (Handoff, path.split("/")[-1], "status", "revoked"),
        (Handoff, path.split("/")[-1], "purpose", "contract"),
        (Handoff, path.split("/")[-1], "to_product", "kadr"),
        (Handoff, path.split("/")[-1], "expires_at", now - timedelta(minutes=5)),
        (StoredFile, file_id, "owner_user_id", "usr_other"),
        (StoredFile, file_id, "org_id", "org_other"),
        (StoredFile, file_id, "product", "kadr"),
        (StoredFile, file_id, "scan_status", "queued"),
        (StoredFile, file_id, "scan_status", "infected"),
        (StoredFile, file_id, "size", 11 * 1024 * 1024),
        (StoredFile, file_id, "content_type", "text/plain"),
        (StoredFile, file_id, "deleted_at", now),
        (OAuthConsent, (person.user_id, "jooya-web"), "scopes", ["openid"]),
        (OAuthConsent, (person.user_id, "vitrin-web"), "granted_at", now),
    ):
        async with core.rt.sessionmaker() as session, session.begin():
            row = await session.get_one(model, key)
            old = getattr(row, field)
            setattr(row, field, value)
        assert (await person.browser.post(path, data=form)).status_code == 404, field
        async with core.rt.sessionmaker() as session, session.begin():
            setattr(await session.get_one(model, key), field, old)
    conflict = await core.http.post(
        f"{V1}/products/jooya/handoffs",
        json={"file_id": file_id, "purpose": "resume", "user_id": "usr_conflicting"},
        headers=await service(core, "vitrin-api"),
    )
    assert conflict.status_code == 201
    assert (await person.browser.post(path, data=form)).status_code == 404
    async with core.rt.sessionmaker() as session, session.begin():
        await session.delete(await session.get_one(Handoff, conflict.json()["id"]))
        await session.delete(await session.get_one(OAuthConsent, (person.user_id, "vitrin-web")))
    assert (await person.browser.post(path, data=form)).status_code == 404
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(User, person.user_id)).default_resume_file_id is None
