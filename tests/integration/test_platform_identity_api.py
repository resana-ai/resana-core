"""People, orgs and access over the Platform API, ported from Kadr's platform tests: founders
create orgs and invite within their plan's seats, owners cannot demote or remove themselves,
products look people up, and relations, codes, grants and data requests work end to end."""

import hashlib
import json
import secrets
from typing import Any

from stack import Stack

from resana_core.models import DsrRequest, StoredFile, User
from resana_core.services import consent, files


async def test_founders_create_orgs_and_manage_people(stack: Stack) -> None:
    founder = await stack.signup("founder", "Farid Founder")
    account = await stack.as_account("founder")
    me = (await account.get("/platform/v1/me")).json()
    assert me["email"] == founder.email
    assert (await account.get("/platform/v1/me/orgs")).json()["items"] == []

    assert (await account.post("/platform/v1/orgs", json={"name": "x"})).status_code == 422
    res = await account.post(
        "/platform/v1/orgs",
        json={
            "name": "  Farid   Labs ",
            "name_en": "Farid Labs",
            "city": "Shiraz",
            "size": "11-50",
        },
    )
    assert res.status_code == 201, res.text
    org = res.json()
    assert org["name"] == "Farid Labs"
    assert org["plan"] == "free"
    again = await account.post("/platform/v1/orgs", json={"name": "Farid Labs"})
    assert again.json()["slug"] != org["slug"]
    org_id = org["id"]
    assert (await account.get(f"/platform/v1/orgs/{org_id}")).json()["city"] == "Shiraz"
    assert (await account.get(f"/platform/v1/orgs/{stack.org}")).status_code in (403, 404)

    res = await account.post(
        f"/platform/v1/orgs/{org_id}/invitations", json={"email": "a@example.com", "role": "wizard"}
    )
    assert res.status_code == 422
    first = await account.post(
        f"/platform/v1/orgs/{org_id}/invitations",
        json={"email": stack.address("first"), "role": "recruiter", "name": "First"},
    )
    assert first.status_code == 201, first.text
    second = await account.post(
        f"/platform/v1/orgs/{org_id}/invitations",
        json={"email": stack.address("second"), "role": "viewer"},
    )
    assert second.status_code == 201, second.text
    full = await account.post(
        f"/platform/v1/orgs/{org_id}/invitations",
        json={"email": stack.address("third"), "role": "viewer"},
    )
    assert full.status_code == 402
    assert full.json()["allowed"] == 3
    staff = await account.post(
        f"/platform/v1/orgs/{org_id}/invitations",
        json={"email": stack.address("employee"), "role": "employee"},
    )
    assert staff.status_code == 201, staff.text

    gone = await account.delete(f"/platform/v1/orgs/{org_id}/invitations/inv_missing")
    assert gone.status_code == 404
    res = await account.delete(
        f"/platform/v1/orgs/{org_id}/invitations/{second.json()['invitation_id']}"
    )
    assert res.status_code == 204
    members = (await account.get(f"/platform/v1/orgs/{org_id}/members")).json()["items"]
    assert [m["role"] for m in members if m.get("user_id") == founder.id] == ["owner"]

    res = await account.patch(
        f"/platform/v1/orgs/{org_id}/members/usr_missing", json={"role": "admin"}
    )
    assert res.status_code == 404
    res = await account.patch(
        f"/platform/v1/orgs/{org_id}/members/{founder.id}", json={"role": "viewer"}
    )
    assert res.status_code in (409, 422)
    res = await account.delete(f"/platform/v1/orgs/{org_id}/members/{founder.id}")
    assert res.status_code in (409, 422)

    outsider = await stack.as_account("sara")
    res = await outsider.post(
        f"/platform/v1/orgs/{org_id}/invitations", json={"email": "x@example.com", "role": "viewer"}
    )
    assert res.status_code in (403, 404)
    http = await stack.as_service("kadr", stack.org)
    res = await http.get(f"/platform/v1/users/{founder.id}")
    assert res.status_code == 200, res.text
    assert res.json()["name"] == "Farid Founder"
    assert (await http.get("/platform/v1/users/usr_missing")).status_code == 404
    sara = await stack.as_platform_user("sara")
    assert (await sara.get(f"/platform/v1/users/{founder.id}")).status_code == 404


