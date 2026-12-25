"""The person's page in the talent network on the running Core: closed until they open it, what
companies then see, who asked, and who is kept out."""

import json
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from harness import Core, Person, _csrf, new_org, service, sign_up
from sqlalchemy import select

from resana_core.models import DsrRequest, Org, StoredFile
from resana_core.services import consent, files

pytestmark = pytest.mark.integration
V1 = "/platform/v1"
PAGE = "/account/network"
OPEN = {
    "headline": "طراح محصول",
    "city": "اصفهان",
    "experience_years": "6",
    "skills": "Figma، پژوهش کاربر",
    "visible": ["headline", "skills"],
    "discoverable": "1",
}


async def _post(person: Person, path: str, data: dict[str, Any]) -> httpx.Response:
    csrf = _csrf((await person.browser.get(PAGE)).text)
    return await person.browser.post(path, data={"csrf": csrf, **data})


async def _company(core: Core, name: str) -> tuple[str, str, dict[str, str]]:
    owner = await sign_up(core, "Company Owner")
    name = f"{name} {secrets.token_hex(3)}"
    org = await new_org(core, owner, name)
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get(Org, org)
        assert row is not None
        row.verified_at = datetime.now(UTC)
    return org, name, await service(core, "ahanroba-api", org)


async def _finds(core: Core, who: dict[str, str], profile_id: str, **params: str) -> bool:
    found = await core.http.get(
        f"{V1}/search/talent", params={"skills": "figma", "limit": "50"} | params, headers=who
    )
    assert found.status_code == 200, found.text
    return profile_id in {i["id"] for i in found.json()["items"]}


async def _asks(core: Core, who: dict[str, str], profile_id: str) -> httpx.Response:
    return await core.http.post(
        f"{V1}/messages",
        json={
            "channel": "resana_chat",
            "to": {"profile_id": profile_id},
            "body": "یک موقعیت طراحی داریم.",
        },
        headers={**who, "Idempotency-Key": secrets.token_hex(8)},
    )


async def test_the_page_is_closed_until_the_person_opens_it(core: Core) -> None:
    assert (await core.http.get(PAGE)).status_code in (302, 303, 307)
    person = await sign_up(core, "نرگس کاظمی")
    page = await person.browser.get(f"{PAGE}?lang=en")
    assert page.status_code == 200
    assert "No company can find you" in page.text
    me = await core.http.get(f"{V1}/me/network-profile", headers=person.auth())
    assert me.status_code == 404  # looking at the page makes no profile

    # what is missing or wrong is said, and what was typed stays
    for data, said in (
        ({**OPEN, "headline": ""}, "Write a headline first"),
        ({**OPEN, "visible": []}, "at least one part"),
        ({**OPEN, "experience_years": "many"}, "whole number"),
    ):
        refused = await _post(person, PAGE, data)
        assert refused.status_code == 422
        assert said in refused.text
        assert "اصفهان" in refused.text
    assert (
        await core.http.get(f"{V1}/me/network-profile", headers=person.auth())
    ).status_code == 404

    saved = await _post(person, PAGE, OPEN)
    assert saved.status_code == 303, saved.text
    page = await person.browser.get(saved.headers["location"])
    assert "Companies can find you" in page.text
    own = (await core.http.get(f"{V1}/me/network-profile", headers=person.auth())).json()
    assert own["skills"] == ["Figma", "پژوهش کاربر"]
    assert own["experience_years"] == 6
    await core.deliver_mail()
    mails = await core.mailpit.texts_to(person.email)
    assert len([m for m in mails if PAGE in m["Text"]]) == 1  # told once, with the way to change it


async def test_a_hidden_part_is_neither_shown_nor_searched(core: Core) -> None:
    person = await sign_up(core, "Hidden City")
    assert (await _post(person, PAGE, OPEN)).status_code == 303
    profile = (await core.http.get(f"{V1}/me/network-profile", headers=person.auth())).json()
    _, _, who = await _company(core, "Search Studio")
    seen = (await core.http.get(f"{V1}/profiles/{profile['id']}", headers=who)).json()
    assert (seen["city"], seen["experience_years"], seen["remote_ok"]) == (None, None, None)
    assert "name" not in seen
    assert await _finds(core, who, profile["id"])
    assert not await _finds(core, who, profile["id"], city="Isfahan")
    assert not await _finds(core, who, profile["id"], min_years="2")
    shown = {**OPEN, "visible": ["headline", "skills", "city", "experience_years"]}
    assert (await _post(person, PAGE, shown)).status_code == 303
    assert await _finds(core, who, profile["id"], city="Isfahan", min_years="2")


