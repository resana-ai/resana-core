"""A job from a link or a text: what is read and what is never opened, the check before saving,
one post from several places, and who may see it. No test reaches a real site."""

import html
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from harness import Core, _csrf, sign_up, workspace_auth
from sqlalchemy import func, select

from resana_core.models import ImportedJob
from resana_core.providers import guarded
from resana_core.services import job_import

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
V1 = "/platform/v1/job-search"
REAL = (Path(__file__).parents[1] / "fixtures/x-oembed-status-20.json").read_text()
POST = """استخدام: طراح محصول
شرکت: استودیو نگار
محل کار: شیراز (هیبرید)
حقوق: ۴۵ تا ۶۰ میلیون تومان
مهارت‌ها: Figma و React
ارسال رزومه: jobs@negar.example"""


def _embed(text: str, number: int = 21) -> str:
    """The real answer of the embed service, with other words in it."""
    data = json.loads(REAL)
    said = html.escape(text).replace("\n", "<br>")
    data["html"] = data["html"].replace("just setting up my twttr", said)
    data["url"] = f"https://x.com/negar/status/{number}"
    return json.dumps(data)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    pages: dict[str, Any] = {"asked": []}

    def answer(request: httpx.Request) -> httpx.Response:
        address = request.headers["host"] + request.url.path
        pages["asked"].append((address, dict(request.url.params)))
        found = pages.get(address)
        if found is None:
            return httpx.Response(404, text="<html>nothing here</html>")
        if isinstance(found, tuple):
            return httpx.Response(302, headers={"location": found[0]})
        if isinstance(found, int):
            return httpx.Response(found)
        return httpx.Response(200, content=str(found).encode())

    async def resolve(host: str) -> list[str]:
        return ["10.0.0.7"] if host.startswith("inside.") else ["93.184.216.34"]

    monkeypatch.setattr(guarded, "TRANSPORT", httpx.MockTransport(answer))
    monkeypatch.setattr(guarded, "resolve", resolve)
    return pages


async def test_a_real_answer_of_x_is_no_job_and_saves_nothing(
    core: Core, web: dict[str, Any]
) -> None:
    web["publish.x.com/oembed"] = REAL
    auth = await workspace_auth(core, await sign_up(core, "Post Reader"))
    got = await core.http.post(
        f"{V1}/import", json={"input": "https://x.com/jack/status/20?s=20"}, headers=auth
    )
    assert got.status_code == 200, got.text
    found = got.json()
    assert (found["state"], found["why"], found["looks_like_job"]) == ("draft", None, False)
    assert found["draft"]["text"] == "just setting up my twttr"
    assert set(found["origin"]) >= {"url", "channel", "message_id"}
    assert (found["origin"]["platform"], found["origin"]["author"]) == ("x", "jack")
    assert found["origin"]["posted_at"] == "2006-03-21"
    [(address, asked)] = web["asked"]
    assert address == "publish.x.com/oembed"  # a page of x.com is never read
    assert asked["url"] == "https://x.com/i/status/20"
    assert (await core.http.get(f"{V1}/imported", headers=auth)).json() == {"items": []}


@pytest.mark.parametrize(
    ("given", "status", "code", "answer"),
    [
        ("https://x.com/negar/status/404", 404, "POST_NOT_FOUND", None),
        ("https://x.com/negar/status/5", 503, "SOURCE_UNAVAILABLE", 500),
        ("https://x.com/negar/status/6", 503, "SOURCE_UNAVAILABLE", "not json"),
        ("https://x.com/negar", 422, "LINK_NOT_SUPPORTED", None),
        ("https://[invalid/job", 422, "LINK_NOT_SUPPORTED", None),
        ("https://127.0.0.1/job", 422, "LINK_NOT_SUPPORTED", None),
        ("   ", 422, "VALIDATION_ERROR", None),
    ],
)
async def test_what_cannot_be_read_says_why(
    core: Core, web: dict[str, Any], given: str, status: int, code: str, answer: Any
) -> None:
    web["publish.x.com/oembed"] = answer
    auth = await workspace_auth(core, await sign_up(core, "Unlucky Reader"))
    got = await core.http.post(f"{V1}/import", json={"input": given}, headers=auth)
    assert (got.status_code, code in got.json()["code"].upper()) == (status, True), got.text


