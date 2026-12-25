"""Searches over the whole stock, not over the page in front of the person: the job board, the
workspace and the products a company uses. Each with the rights the person has at that moment."""

import asyncio
import os
import secrets
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from harness import Core, Person, accept_invitation, new_org, service, sign_up, workspace_auth
from sqlalchemy import delete, text, update

from resana_core.kit.text import fold
from resana_core.mcp.gateway import Principal
from resana_core.models import MarketJob, Org, User
from resana_core.services import marketplace

pytestmark = pytest.mark.integration
V1 = "/platform/v1"
STOCK = 130


def _job(org: Org, number: int, **fields: Any) -> MarketJob:
    job = MarketJob(
        id=f"job_{secrets.token_hex(8)}",
        org_id=org.id,
        product="core",
        external_id=secrets.token_hex(8),
        status="published",
        published_at=datetime(2026, 1, 1, tzinfo=UTC).replace(
            minute=number % 60, hour=number // 60
        ),
        **{
            "title": f"کارشناس شمارهٔ {number}",
            "city": "تهران",
            "description_fa": "شرح کار",
            "skills": [],
            **fields,
        },
    )
    job.search_text = marketplace._search_text(job, org)
    return job


@pytest.fixture
async def stock(core: Core) -> AsyncIterator[tuple[Person, str]]:
    """A company with more jobs than one page; the one a test looks for is the oldest."""
    owner = await sign_up(core, "Stock Owner")
    org = await new_org(core, owner, f"Stock {secrets.token_hex(3)}")
    owner.org_id = org
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get(Org, org)
        assert row is not None
        row.verified_at = datetime.now(UTC)
        session.add(
            _job(row, 0, title="برنامه‌نویس کیفیتِ زیمار", city="یزد", employment_type="part_time")
        )
        session.add_all([_job(row, n, skills=["زیمار"]) for n in range(1, STOCK)])
    yield owner, org
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(delete(MarketJob).where(MarketJob.org_id == org))


async def _board(core: Core, **params: str) -> str:
    page = await core.http.get("/jobs", params={"lang": "fa", **params})
    assert page.status_code == 200, page.text[:300]
    return page.text


async def _look(core: Core, person: Person, **params: str) -> httpx.Response:
    return await core.http.get(
        f"{V1}/workspace/search",
        params=params,
        headers=await workspace_auth(core, person, person.org_id),
    )


async def test_the_board_finds_the_oldest_job_however_it_is_written(
    core: Core, stock: tuple[Person, str]
) -> None:
    title = "برنامه‌نویس کیفیتِ زیمار"
    assert title not in await _board(core, q="زیمار")  # it stands on a later page
    for words in (
        "برنامه‌نویس زیمار", "برنامه نویس زیمار", "برنامهنویس زیمار", "زیمار كيفيت", "یفیت زیم",
    ):  # fmt: skip
        assert title in await _board(core, q=words), words
    # together, in the address: a shared link shows the same
    assert title in await _board(core, q="زیمار", city="يزد", employment="part_time")
    assert title not in await _board(core, q="زیمار", city="یزد", employment="full_time")
    for odd in ("%", "_", "'", "\\", "‌", "🙂", "(((" * 20):
        assert title not in await _board(core, q=f"{odd} نیست‌درجهان")


async def test_the_workspace_counts_and_pages_every_match(
    core: Core, stock: tuple[Person, str]
) -> None:
    owner, _ = stock
    first = (await _look(core, owner, q="زیمار")).json()
    assert (len(first["groups"]["jobs"]), first["totals"]["jobs"]) == (6, STOCK)
    seen: set[str] = set()
    for page in range(1, 8):
        found = (await _look(core, owner, q="زيمار", kind="jobs", page=str(page))).json()
        assert found["pages"] == 7
        seen |= {j["id"] for j in found["groups"]["jobs"]}
    assert len(seen) == STOCK
    digits = (await _look(core, owner, q="شماره 129")).json()
    assert [j["title"] for j in digits["groups"]["jobs"]] == ["کارشناس شمارهٔ 129"]
    page = await owner.browser.get("/search", params={"q": "زیمار", "org": owner.org_id or ""})
    assert "kind=jobs" in page.text


