"""Job sources: what each adapter makes of an answer in its documented shape, and that reading a
public address never becomes a way into the private network. Nothing here uses the network."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from resana_core.errors import ProblemError
from resana_core.providers import guarded
from resana_core.providers import job_sources as src
from resana_core.providers.guarded import FetchError
from resana_core.services import job_search

pytestmark = pytest.mark.anyio
PUBLIC = "93.184.216.34"
Web = dict[str, Any]


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    """Answers by ``host/path``: a body, or ``(status, headers, body)``. Unknown addresses are 404."""
    pages: Web = {}

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.host == PUBLIC  # the checked address, not the name, is connected to
        found = pages.get(request.headers["host"] + request.url.path, (404, {}, b""))
        if callable(found):
            found = found(request)
        status, headers, body = found if isinstance(found, tuple) else (200, {}, found)
        raw = body if isinstance(body, bytes) else (
            body.encode() if isinstance(body, str) else json.dumps(body).encode()
        )  # fmt: skip
        return httpx.Response(status, headers=headers, content=raw)

    async def resolve(host: str) -> list[str]:
        return pages.get(f"dns:{host}", [PUBLIC])

    monkeypatch.setattr(guarded, "TRANSPORT", httpx.MockTransport(answer))
    monkeypatch.setattr(guarded, "resolve", resolve)
    return pages


REMOTIVE = {"jobs": [{
    "id": 1, "url": "https://remotive.com/remote-jobs/dev/python-1", "title": "Python Engineer",
    "company_name": "Acme", "job_type": "full_time", "publication_date": "2026-12-20T10:00:00",
    "candidate_required_location": "Worldwide", "salary": "$90k", "tags": ["python"],
    "description": "<p>Build <b>APIs</b></p><script>alert(1)</script>",
}]}  # fmt: skip
ARBEITNOW = {"data": [{
    "slug": "py-1", "url": "https://www.arbeitnow.com/jobs/py-1", "title": "Python Engineer",
    "company_name": "Acme", "location": "Berlin", "remote": False, "job_types": ["Full time"],
    "created_at": 1797760800, "tags": [], "description": "Text",
}]}  # fmt: skip
REMOTEOK = [{"legal": "terms"}, {
    "id": "9", "url": "https://remoteok.com/remote-jobs/9", "position": "Python Engineer",
    "company": "Acme", "location": "", "date": "2026-12-20T10:00:00+00:00", "salary_min": 90000,
    "salary_max": 120000, "tags": ["python"], "description": "Text",
}]  # fmt: skip
WWR = """<?xml version="1.0" encoding="UTF-8"?><rss><channel><item>
<title>Acme: Python Engineer</title><region>Anywhere</region><category>Back-End</category>
<type>Full-Time</type><pubDate>Sun, 20 Dec 2026 10:00:00 +0000</pubDate>
<link>https://weworkremotely.com/remote-jobs/acme-python</link>
<guid>https://weworkremotely.com/remote-jobs/acme-python</guid>
<description>&lt;p&gt;Text&lt;/p&gt;</description></item></channel></rss>"""


@pytest.mark.parametrize(
    ("source", "address", "body"),
    [
        ("remotive", "remotive.com/api/remote-jobs", REMOTIVE),
        ("arbeitnow", "www.arbeitnow.com/api/job-board-api", ARBEITNOW),
        ("remoteok", "remoteok.com/api", REMOTEOK),
        ("weworkremotely", "weworkremotely.com/remote-jobs.rss", WWR),
    ],
)
async def test_a_feed_becomes_postings(web: Web, source: str, address: str, body: Any) -> None:
    web[address] = (200, {"etag": '"v1"'}, body)
    got = await src.FEEDS[source](None)
    [job] = got.items
    assert (job["source"], job["title"], job["company"]) == (source, "Python Engineer", "Acme")
    assert job["posted_at"]
    assert job["posted_at"].startswith("2026-12-20")
    assert job["url"].startswith("https://")
    assert "alert" not in job["text"]
    assert got.etag == '"v1"'

    def unchanged(request: httpx.Request) -> tuple[int, dict[str, str], bytes]:
        assert request.headers["if-none-match"] == '"v1"'
        return 304, {}, b""

    web[address] = unchanged
    assert (await src.FEEDS[source]('"v1"')).unchanged


async def test_sources_that_answer_a_search(web: Web) -> None:
    def jobicy(request: httpx.Request) -> dict[str, Any]:
        assert request.url.params["tag"] == "python data"  # a comma would widen the search
        return {"jobs": [{
            "id": 5, "url": "https://jobicy.com/jobs/5-python", "jobTitle": "Python Engineer",
            "companyName": "Acme", "jobGeo": "Europe", "jobType": ["full-time"],
            "pubDate": "2026-12-20 10:00:00", "salaryMin": 100, "salaryMax": 0,
            "salaryCurrency": "EUR", "salaryPeriod": "hourly", "jobDescription": "Text",
        }]}  # fmt: skip

    web["jobicy.com/api/jobs"] = jobicy
    [job] = (await src.QUERIES["jobicy"]("python, data")).items
    assert job["pay"] == {"min": 100.0, "max": None, "currency": "EUR", "period": "hour"}
    assert (job["type"], job["remote"], job["place"]) == ("full_time", True, "Europe")

    web["himalayas.app/jobs/api/search"] = {"jobs": [{
        "guid": "g1", "applicationLink": "https://himalayas.app/companies/acme/jobs/py",
        "title": "Python Engineer", "companyName": "Acme", "employmentType": "Contractor",
        "pubDate": 1797760800, "expiryDate": 1799760800, "minSalary": 1, "maxSalary": 2,
        "currency": "USD", "salaryPeriod": "annual", "categories": ["Back-End"],
        "locationRestrictions": ["A", "B", "C", "D", "E"], "excerpt": "Short",
    }]}  # fmt: skip
    [job] = (await src.QUERIES["himalayas"]("python")).items
    assert (job["place"], job["type"]) == ("A, B, C, D +1", "contract")
    assert job["expires_at"]
    assert job["pay"]["period"] == "year"

    web["hn.algolia.com/api/v1/search_by_date"] = {"hits": [
        {"objectID": "70", "title": "Ask HN: Who wants to be hired? (December 2026)"},
        {"objectID": "77", "title": "Ask HN: Who is hiring? (December 2026)"},
    ]}  # fmt: skip
    web["hn.algolia.com/api/v1/search"] = {"hits": [
        {"objectID": "101", "parent_id": 77, "created_at": "2026-12-20T10:00:00Z",
         "comment_text": "Acme | Python Engineer | Berlin | REMOTE<p>Mail jobs@acme.example"},
        {"objectID": "102", "parent_id": 101, "comment_text": "Is | this | open?"},
        {"objectID": "103", "parent_id": 77, "comment_text": "No columns here"},
    ]}  # fmt: skip
    [job] = (await src.QUERIES["hackernews"]("python")).items
    assert (job["company"], job["title"], job["place"]) == ("Acme", "Python Engineer", "Berlin")
    assert job["url"] == "https://news.ycombinator.com/item?id=101"
    assert "@" not in job["text"]  # a person's address is not passed on


async def test_boards_of_an_employer(web: Web) -> None:
    web["boards-api.greenhouse.io/v1/boards/acme/jobs"] = {"jobs": [{
        "id": 3, "absolute_url": "https://acme.example/careers/3", "title": "Python Engineer",
        "company_name": "Acme", "location": {"name": "Remote, EU"}, "content": "&lt;p&gt;Hi&lt;/p&gt;",
        "first_published": "2026-12-20T10:00:00-05:00", "departments": [{"name": "R&D"}],
    }]}  # fmt: skip
    got = await src.BOARDS["greenhouse"]("acme", None)
    assert (got.name, got.items[0]["remote"], got.items[0]["text"]) == ("Acme", True, "Hi")
    web["api.eu.lever.co/v0/postings/acme"] = [{
        "id": "l1", "hostedUrl": "https://jobs.eu.lever.co/acme/l1", "text": "Python Engineer",
        "categories": {"location": "Paris", "commitment": "Full-time"}, "createdAt": 1797760800000,
        "salaryRange": {"min": 5, "max": 6, "currency": "EUR", "interval": "per-year-salary"},
    }]  # fmt: skip
    [job] = (await src.BOARDS["lever"]("eu:acme", None)).items
    assert (job["place"], job["pay"]["period"], job["type"]) == ("Paris", "year", "full_time")
    web["api.ashbyhq.com/posting-api/job-board/acme"] = {"jobs": [
        {"id": "a1", "jobUrl": "https://jobs.ashbyhq.com/acme/a1", "title": "Python Engineer",
         "publishedAt": "2026-12-20T10:00:00Z", "isRemote": True, "employmentType": "FullTime"},
        {"id": "a2", "jobUrl": "https://jobs.ashbyhq.com/acme/a2", "title": "Hidden",
         "isListed": False},
    ]}  # fmt: skip
    assert [j["id"] for j in (await src.BOARDS["ashby"]("acme", None)).items] == ["a1"]


async def test_an_employers_page_is_read_only_as_its_robots_file_allows(web: Web) -> None:
    data = {"@graph": [{
        "@type": "JobPosting", "title": "Python Engineer", "datePosted": "2026-12-20",
        "hiringOrganization": {"name": "Acme"}, "url": "https://evil.example/x",
        "jobLocation": {"address": {"addressLocality": "Tehran", "addressCountry": "IR"}},
    }]}  # fmt: skip
    page = f'<h1>Jobs</h1><script type="application/ld+json">{json.dumps(data)}</script>'
    web["acme.example/careers"] = page
    [job] = (await src.BOARDS["page"]("https://acme.example/careers", None)).items
    assert (job["company"], job["place"]) == ("Acme", "Tehran, IR")
    assert job["url"] == "https://acme.example/careers"  # not the foreign address it states
    web["acme.example/robots.txt"] = "User-agent: *\nDisallow: /careers"
    with pytest.raises(FetchError) as refused:
        await src.BOARDS["page"]("https://acme.example/careers", None)
    assert refused.value.code == "denied"
    web["acme.example/about"] = "<p>No jobs</p>"
    with pytest.raises(FetchError) as empty:
        await src.BOARDS["page"]("https://acme.example/about", None)
    assert empty.value.code == "missing"


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("boards.greenhouse.io/acme", ("greenhouse", "acme")),
        ("https://boards.greenhouse.io/embed/job_board?for=acme", ("greenhouse", "acme")),
        ("https://jobs.eu.lever.co/acme/123", ("lever", "eu:acme")),
        ("https://jobs.ashbyhq.com/acme", ("ashby", "acme")),
        ("https://acme.example/jobs#open", ("page", "https://acme.example/jobs")),
    ],
)
async def test_an_address_names_its_board(address: str, expected: tuple[str, str]) -> None:
    assert src.board_of(address) == expected


@pytest.mark.parametrize(
    "address",
    ["http://acme.example/", "https://me:pw@acme.example/", "https://acme.example:8443/",
     "ftp://acme.example/", "https:///x", "https://boards.greenhouse.io/"],
)  # fmt: skip
async def test_addresses_that_are_refused_unread(address: str) -> None:
    with pytest.raises(FetchError) as refused:
        src.board_of(address)
    assert refused.value.code == "address"


@pytest.mark.parametrize(
    "answers",
    [["127.0.0.1"], ["10.1.2.3"], ["169.254.169.254"], ["::1"], ["fd00::1"], ["100.64.0.1"],
     ["::ffff:10.0.0.1"], ["64:ff9b::a00:1"], [PUBLIC, "192.168.1.1"], []],
)  # fmt: skip
async def test_a_name_that_points_inside_is_not_read(web: Web, answers: list[str]) -> None:
    web["dns:inside.example"] = answers
    web["inside.example/"] = "secret"
    with pytest.raises(FetchError) as refused:
        await guarded.fetch("https://inside.example/")
    assert refused.value.code == "address"
    web["open.example/"] = (302, {"location": "https://inside.example/"}, b"")
    with pytest.raises(FetchError) as onward:  # a redirect is checked like the first address
        await guarded.fetch("https://open.example/", hops=3)
    assert onward.value.code == "address"


async def test_redirects_sizes_and_statuses_have_limits(web: Web) -> None:
    web["a.example/"] = (302, {"location": "https://b.example/"}, b"")
    web["b.example/"] = b"x" * 5000
    assert len((await guarded.fetch("https://a.example/", hops=1)).body) == 5000
    cases: list[tuple[str, dict[str, Any], str]] = [
        ("https://a.example/", {}, "redirect"),
        ("https://a.example/", {"hops": 1, "hosts": frozenset({"a.example"})}, "address"),
        ("https://b.example/", {"most": 4000}, "too_large"),
        ("https://c.example/", {}, "missing"),
    ]
    for status, code in ((429, "busy"), (403, "denied"), (500, "unavailable")):
        web[f"s{status}.example/"] = (status, {}, b"")
        cases.append((f"https://s{status}.example/", {}, code))
    for address, options, code in cases:
        with pytest.raises(FetchError) as refused:
            await guarded.fetch(address, **options)
        assert (address, refused.value.code) == (address, code)


async def test_a_feed_cannot_declare_entities_or_point_elsewhere(web: Web) -> None:
    web["weworkremotely.com/remote-jobs.rss"] = (
        '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><r>&a;</r>'
    )
    with pytest.raises(FetchError):
        await src.FEEDS["weworkremotely"](None)
    row = {**REMOTIVE["jobs"][0]}
    web["remotive.com/api/remote-jobs"] = {"jobs": [
        {**row, "url": "https://remotive.com.evil.example/1"},
        {**row, "url": "javascript:alert(1)"},
        {**row, "title": ""},
    ]}  # fmt: skip
    assert (await src.FEEDS["remotive"](None)).items == []


def _job(source: str, **changes: Any) -> dict[str, Any]:
    made = src.posting(
        source, id=changes.pop("id", source), url=src.SOURCES[source].home + "j", **{
            "title": "Java Engineer", "company": "Acme", "posted": "2026-12-20", **changes
        },
    )  # fmt: skip
    assert made
    return made


async def test_the_same_job_of_two_sources_is_one_result() -> None:
    joined = job_search.join([
        _job("remotive", place="Berlin"),
        _job("remoteok", place="", posted="2026-12-18", pays=src.pay(5, 6, "EUR", "year")),
        _job("jobicy", place="Paris"),
        _job("weworkremotely", company="Other"),
    ])  # fmt: skip
    assert [[s["source"] for s in j["sources"]] for j in joined] == [
        ["remotive", "remoteok"], ["jobicy"], ["weworkremotely"],
    ]  # fmt: skip
    assert joined[0]["posted_at"].startswith("2026-12-18")
    assert joined[0]["pay"]["min"] == 5
    twice = job_search.join([_job("remotive", id="1"), _job("remotive", id="2")])
    assert len(twice) == 2  # one source knows its own postings apart


async def test_words_match_as_words_and_filters_are_checked() -> None:
    job = _job("remotive", tags=["Spring"], text="Not JavaScript")
    assert job_search.reasons(job, ["java", "spring", "javascript", "go"]) == [
        {"word": "java", "in": "title"},
        {"word": "spring", "in": "skill"},
        {"word": "javascript", "in": "text"},
    ]
    refused: list[dict[str, Any]] = [
        {"q": "sara@example.com"}, {"q": "۰۹۱۲۳۴۵۶۷۸۹"}, {"type": "slave"}, {"days": 5},
        {"order": "new"}, {"sources": "nowhere"}, {"q": "x" * 101},
    ]  # fmt: skip
    for raw in refused:
        with pytest.raises(ProblemError):
            job_search.clean(raw)
    query = job_search.clean({"q": "java", "remote": "1", "sources": "remotive,resana"})
    assert job_search.given(query) == {"q": "java", "remote": "1", "sources": "remotive,resana"}


async def test_every_source_states_its_terms() -> None:
    known: dict[str, Callable[..., Any]] = {**src.FEEDS, **src.QUERIES, **src.BOARDS}
    assert set(known) == set(src.SOURCES)
    for source in src.SOURCES.values():
        assert source.terms.startswith("https://")
        assert source.rule
        assert source.read_on
    assert src.SOURCES["arbeitnow"].agreement  # stays off until the operator has agreed a fee