@pytest.mark.parametrize(
    ("link", "why"),
    [("https://t.me/jobs/12", "telegram_link"), ("ble.ir/jobs/12", "bale_link")],
)
async def test_messenger_links_are_not_opened(
    core: Core, web: dict[str, Any], link: str, why: str
) -> None:
    auth = await workspace_auth(core, await sign_up(core, "Channel Reader"))
    got = await core.http.post(f"{V1}/import", json={"input": link}, headers=auth)
    assert (got.json()["state"], got.json()["why"]) == ("needs_text", why)
    assert web["asked"] == []


async def test_a_job_page_is_read_by_its_own_data_and_never_from_inside(
    core: Core, web: dict[str, Any]
) -> None:
    auth = await workspace_auth(core, await sign_up(core, "Page Reader"))

    async def read(link: str) -> httpx.Response:
        return await core.http.post(f"{V1}/import", json={"input": link}, headers=auth)

    stated = {
        "@type": "JobPosting", "title": "Data Analyst", "datePosted": "2026-12-20",
        "hiringOrganization": {"name": "Negar"}, "description": "Call us: me@negar.example",
    }  # fmt: skip
    page = f'<script type="application/ld+json">{json.dumps(stated)}</script>'
    web["negar.example/jobs/1"] = page
    found = (await read("https://negar.example/jobs/1")).json()
    assert (found["draft"]["title"], found["draft"]["company"]) == ("Data Analyst", "Negar")
    assert found["origin"]["platform"] == "page"
    web["negar.example/about"] = "<html>Data Analyst wanted</html>"
    plain = (await read("https://negar.example/about")).json()
    assert (plain["state"], plain["why"], plain["draft"]) == ("needs_text", "no_job_data", None)
    web["inside.example/jobs/1"] = page
    web["negar.example/jobs/2"] = ("https://inside.example/jobs/1",)
    web["negar.example/jobs/3"] = ("http://169.254.169.254/latest",)
    web["negar.example/jobs/4"] = page + "x" * 5_000_000
    for link, status in (
        ("https://inside.example/jobs/1", 422),
        ("https://negar.example/jobs/2", 422),
        ("https://negar.example/jobs/3", 422),
        ("https://negar.example/jobs/4", 503),
    ):
        got = await read(link)
        assert (link, got.status_code) == (link, status), got.text
        assert "Data Analyst" not in got.text
    assert all(not address.startswith(("inside.", "169.")) for address, _ in web["asked"])


async def test_a_job_is_kept_after_the_check_once_and_only_for_its_person(
    core: Core, web: dict[str, Any]
) -> None:
    web["publish.x.com/oembed"] = _embed(POST)
    person = await sign_up(core, "Job Bringer")
    auth = await workspace_auth(core, person)
    link = {"input": "https://twitter.com/negar/status/21"}
    found = (await core.http.post(f"{V1}/import", json=link, headers=auth)).json()
    draft = found["draft"]
    assert (draft["title"], draft["company"]) == ("طراح محصول", "استودیو نگار")
    assert (draft["pay"]["min"], draft["pay"]["max"]) == (45_000_000, 60_000_000)
    assert found["looks_like_job"]
    kept = await core.http.post(
        f"{V1}/imported", json={"draft": draft, "origin": found["origin"]}, headers=auth
    )
    assert kept.status_code == 201, kept.text
    again = await core.http.post(
        f"{V1}/imported", json={"draft": draft, "origin": found["origin"]}, headers=auth
    )
    assert (again.status_code, again.json()["id"]) == (200, kept.json()["id"])
    # the same job forwarded from a channel is seen, and stays the person's decision
    told = {
        "input": POST,
        "origin": {"platform": "telegram", "channel": "@negar_jobs", "message_id": "7"},
    }
    second = (await core.http.post(f"{V1}/import", json=told, headers=auth)).json()
    assert [s["id"] for s in second["same"]] == [kept.json()["id"]]

    job = f"{V1}/imported/{kept.json()['id']}"
    better = draft | {"title": "طراح ارشد محصول"}
    changed = await core.http.put(job, json={"draft": better}, headers=auth)
    assert changed.json()["draft"]["title"] == "طراح ارشد محصول"
    assert changed.json()["origin"] == found["origin"]
    for bad, field in (
        ({"title": ""}, "title"),
        ({"level": "king"}, "level"),
        ({"pay": {"min": 9, "max": 3}}, "pay"),
        ({"pay": {"min": "۳۰ میلیون"}}, "pay"),
        ({"is_staff": True}, "draft"),
    ):
        wrong = await core.http.put(job, json={"draft": draft | bad}, headers=auth)
        assert (wrong.status_code, wrong.json().get("field")) == (422, field), wrong.text

    other = await workspace_auth(core, await sign_up(core, "Curious Other"))
    assert (await core.http.get(f"{V1}/imported", headers=other)).json() == {"items": []}
    assert (await core.http.put(job, json={"draft": draft}, headers=other)).status_code == 404
    assert (await core.http.delete(job, headers=other)).status_code == 404
    assert (await core.http.delete(job, headers=auth)).status_code == 204
    assert (await core.http.get(f"{V1}/imported", headers=auth)).json() == {"items": []}