async def test_access_checks_relations_codes_grants_and_requests(stack: Stack) -> None:
    sara = await stack.as_platform_user("sara")
    res = await sara.post(
        "/platform/v1/authz/check",
        json={"user": stack.uid("ali"), "relation": "viewer", "object": "job:x"},
    )
    assert res.status_code == 403
    mine = await sara.post(
        "/platform/v1/authz/check",
        json={"user": stack.uid("sara"), "relation": "recruiter", "object": "job:none"},
    )
    assert mine.status_code == 200
    assert isinstance(mine.json()["allowed"], bool)

    http = await stack.as_service("kadr", stack.org)
    bad = await http.post(
        "/platform/v1/authz/relations", json={"tuples": [{"user": "", "relation": "x"}]}
    )
    assert bad.status_code == 422
    tuple_ = {
        "user": f"user:{stack.uid('reza')}",
        "relation": "interviewer",
        "object": "job:job_relations",
    }
    added = await http.post("/platform/v1/authz/relations", json={"tuples": [tuple_]})
    assert added.status_code == 204
    check = await http.post(
        "/platform/v1/authz/check",
        json={"user": stack.uid("reza"), "relation": "interviewer", "object": "job:job_relations"},
    )
    assert check.json()["allowed"] is True
    res = await http.request("DELETE", "/platform/v1/authz/relations", json={"tuples": [tuple_]})
    assert res.status_code == 204
    check = await http.post(
        "/platform/v1/authz/check",
        json={"user": stack.uid("reza"), "relation": "interviewer", "object": "job:job_relations"},
    )
    assert check.json()["allowed"] is False

    res = await http.post(
        "/platform/v1/otp", json={"destination": "x", "channel": "fax", "purpose": "apply"}
    )
    assert res.status_code == 422
    address = stack.address("otp")
    before = len(await stack.mail_to(address))
    bind = hashlib.sha256(b"application-1").hexdigest()
    res = await http.post(
        "/platform/v1/otp",
        json={"destination": address, "channel": "email", "purpose": "apply", "bind_hash": bind},
    )
    assert res.status_code == 201, res.text
    ticket = res.json()
    mail = await stack.wait_mail(address, after=before)
    wrong = await http.post(
        f"/platform/v1/otp/{ticket['otp_id']}/verify",
        json={"code": "000000" if mail.code != "000000" else "111111"},
    )
    assert wrong.json()["verified"] is False
    assert wrong.json()["attempts_left"] >= 1
    right = await http.post(f"/platform/v1/otp/{ticket['otp_id']}/verify", json={"code": mail.code})
    assert right.json()["verified"] is True
    assert right.json()["bound_hash"] == bind
    assert right.json()["step_up_token"].count(".") == 2

    grant = await http.post(
        "/platform/v1/grants",
        json={
            "org_id": stack.org,
            "purpose": "talent_pool",
            "contact": address,
            "scope": ["email"],
        },
        headers={"Idempotency-Key": secrets.token_hex(8)},
    )
    assert grant.status_code == 201, grant.text
    checked = await http.get(
        "/platform/v1/grants/check", params={"grant_id": grant.json()["grant_id"]}
    )
    assert checked.json()["valid"] is True
    missing = await http.get("/platform/v1/grants/check", params={"grant_id": "gnt_missing"})
    assert missing.json()["valid"] is False

    person = await stack.as_account("amir")
    key = secrets.token_hex(8)
    res = await person.post(
        "/platform/v1/me/dsr", json={"kind": "access"}, headers={"Idempotency-Key": key}
    )
    assert res.status_code == 202, res.text
    repeat = await person.post(
        "/platform/v1/me/dsr", json={"kind": "access"}, headers={"Idempotency-Key": key}
    )
    assert repeat.json()["dsr_id"] == res.json()["dsr_id"]
    listed = (await person.get("/platform/v1/me/dsr")).json()["items"]
    assert any(r["id"] == res.json()["dsr_id"] for r in listed)