async def test_a_company_asks_and_the_person_answers_on_the_page(core: Core) -> None:
    person = await sign_up(core, "Asked Person")
    assert (await _post(person, PAGE, OPEN)).status_code == 303
    profile = (await core.http.get(f"{V1}/me/network-profile", headers=person.auth())).json()
    org, name, who = await _company(core, "Asking Studio")
    asked = await _asks(core, who, profile["id"])
    assert asked.status_code == 202, asked.text
    request = asked.json()["request_id"]
    await core.deliver_mail()
    assert any(f"{PAGE}#{request}" in m["Text"] for m in await core.mailpit.texts_to(person.email))
    page = (await person.browser.get(PAGE)).text
    assert f'id="{request}"' in page
    assert name in page

    # another person cannot answer it
    stranger = await sign_up(core, "Not Asked")
    wrong = await _post(stranger, f"{PAGE}/requests/{request}", {"decision": "accept"})
    assert wrong.status_code == 404

    yes = await _post(person, f"{PAGE}/requests/{request}", {"decision": "accept"})
    assert yes.status_code == 303, yes.text
    seen = (await core.http.get(f"{V1}/profiles/{profile['id']}", headers=who)).json()
    assert seen["email"] == person.email
    ended = await _post(person, f"{PAGE}/requests/{request}", {"decision": "block"})
    assert ended.status_code == 303, ended.text
    assert (await core.http.get(f"{V1}/profiles/{profile['id']}", headers=who)).status_code == 404
    assert not await _finds(core, who, profile["id"])
    assert (await _asks(core, who, profile["id"])).status_code == 404

    # nobody else is kept out, and unblocking lets the company find them again without access
    _, _, others = await _company(core, "Other Studio")
    assert await _finds(core, others, profile["id"])
    opened = await _post(person, f"{PAGE}/blocks/{org}/remove", {})
    assert opened.status_code == 303
    seen = (await core.http.get(f"{V1}/profiles/{profile['id']}", headers=who)).json()
    assert seen["granted"] is False
    assert "email" not in seen


async def test_a_company_is_kept_out_before_it_asks_and_a_new_profile_keeps_that(
    core: Core,
) -> None:
    person = await sign_up(core, "Has An Employer")
    _, name, who = await _company(core, "Present Employer")
    unknown = await _post(person, f"{PAGE}/blocks", {"company": "No Such Company Ltd"})
    assert unknown.status_code == 422
    assert "No Such Company Ltd" in unknown.text
    assert (await _post(person, f"{PAGE}/blocks", {"company": name.upper()})).status_code == 303
    for _ in range(2):
        assert (await _post(person, PAGE, OPEN)).status_code == 303
        profile = (await core.http.get(f"{V1}/me/network-profile", headers=person.auth())).json()
        assert not await _finds(core, who, profile["id"])
        assert (await _post(person, f"{PAGE}/delete", {})).status_code == 303
        gone = await core.http.get(f"{V1}/me/network-profile", headers=person.auth())
        assert gone.status_code == 404


async def test_the_copy_of_the_data_holds_what_core_keeps(core: Core) -> None:
    person = await sign_up(core, "Copy Asker")
    assert (await _post(person, PAGE, OPEN)).status_code == 303
    _, name, _ = await _company(core, "Blocked For Copy")
    assert (await _post(person, f"{PAGE}/blocks", {"company": name})).status_code == 303
    asked = await core.http.post(
        f"{V1}/me/dsr",
        json={"kind": "access"},
        headers={**person.auth(), "Idempotency-Key": secrets.token_hex(8)},
    )
    assert asked.status_code == 202, asked.text
    async with core.rt.sessionmaker() as session, session.begin():
        request = await session.get(DsrRequest, asked.json()["dsr_id"])
        assert request is not None
        await consent.complete(session, core.rt, request)
        file = await session.scalar(
            select(StoredFile).where(StoredFile.id == request.export_file_id)
        )
        assert file is not None
        kept = json.loads(await files.read(core.rt, file))["core"]
    [profile] = kept["talent_network_profile"]
    assert (profile["city"], profile["discoverable"]) == ("اصفهان", True)
    assert [b["organization"] for b in kept["talent_network_blocked"]] == [name]
    assert kept["devices"]
    assert not {"token_hash", "embedding"} & {k for rows in kept.values() for r in rows for k in r}
