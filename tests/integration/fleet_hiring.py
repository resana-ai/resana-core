"""Create three private workspace-search records with actual product requests."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import httpx
from fleet_fixture import records
from harness import Core, Person, authorize

from resana_core.kit.ids import new_id


@asynccontextmanager
async def _client(
    core: Core, owner: Person, product: str, number: int, scopes: str
) -> AsyncIterator[httpx.AsyncClient]:
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert owner.org_id
    name = "niroo-web" if product == "niroo" else product
    token = await authorize(core, owner.browser, name, "openid profile email " + scopes)
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{number}",
        headers={"Authorization": f"Bearer {token}", "X-Resana-Org": owner.org_id},
        trust_env=False,
        timeout=15,
    ) as client:
        yield client


async def _post(client: httpx.AsyncClient, path: str, **body: Any) -> dict[str, Any]:
    response = await client.post(
        "/v1/" + path, json=body, headers={"Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 201, (path, response.status_code)
    return dict(response.json())


async def seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    assert org == owner.org_id
    async with _client(core, owner, "fori", 25204, "fori.branches:write fori.branches:read") as api:
        branch = await _post(
            api,
            "branches",
            code="Q-" + marker[-10:],
            name="Branch " + marker,
            city="تهران",
            address_text="تهران، میدان نمونه",
        )
        assert marker in branch["name"]

    async with _client(
        core, owner, "moaref", 25205, "moaref.programs:write moaref.jobs:write moaref.jobs:read"
    ) as api:
        program = await _post(api, "programs", name="Internal referrals")
        job = await _post(
            api, "jobs", program_id=program["id"], title="Planner " + marker, status="draft"
        )
        assert job["status"] == "draft"

    async with _client(
        core, owner, "niroo", 25206, "niroo.hires:read niroo.hires:write niroo.settings:write"
    ) as api:
        business = await _post(api, "business", name="Private fleet", city="تهران")
        api.headers["X-Resana-Org"] = business["id"]
        # No hosted inference is configured. Save a new intake and edit its title
        # with the displayed version, without publishing an advertisement.
        project = await _post(
            api, "hires", text="I need an experienced barista for the evening shift in Shiraz"
        )
        path = "/v1/hires/" + project["hire_id"]
        current = await api.get(path)
        assert current.status_code == 200
        assert current.headers.get("ETag")
        result = await api.patch(
            path,
            json={"role_title": "Barista " + marker},
            headers={"If-Match": current.headers["ETag"], "Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 200
        assert marker in result.text
    return {"fori": branch["id"], "moaref": job["id"], "niroo": project["hire_id"]}


async def prepare_workflows(
    core: Core, owner: Person, org: str, marker: str, seeds: dict[str, str]
) -> dict[str, str]:
    """Give the owner one referral opening without publishing a campaign or sending mail."""
    assert owner.org_id == org
    async with records(core, "moaref") as db:
        program = await db.fetchval(
            """UPDATE referable_jobs SET status = 'open'
               WHERE id = $1 AND tenant_id = $2 AND status = 'draft' AND title = $3
               RETURNING program_id""",
            seeds["moaref"],
            org,
            "Planner " + marker,
        )
        assert program
        updated = await db.execute(
            """UPDATE programs SET status = 'active'
               WHERE id = $1 AND tenant_id = $2 AND status = 'draft'""",
            program,
            org,
        )
        assert updated == "UPDATE 1"
        member = await db.fetchval(
            """SELECT status FROM members WHERE tenant_id = $1 AND resana_user_id = $2""",
            org,
            owner.user_id,
        )
        if member is None:
            await db.execute(
                """INSERT INTO members
                   (id, tenant_id, resana_user_id, name, status, leaderboard_opt_in,
                    show_name_on_links, channel_links, channels, language, name_search, joined_at)
                   VALUES ($1, $2, $3, 'Workflow reader', 'active', false, false,
                           '{}'::jsonb, '[]'::jsonb, 'en', 'workflow reader', now())""",
                new_id("mem"),
                org,
                owner.user_id,
            )
        else:
            assert member == "active"
    return {"branch_id": seeds["fori"], "hire_id": seeds["niroo"], "referral_id": seeds["moaref"]}


def validate_workflow(
    tool: str, result: dict[str, Any], values: dict[str, Any], marker: str
) -> None:
    """Check the owner's private draft or unadvertised opening, never just a 200 response."""
    if tool == "fori.list_branches":
        (branch,) = result["items"]
        assert branch["branch_id"] == values["branch_id"]
        assert branch["name"] == "Branch " + marker
    elif tool == "fori.get_branch_funnel":
        assert result["stages"]["views"] == 0
        assert result["stages"]["started"] == 0
        assert isinstance(result["rates"], dict)
        assert isinstance(result["by_channel"], list)
    elif tool == "moaref.list_referable_jobs":
        (opening,) = result["items"]
        assert opening["job_id"] == values["referral_id"]
        assert opening["title"] == "Planner " + marker
    elif tool == "niroo.list_hires":
        (hire,) = result["items"]
        assert hire["hire_id"] == values["hire_id"]
        assert hire["role_title"] == "Barista " + marker
        assert hire["state"] in {"intake", "salary", "ad_draft"}
        assert hire["headcount"] >= 1
        assert hire["candidates_count"] == 0
    elif tool == "niroo.get_hire_summary":
        assert result["hire_id"] == values["hire_id"]
        assert result["funnel"] == dict.fromkeys(
            ("views", "starts", "completions", "shortlisted", "interviews", "hired"), 0
        )
    else:
        raise AssertionError(tool)