async def test_the_pages_read_check_and_keep(core: Core, web: dict[str, Any]) -> None:
    person = await sign_up(core, "Page Bringer")
    page = await person.browser.get("/discover?lang=en")
    assert 'action="/discover/import"' in page.text
    token = _csrf(page.text)
    closed = await person.browser.post(
        "/discover/import?lang=en", data={"csrf": token, "text": "https://t.me/jobs/3"}
    )
    assert "Copy the message" in closed.text
    hostile = POST + '\n"><script>alert(1)</script>'
    check = await person.browser.post(
        "/discover/import?lang=en", data={"csrf": token, "text": hostile}
    )
    assert check.status_code == 200, check.text[:500]
    assert "<script>alert(1)" not in check.text
    assert 'value="استودیو نگار"' in check.text
    origin = re.search(r'name="origin" value="([^"]*)"', check.text)
    assert origin
    form = {
        "csrf": token, "origin": html.unescape(origin[1]), "title": "طراح محصول",
        "company": "استودیو نگار", "min": "۴۵٬۰۰۰٬۰۰۰", "max": "", "currency": "IRT",
        "period": "month", "tags": "Figma، React", "contact_kind": ["email", "phone"],
        "contact": ["jobs@negar.example", ""], "expires_at": "2026-12-30", "text": hostile,
    }  # fmt: skip
    refused = await person.browser.post(
        "/discover/imported?lang=en", data=form | {"title": "", "company": "Kept as typed"}
    )
    assert refused.status_code == 422
    assert "Kept as typed" in refused.text
    saved = await person.browser.post("/discover/imported", data=form)
    assert saved.headers["location"].endswith("done=saved"), saved.text[:500]
    async with core.rt.sessionmaker() as session:
        row = await session.scalar(select(ImportedJob).where(ImportedJob.user_id == person.user_id))
        assert row
        assert row.draft["pay"]["min"] == 45_000_000
        assert row.draft["tags"] == ["Figma", "React"]
        assert row.draft["contacts"] == [{"kind": "email", "value": "jobs@negar.example"}]
    listed = await person.browser.get("/discover/imported?lang=fa")
    assert "طراح محصول" in listed.text
    edit = await person.browser.get(f"/discover/imported?job={row.id}&lang=en")
    assert "Edit the job" in edit.text
    stranger = await sign_up(core, "Page Stranger")
    assert (await stranger.browser.get(f"/discover/imported?job={row.id}")).status_code == 404
    gone = await person.browser.post(
        f"/discover/imported/{row.id}", data={"csrf": token, "do": "remove"}
    )
    assert gone.headers["location"].endswith("done=removed")
    async with core.rt.sessionmaker() as session:
        left = await session.scalar(
            select(func.count())
            .select_from(ImportedJob)
            .where(ImportedJob.user_id == person.user_id)
        )
    assert left == 0


