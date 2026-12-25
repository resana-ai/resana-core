"""The organization shown on a public page is never the visitor's private workspace."""

import re
import secrets

from harness import Core, Person, _csrf, new_org, service, sign_up
from test_company_verification import _national_id


async def test_public_pages_do_not_offer_a_strangers_delivery_settings(
    core: Core, staff: Person
) -> None:
    root = "/platform/v1"
    owner = await sign_up(core, "Studio owner")
    org = await new_org(core, owner, f"Studio {secrets.token_hex(3)}")
    visitor = await sign_up(core, "Guest designer")
    await new_org(core, visitor, f"Another company {secrets.token_hex(3)}", install=False)
    request = await core.http.post(
        f"{root}/orgs/{org}/verification",
        headers=owner.auth(org),
        json={"legal_name": "Studio Design", "national_id": _national_id()},
    )
    assert request.status_code == 201
    reply = await core.http.post(
        f"{root}/admin/orgs/{org}/verification", json={"approve": True}, headers=staff.auth()
    )
    assert reply.status_code == 200
    slug = (await core.http.get(f"{root}/orgs/{org}", headers=owner.auth(org))).json()["slug"]
    job = await core.http.post(
        f"{root}/jobs",
        headers=await service(core, "fori-api", org),
        json={
            "external_id": secrets.token_hex(8),
            "title": "Product designer",
            "description_fa": "Design our new schedule and interview forms, full time in Tehran.",
            "city": "Tehran",
        },
    )
    assert job.status_code == 201, job.text[:100]
    page = f"/orgs/{org}/members"
    token = _csrf((await owner.browser.get(page)).text)
    sent = await owner.browser.post(
        f"{page}/invite", data={"csrf": token, "role": "viewer", "email": visitor.email}
    )
    assert sent.status_code == 303
    await core.deliver_mail()
    messages = await core.mailpit.texts_to(visitor.email)
    invite = next(
        found[1]
        for m in messages
        if (found := re.search(r"/invitations/([A-Za-z0-9_-]+)", m.get("Text") or ""))
    )
    for url in (f"/jobs/{job.json()['id']}", f"/companies/{slug}", f"/invitations/{invite}"):
        for browser in (core.http, visitor.browser):
            for locale in ("fa", "en"):
                response = await browser.get(url, params={"lang": locale})
                assert response.status_code == 200
                assert f"/orgs/{org}/destinations" not in response.text