async def test_workspace_days_use_local_midnight_before_counting_and_paging(
    core: Core, stock: tuple[Person, str]
) -> None:
    owner, org = stock
    # Berlin's 23-hour day. Rows either side must stay off this page and out of totals.
    start = datetime(2026, 3, 28, 23, tzinfo=UTC)
    end = start + timedelta(hours=23)
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get_one(Org, org)
        await session.execute(
            update(User).where(User.id == owner.user_id).values(timezone="Europe/Berlin")
        )
        for i, moment in enumerate(
            (start - timedelta(seconds=1), start, end - timedelta(seconds=1), end)
        ):
            session.add(_job(row, i, title=f"Boundary {i}", created_at=moment))
    filters = dict(q="Boundary", since="2026-03-29", until="2026-03-29")
    found = (await _look(core, owner, **filters, kind="jobs", page="9")).json()
    assert (found["totals"]["jobs"], found["page"], found["pages"]) == (2, 1, 1)
    assert {j["title"] for j in found["groups"]["jobs"]} == {"Boundary 1", "Boundary 2"}
    principal = Principal(
        user_id=owner.user_id,
        org_id=org,
        agent="mcp:test",
        client_id="resana-copilot",
        scope="core.workspace:read",
    )
    call = await core.rt.ai.tools.call(principal, "core.search_workspace", filters)
    assert call.status == "ok"
    assert call.result["totals"]["jobs"] == 2
    assert {r["created_on"] for r in call.result["groups"]["jobs"]} == {"2026-03-29"}
    assert "products" not in call.result
    for bad in (
        {"since": "2026-02-30"},
        {"until": "9999-12-31"},
        {"since": "2026-04-02", "until": "2026-04-01"},
    ):
        assert (await _look(core, owner, q="Boundary", **bad)).status_code == 422


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium")
async def test_workspace_search_keeps_the_exact_result_on_return(
    core: Core, stock: tuple[Person, str]
) -> None:
    from playwright.async_api import async_playwright, expect
    from test_workspace_browser import Eyes

    owner, org = stock
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(MarketJob).where(MarketJob.org_id == org).values(title_en="Quality engineer")
        )
    async with async_playwright() as play:
        browser = await play.chromium.launch()
        eyes = Eyes(core, browser, dict(owner.browser.cookies.items()))
        for lang, width, term in (("fa", 375, "زيمار"), ("en", 1440, "Engineer")):
            page = await eyes.page({"width": width, "height": 880}, "dark")
            await eyes.go(page, f"/search?org={org}", lang)
            form = page.locator(".ws-search")
            await form.locator("[name=q]").fill(term)
            await form.locator("[name=kind]").select_option("jobs")
            for field, value in (("since", "2020-01-01"), ("until", "2035-12-31")):
                await form.locator(f"[name={field}]").evaluate("(e, v) => {e.value=v}", value)
            await form.locator("button[type=submit]").click()
            next_link = page.locator(".ws-result-grid nav a").first
            await expect(next_link).to_have_text("بعدی" if lang == "fa" else "Next")
            await next_link.click()
            await expect(page.locator(".ws-result-grid .ws-open")).to_have_count(20)
            before = page.url
            assert all(
                s in before
                for s in (
                    "page=2",
                    "kind=jobs",
                    "since=2020-01-01",
                    "until=2035-12-31",
                    f"lang={lang}",
                )
            )
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            target = page.locator(".ws-result-grid .ws-open").nth(3)
            await expect(target.locator("time")).to_be_visible()
            if lang == "en":
                await expect(target.locator("strong")).to_have_text("Quality engineer")
            await target.focus()
            await target.press("Enter")
            await page.wait_for_url("**/jobs?job=*")
            await page.go_back()
            await expect(page).to_have_url(before)
            await expect(target).to_be_focused()
            await expect(target).to_be_in_viewport()
            assert await target.evaluate(
                """a => {
                    const r = a.getBoundingClientRect();
                    return a.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
                }"""
            )
            if eyes.output:
                await page.screenshot(
                    path=Path(eyes.output) / f"search-{lang}-return.png", animations="disabled"
                )
                await page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
                await page.screenshot(
                    path=Path(eyes.output) / f"search-{lang}-filters.png", animations="disabled"
                )
            await page.context.close()
        await browser.close()
        assert not eyes.faults