async def test_private_imports_find_old_similar_and_expired_jobs_across_all_pages(
    core: Core,
) -> None:
    person = await sign_up(core, "Job curator")
    other = await sign_up(core, "Other curator")
    async with core.rt.sessionmaker() as session, session.begin():
        for index in range(125):
            await job_import.save(
                session,
                user_id=person.user_id,
                draft={"title": f"Role {index}", "company": "Studio", "text": f"vacancy {index}"},
                origin={"platform": "text"},
            )
        common = {"title": "کارشناس ۱۲۳", "place": "کیش", "company": "یک تیم", "tags": ["Python"]}
        old = {"platform": "page", "url": "https://example.org/one", "posted_at": "2020-02-01"}
        twin = {"platform": "page", "url": "https://example.org/two"}
        first, _ = await job_import.save(session, user_id=person.user_id, draft=common, origin=old)
        second, _ = await job_import.save(
            session,
            user_id=person.user_id,
            draft=common | {"title": "كارشناس 123", "expires_at": "2021-01-02"},
            origin=twin,
        )
        stranger, _ = await job_import.save(
            session, user_id=other.user_id, draft=common, origin=twin
        )

    async def listing(**filters: str) -> str:
        response = await person.browser.get("/discover/imported", params={"lang": "en", **filters})
        assert response.status_code == 200, response.text[:100]
        assert stranger.id not in response.text
        return response.text

    page = await listing()
    assert "127 matches" in page
    assert 'rel="next"' in page
    assert ">Role 0<" not in page
    assert ">Role 0<" in await listing(page="۶")
    assert "1 match<" in await listing(q="Role ۱۲۴")
    matched = await listing(q="python كيش ۱۲۳", show="similar")
    assert first.id in matched
    assert second.id in matched
    assert "2 matches" in matched
    expired = await listing(show="expired")
    assert second.id in expired
    assert first.id not in expired
    review = await listing(show="review")
    assert first.id in review
    assert second.id not in review
    assert "125 matches" in await listing(show="current")
    assert "No matching jobs" in await listing(q="\u200c\u200c")
    removed = await person.browser.post(
        f"/discover/imported/{second.id}?show=similar&q=Python",
        data={"csrf": _csrf(matched), "do": "remove"},
    )
    assert removed.headers["location"].endswith("q=Python&show=similar#saved")
    assert "No matching jobs" in await listing(show="similar")
    assert first.id in await listing(q="Python")


async def test_editing_preserves_decimal_pay_search_state_and_a_newer_revision(core: Core) -> None:
    person = await sign_up(core, "Project lead")
    base = "/discover/imported"
    csrf = _csrf((await person.browser.get(base)).text)
    invalid = await person.browser.post(
        base,
        data={
            "csrf": csrf,
            "title": "",
            "origin": json.dumps(
                {"platform": "page", "url": "javascript:bad()", "posted_at": "not a date"}
            ),
        },
    )
    assert invalid.status_code == 422
    assert "javascript:bad" not in invalid.text
    form = {
        "csrf": csrf,
        "title": "Project lead",
        "company": "Design",
        "min": "۰٫۵۰",
        "max": "24.75",
        "period": "hour",
        "currency": "",
    }
    assert (await person.browser.post(base, data=form)).status_code == 303
    query = "q=project&show=current"
    listed = await person.browser.get(f"{base}?{query}&lang=en")
    link = re.search(
        r'href="(/discover/imported\?job=(imj_[A-Z0-9]+)&amp;q=project&amp;show=current)"',
        listed.text,
    )
    assert link
    opened = await person.browser.get(html.unescape(link[1]))
    assert 'value="24.75"' in opened.text
    assert 'value="0.5"' in opened.text
    assert 'href="/discover/imported?q=project&amp;show=current#saved"' in opened.text
    stamp = re.search(r'name="revision" value="([^"]+)"', opened.text)
    assert stamp
    path = f"{base}/{link[2]}?{query}"
    update = form | {"revision": stamp[1], "company": "New Studio"}
    saved = await person.browser.post(path, data=update)
    assert saved.headers["location"].endswith(f"done=changed&{query}#saved")
    for stale in (form | {"revision": stamp[1]}, update | {"do": "remove"}):
        conflict = await person.browser.post(path, data=stale)
        assert conflict.status_code == 409
        assert "New Studio" in conflict.text
    async with core.rt.sessionmaker() as session:
        item = await session.get_one(ImportedJob, link[2])
        assert item.draft["pay"]["currency"] is None
        assert item.draft["pay"]["min"] == 0.50
        assert item.draft["pay"]["max"] == 24.75