async def test_a_data_export_holds_what_products_sent_and_only_verified_contacts(
    stack: Stack,
) -> None:
    """The person gets the contents of each product's export file, and a mobile number somebody
    typed into their profile without proving it is never handed to products as theirs."""
    await stack.signup("exporter", "Eli Exporter")
    person = await stack.as_account("exporter")
    uid = stack.uid("exporter")
    async with stack.core.rt.sessionmaker() as session, session.begin():
        user = await session.get(User, uid)
        assert user is not None
        user.phone, user.phone_verified_at = "+989121234567", None
    asked = await person.post(
        "/platform/v1/me/dsr",
        json={"kind": "access"},
        headers={"Idempotency-Key": secrets.token_hex(8)},
    )
    assert asked.status_code == 202, asked.text
    dsr_id = asked.json()["dsr_id"]
    async with stack.core.rt.sessionmaker() as session, session.begin():
        request = await session.get(DsrRequest, dsr_id)
        assert request is not None
        assert request.subject["phones"] == []
        assert request.subject["emails"] == [stack.address("exporter")]
        request.expected_products = ["kadr"]
    kadr = await stack.as_service("kadr")
    held = {"applications": ["app_1"]}
    uploaded = await kadr.post(
        "/platform/v1/files/direct",
        files={"file": ("kadr.json", json.dumps(held).encode(), "application/json")},
        data={"purpose": "dsr_export"},
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["file_id"]
    done = await kadr.post(
        f"/platform/v1/dsr/{dsr_id}/result",
        json={"status": "completed", "export_file_id": file_id},
    )
    assert done.status_code == 202, done.text
    async with stack.core.rt.sessionmaker() as session:
        request = await session.get(DsrRequest, dsr_id)
        assert request is not None
        assert request.status == "completed"
        export = await session.get(StoredFile, request.export_file_id)
        assert export is not None
        assert export.owner_user_id == uid
        content = json.loads(await files.read(stack.core.rt, export))
        assert content["products"]["kadr"]["data"] == held
        assert "export_file_id" not in content["products"]["kadr"]["summary"]
        source = await session.get(StoredFile, file_id)
        assert source is not None
        assert source.retain_until is not None


async def test_a_data_export_ignores_a_file_named_in_the_free_summary(stack: Stack) -> None:
    await _export_with(stack, "id_in_summary")


async def test_a_data_export_never_takes_another_products_file(stack: Stack) -> None:
    await _export_with(stack, "other_product")


async def test_a_data_export_never_takes_another_persons_file(stack: Stack) -> None:
    await _export_with(stack, "other_person")


async def _export_with(stack: Stack, fault: str) -> None:
    """A product names a file it may not give: nothing of it is exported and its retention stays."""
    key = "ex" + secrets.token_hex(3)
    await stack.signup(key, "Eli Exporter")
    person = await stack.as_account(key)
    uid = stack.uid(key)
    asked = await person.post(
        "/platform/v1/me/dsr",
        json={"kind": "access"},
        headers={"Idempotency-Key": secrets.token_hex(8)},
    )
    assert asked.status_code == 202, asked.text
    dsr_id = asked.json()["dsr_id"]
    owner = "kadr" if fault == "other_person" else "fori"
    holder = stack.uid("amir") if fault == "other_person" else None
    async with stack.core.rt.sessionmaker() as session, session.begin():
        stored = await files.store_bytes(
            session,
            stack.core.rt,
            org_id=None,
            product=owner,
            name="secret.json",
            content_type="application/json",
            data=b'{"secret": "not-for-this-person"}',
            owner_user_id=holder,
            retain_days=30,
        )
        file_id, kept_until = stored.id, stored.retain_until
        request = await session.get(DsrRequest, dsr_id)
        assert request is not None
        request.expected_products = ["kadr"]
    kadr = await stack.as_service("kadr")
    path = f"/platform/v1/dsr/{dsr_id}/result"
    if fault == "other_product":
        refused = await kadr.post(path, json={"status": "completed", "export_file_id": file_id})
        assert refused.status_code == 404, refused.text
        # an answer stored before the check existed is refused when the export is built
        async with stack.core.rt.sessionmaker() as session, session.begin():
            await consent.record_result(
                session,
                stack.core.rt,
                dsr_id=dsr_id,
                product="kadr",
                status="completed",
                summary={"export_file_id": file_id},
            )
    else:
        body: dict[str, Any] = {"status": "completed"}
        if fault == "id_in_summary":
            body["summary"] = {"export_file_id": file_id, "records": 1}
        else:
            body["export_file_id"] = file_id
        done = await kadr.post(path, json=body)
        assert done.status_code == 202, done.text
    async with stack.core.rt.sessionmaker() as session:
        request = await session.get(DsrRequest, dsr_id)
        assert request is not None
        assert request.status == "completed"
        export = await session.get(StoredFile, request.export_file_id)
        assert export is not None
        assert export.owner_user_id == uid
        raw = await files.read(stack.core.rt, export)
        assert b"not-for-this-person" not in raw
        assert file_id.encode() not in raw
        entry = json.loads(raw)["products"]["kadr"]
        if fault == "id_in_summary":
            assert entry["summary"] == {"records": 1}
            assert "data" not in entry
        else:
            assert entry["data"] is None
            assert entry["data_missing"] is True
        source = await session.get(StoredFile, file_id)
        assert source is not None
        assert source.deleted_at is None
        assert source.retain_until == kept_until
