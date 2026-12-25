"""Populate private tracker, goal and opportunity records in the disposable fleet."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fleet_fixture import records
from harness import Core, Person, authorize


@asynccontextmanager
async def _client(
    core: Core, owner: Person, name: str, port: int, scopes: str
) -> AsyncIterator[httpx.AsyncClient]:
    token = await authorize(core, owner.browser, name + "-web", "openid profile email " + scopes)
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {token}"},
        trust_env=False,
        timeout=15,
    ) as client:
        yield client


async def seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    assert org == owner.org_id
    ids: dict[str, str] = {}
    async with _client(
        core, owner, "jaryan", 25214, "jaryan.tracker:read jaryan.tracker:write"
    ) as client:
        row = await client.post(
            "/v1/me/tracker",
            json={
                "external_url": f"https://jobs.example.test/{marker}",
                "title": f"Planner {marker}",
                "notes": "Personal tracker notes",
            },
        )
        assert row.status_code == 201, ("jaryan", row.status_code)
        ids["jaryan"] = str(row.json()["id"])

    # The job catalogue is centrally managed. Add one synthetic role, then have the
    # owner select it through the real API, subject to the usual plan limits.
    role = uuid4()
    async with records(core, "masir") as db:
        await db.execute(
            """INSERT INTO api.roles
               (id, slug, title_fa, title_en, description_fa, description_en, level, category, created_at)
               VALUES ($1, $2, $3, $4, '', '', 'junior', 'tech', now())""",
            role,
            f"planner-{marker}",
            f"برنامه‌ریز {marker}",
            f"Planner {marker}",
        )
    async with _client(core, owner, "masir", 25215, "masir.goals:read masir.goals:write") as client:
        row = await client.post("/api/v1/goals", json={"role_id": str(role), "weekly_hours": 10})
        assert row.status_code == 201, ("masir", row.status_code)
        ids["masir"] = str(row.json()["id"])
        detail = await client.get("/api/v1/goals/" + ids["masir"])
        assert detail.status_code == 200
        assert detail.json()["role_id"] == str(role)

    ids["jooya"] = await seed_jooya(core, owner, marker)
    return ids


async def seed_jooya(core: Core, owner: Person, marker: str) -> str:
    async with _client(
        core,
        owner,
        "jooya",
        25213,
        "jooya.opportunities:read jooya.opportunities:write jooya.settings:read jooya.settings:write",
    ) as client:
        setup = await client.post(
            "/v1/seekers/onboard", json={"target_roles": ["Planner"], "skills": ["SQL"]}
        )
        assert setup.status_code == 201, ("jooya", setup.status_code)
        # Seed the inbound match only. No job board is contacted and no application is made.
        opportunity = uuid4()
        async with records(core, "jooya") as db:
            saved = await db.fetchval(
                """INSERT INTO opportunities
                   (id, seeker_id, job_posting_id, cluster_key, title, company_name, remote_type,
                    salary_currency, match_score, strengths, gaps, status, source, raw_posting,
                    search_text, created_at, updated_at)
                   SELECT $1, id, $2, $2, $3, 'Example', 'any', 'IRR', 0, '[]', '[]',
                          'discovered', 'core_search', '{}', $4, now(), now()
                   FROM seekers WHERE user_id = $5 RETURNING id""",
                opportunity,
                "job_" + marker,
                "Planner " + marker,
                "planner " + marker + " example",
                owner.user_id,
            )
            assert saved == opportunity
        detail = await client.get("/v1/opportunities/" + str(opportunity))
        assert detail.status_code == 200
        assert marker in detail.json()["title"]
    return str(opportunity)