async def test_a_search_shows_nothing_after_the_role_is_gone(
    core: Core, stock: tuple[Person, str]
) -> None:
    owner, org = stock
    member = await sign_up(core, "Short Stay")
    invited = await core.http.post(
        f"{V1}/orgs/{org}/invitations",
        json={"email": member.email, "role": "recruiter"},
        headers=owner.auth(org),
    )
    assert invited.status_code in (200, 201), invited.text
    await accept_invitation(core, member)
    member.org_id = org
    assert (await _look(core, member, q="زیمار")).json()["totals"]["jobs"] == STOCK

    async def role(value: str | None) -> None:
        async with core.rt.sessionmaker() as session, session.begin():
            where = {"org": org, "user": member.user_id, "role": value}
            await session.execute(
                text(
                    "DELETE FROM platform.memberships WHERE org_id=:org AND user_id=:user"
                    if value is None
                    else "UPDATE platform.memberships SET role=:role"
                    " WHERE org_id=:org AND user_id=:user"
                ),
                {k: v for k, v in where.items() if v is not None},
            )

    await role("viewer")
    less = (await _look(core, member, q="زیمار")).json()
    assert "jobs" not in less["groups"]
    assert "jobs" not in less["totals"]
    await role(None)
    assert (await _look(core, member, q="زیمار")).status_code in (403, 404)
    page = await member.browser.get("/search", params={"q": "زیمار", "org": org})
    assert "کارشناس" not in page.text


async def test_ten_thousand_jobs_are_searched_with_the_index(
    core: Core, stock: tuple[Person, str]
) -> None:
    _, org = stock
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            text(
                "INSERT INTO platform.market_jobs (id, org_id, product, external_id, status, title,"
                " description_fa, city, skills, questions, search_text, published_at,"
                " salary_visible, review_plan, created_at, updated_at)"
                " SELECT 'job_many_' || n, :org, 'core', 'many-' || n, 'published', 'حسابدار ' || n,"
                " 'شرح', 'تهران', '[]', '[]', 'حسابدار ' || md5(n::text) || ' ' || n || ' '"
                " || repeat(md5((n * 7)::text) || ' ', 40), now(), false, '{}', now(), now()"
                " FROM generate_series(1, 10000) n"
            ),
            {"org": org},
        )
        # Autovacuum cannot drain the GIN pending list inside this uncommitted bulk load.
        # Measure the normal search plan once the new trigrams are in the main index.
        await session.execute(
            text("SELECT gin_clean_pending_list('platform.ix_market_jobs_words')")
        )
        await session.execute(text("ANALYZE platform.market_jobs"))
        plan = await session.scalars(
            text(
                "EXPLAIN SELECT id FROM platform.market_jobs"
                " WHERE platform.fold(search_text) LIKE '%' || :word || '%'"
            ),
            {"word": fold("زیمار")},
        )
        assert "ix_market_jobs_words" in "\n".join(plan)
    started = time.monotonic()
    assert "برنامه‌نویس کیفیتِ زیمار" in await _board(core, q="کیفیت زیمار")
    assert time.monotonic() - started < 1


async def test_the_database_folds_text_as_python_does(core: Core) -> None:
    async with core.rt.sessionmaker() as session:
        for value in (
            "مي‌خواهم  كتابِ آبی", "ۀ أإٱآ ؤئ ى ة", "۰۱۲۳ ٤٥٦ 789", "Senior  PYTHON\tDev", "ـمدیـر‌\u200f",
            "قُرآن", "a%b_c\\d",
        ):  # fmt: skip
            got = await session.scalar(text("SELECT platform.fold(:value)"), {"value": value})
            assert got == fold(value), value


async def test_the_products_of_a_company_are_searched_as_the_person(
    core: Core, testprod: str
) -> None:
    owner = await sign_up(core, "Products Owner")
    org = await new_org(core, owner, f"Records {secrets.token_hex(3)}", install=False)
    owner.org_id = org
    origin = testprod.removesuffix("/mcp")
    async with httpx.AsyncClient(base_url=origin, timeout=20) as product:
        for of, titles, page in (
            (org, [f"Laleh record {n}" for n in range(8)], None),
            (org, ["Laleh elsewhere"], "https://elsewhere.example/x"),
            ("org_other", ["Laleh of another company"], None),
        ):
            put = await product.post(
                "/records", json={"org_id": of, "titles": titles, "page": page}
            )
            assert put.status_code == 201

    async def page_of(q: str, **more: str) -> str:
        found = await owner.browser.get(
            "/search", params={"q": q, "org": org, "lang": "en", **more}, timeout=40
        )
        assert found.status_code == 200, found.text[:300]
        return found.text

    before = await page_of("Laleh")
    assert 'data-product="testprod"' not in before
    assert "Laleh record" not in before
    installed = await core.http.put(
        f"{V1}/orgs/{org}/products/testprod", headers=owner.auth(org), json={}
    )
    assert installed.status_code in (200, 201), installed.text
    found = await page_of("Laleh")
    assert 'data-product="testprod"' in found
    assert "Laleh record 0" in found
    assert f"{origin}/offers/off_" in found
    assert "elsewhere.example" not in found  # a product cannot send people to another site
    assert "another company" not in found
    scoped = await page_of("Laleh", kind="product:testprod")
    assert 'value="product:testprod" selected' in scoped
    assert "Laleh record 0" in scoped
    assert "Search everywhere" in scoped
    assert "Showing 6 of 9" in scoped
    dated = await page_of("Laleh", since="2026-02-01")
    assert "Laleh record" not in dated
    assert "Core records only" in dated
    unsupported = await page_of("Laleh", kind="product:testprod", until="2026-02-01")
    assert "Laleh record" not in unsupported
    assert "Remove the dates" in unsupported
    assert 'data-product="testprod"' not in await page_of("\u200c\u200c", kind="products")
    stale = await page_of("Laleh", kind="product:uninstalled")
    assert "Laleh record" not in stale
    # The first accessible organization has the same product and matching data.
    # A bookmark naming an inaccessible organization must not fall back to it.
    wrong_org = await owner.browser.get(
        "/search", params={"org": "org_lost", "q": "Laleh", "kind": "product:testprod"}
    )
    assert wrong_org.status_code == 404
    assert "Laleh record" not in wrong_org.text
    silent = await page_of("silence", kind="products")
    assert "did not answer" in silent


async def test_a_held_limit_cannot_be_passed_by_two_requests_at_once(core: Core) -> None:
    owner = await sign_up(core, "Limit Owner")
    org = await new_org(core, owner, f"Limit {secrets.token_hex(3)}")
    fori = await service(core, "fori-api")

    async def hold(quantity: int, key: str) -> httpx.Response:
        return await core.http.post(
            f"{V1}/usage/reservations",
            json={"org_id": org, "unit": "sms", "quantity": quantity},
            headers={**fori, "Idempotency-Key": key},
        )

    both = await asyncio.gather(hold(200, "a"), hold(200, "b"))  # the trial plan has 300
    assert sorted(r.status_code for r in both) == [201, 402]
    refused = next(r for r in both if r.status_code == 402).json()
    assert refused["code"] == "CORE_QUOTA_EXCEEDED"
    assert (refused["limit"], refused["used"], refused["reserved"]) == (300, 0, 200)
    won = next(r for r in both if r.status_code == 201).json()
    key = "a" if both[0].status_code == 201 else "b"
    assert (won["left"], won["remaining"]) == (200, 100)
    assert (await hold(200, key)).json()["id"] == won["id"]
    assert (await hold(150, key)).status_code == 409

    async def report(key: str) -> dict[str, Any]:
        sent = await core.http.post(
            f"{V1}/usage",
            json={"org_id": org, "unit": "sms", "quantity": 1, "reservation_id": won["id"]},
            headers={**fori, "Idempotency-Key": key},
        )
        assert sent.status_code == 202, sent.text
        out: dict[str, Any] = sent.json()
        return out

    assert (await report("done-1"))["replayed"] is False
    assert (await report("done-1"))["replayed"] is True  # told twice, counted once
    seen = await core.http.get(f"{V1}/entitlements", params={"org_id": org}, headers=fori)
    assert (seen.json()["usage"]["sms"], seen.json()["reserved"]["sms"]) == (1, 199)
    # another product cannot give it back
    other = await service(core, "moaref-api")
    path = f"{V1}/usage/reservations/{won['id']}?org_id={org}"
    assert (await core.http.delete(path, headers=other)).status_code in (403, 404)
    freed = await core.http.delete(path, headers=fori)
    assert freed.json()["freed"] == 199
    assert (await hold(299, "c")).status_code == 201
