"""Private drafts for the opt-in Core product fleet. Product workers are disabled."""

import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx
from fleet_fixture import records
from harness import Core, Person, authorize

_SERVICES = {
    "kadr": ("kadr-web", 25201),
    "pazira": ("pazira", 25202),
    "ahanroba": ("ahanroba-web", 25203),
}


@asynccontextmanager
async def _api(
    core: Core, owner: Person, org: str, product: str, scopes: str
) -> AsyncIterator[httpx.AsyncClient]:
    if not __debug__ or os.getenv("CORE_TEST_PRODUCT_FLEET") != "1":
        raise RuntimeError("Requires the opt-in OpenSandbox fleet")
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert owner.org_id == org
    assert org
    client_id, port = _SERVICES[product]
    base = f"http://127.0.0.1:{port}"
    registry = await core.rt.registry()
    assert registry.products[product].mcp["url"].rstrip("/") == f"{base}/mcp"
    token = await authorize(core, owner.browser, client_id, "openid profile email " + scopes)
    async with httpx.AsyncClient(
        base_url=base,
        headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org},
        trust_env=False,
        follow_redirects=False,
        timeout=20,
    ) as client:
        yield client


async def seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    assert os.getenv("CORE_TEST_PRODUCT_FLEET") == "1"
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert 2 <= len(marker.strip()) <= 80
    entries = (
        (
            "kadr",
            "jobs",
            "/v1/jobs",
            {
                "title": f"Backend engineer {marker}",
                "city": "Tehran",
                "description_en": "Build internal reporting tools in Python and maintain our PostgreSQL queries.",
            },
        ),
        (
            "pazira",
            "new_hires",
            "/v1/new-hires",
            {
                "name_fa": "همکار آزمایشی",
                "mobile": "09120000193",
                "position_title": f"Data engineer {marker}",
                "department": "Operations",
                "start_date": (datetime.now(UTC).date() + timedelta(days=14)).isoformat(),
            },
        ),
        (
            "ahanroba",
            "missions",
            "/v1/missions",
            {
                "title": f"Support engineer {marker}",
                "brief": "Find support engineers with experience troubleshooting Python services.",
                # The internal planning message is left in the disposable outbox.
                "sources": ["own"],
            },
        ),
    )
    expected: dict[str, str] = {}
    for product, resource, path, body in entries:
        scope = f"{product}.{resource}"
        async with _api(core, owner, org, product, f"{scope}:read {scope}:write") as client:
            response = await client.post(
                path, json=body, headers={"Idempotency-Key": secrets.token_hex(16)}
            )
        assert response.status_code == 201, (product, response.status_code)
        data = response.json()
        assert data["status"] == "draft"
        assert not data.get("invited_at")
        assert isinstance(data["id"], str)
        assert data["id"]
        expected[product] = data["id"]
    return expected


async def _get(client: httpx.AsyncClient, path: str, **params: str) -> Any:
    response = await client.get(path, params=params)
    assert response.status_code == 200, (path, response.status_code)
    return response.json()


async def prepare_workflows(
    core: Core, owner: Person, org: str, marker: str, seeds: dict[str, str]
) -> dict[str, str]:
    """Prepare unpublished records for the separate guided-read workspace, after seed()."""
    if not __debug__ or os.getenv("CORE_TEST_POPULATED_FLEET") != "1":
        raise RuntimeError("Requires the opt-in populated OpenSandbox fleet")
    assert owner.org_id == org
    assert 2 <= len(marker.strip()) <= 80

    # list_jobs defaults to open. Even a manual publication would emit a published
    # event. Change only this owner's private fixture, without creating any posting.
    title = f"Backend engineer {marker}"
    async with records(core, "kadr") as db:
        opened = await db.fetchval(
            """
            UPDATE kadr_api.jobs AS j SET status = 'open'
            WHERE j.tenant_id = $1 AND j.id = $2 AND j.title = $3 AND j.owner_id = $4
              AND j.status = 'draft' AND j.published_at IS NULL
              AND NOT EXISTS (SELECT 1 FROM kadr_api.job_postings p WHERE p.job_id = j.id)
            RETURNING j.id
            """,
            org,
            seeds["kadr"],
            title,
            owner.user_id,
        )
        assert opened == seeds["kadr"]
    async with _api(core, owner, org, "kadr", "kadr.jobs:read") as client:
        jobs = await _get(client, "/v1/jobs", status="open", q=marker)
        (job,) = jobs["items"]
        assert job["id"] == opened
        assert job["title"] == title
        assert job["status"] == "open"
        assert job["published_at"] is None
        assert job["channels"] == []

    # A mission already owns a team pool. Verify that exact relationship rather than
    # introducing another collection with a similar name.
    async with _api(core, owner, org, "ahanroba", "ahanroba.pools:read") as client:
        pools = await _get(client, "/v1/pools")
        (pool,) = [row for row in pools if row["mission_id"] == seeds["ahanroba"]]
        assert marker in pool["name"]
        assert pool["visibility"] == "team"
        assert pool["owner_id"] == owner.user_id
        assert pool["member_count"] == 0

    scopes = "pazira.new_hires:read pazira.tasks:read pazira.tasks:write"
    async with _api(core, owner, org, "pazira", scopes) as client:
        path = "/v1/new-hires/" + seeds["pazira"]
        hire = await _get(client, path)
        assert hire["status"] == "draft"
        assert hire["invited_at"] is None
        assert hire["position_title"] == f"Data engineer {marker}"
        template_id = hire["onboarding_template_id"]
        assert isinstance(template_id, str)
        assert template_id.startswith("otpl_")
        template = await _get(client, "/v1/onboarding-templates/" + template_id)
        assert template["id"] == template_id
        assert template["is_default"] is True
        assert len(template["tasks"]) == 6

        # A draft has tasks already. Give it one local, unpublished first-day
        # activity. No attendees, calendar integration, invitations or publication.
        agenda = path + "/agenda"
        assert (await _get(client, agenda))["items"] == []
        start = datetime.combine(date.fromisoformat(hire["start_date"]), time(6, 30), tzinfo=UTC)
        activity = f"Orientation {marker}"
        response = await client.post(
            agenda,
            headers={"Idempotency-Key": secrets.token_hex(16)},
            json={"title": activity, "starts_at": start.isoformat()},
        )
        assert response.status_code == 201, response.status_code
        (created,) = response.json()["items"]
        (saved,) = (await _get(client, agenda))["items"]
        assert saved["id"] == created["id"]
        assert saved["new_hire_id"] == seeds["pazira"]
        assert saved["title"] == activity
        assert saved["published_at"] is None
        assert saved["with_user_ids"] == []
        assert saved["meeting_url"] is None
    return {"onboarding_template_id": template_id, "new_hire_id": seeds["pazira"]}


def validate_workflow(
    tool: str, result: dict[str, Any], values: dict[str, Any], marker: str
) -> None:
    """Check product MCP results before guidance reduces them to aggregate facts."""
    assert not result.get("error")
    assert "cut" not in result
    assert "truncated" not in result
    if tool == "kadr.list_jobs":
        assert values["job"].casefold() == marker.casefold()
        assert result["total"] == 1
        assert result["next_cursor"] is None
        (job,) = result["items"]
        assert job["job_id"].startswith("job_")
        assert job["title"] == f"Backend engineer {marker}"
        assert job["status"] == "open"
        assert job["channels"] == []
        assert job["headcount"] == 1
        assert job["hired_count"] == 0
        assert job["counts"] == {"total": 0, "new": 0, "needs_review": 0}
    elif tool == "ahanroba.list_pools":
        (pool,) = [row for row in result["items"] if marker in row["name"]]
        assert pool["name"].endswith(f"Support engineer {marker}")
        assert pool["pool_id"].startswith("pool_")
        assert pool["mission_id"]
        assert pool["mine"] is True
        assert pool["visibility"] == "team"
        assert pool["members"] == 0
        assert pool["by_stage"] == {}
    elif tool == "pazira.draft_onboarding_plan":
        assert result["onboarding_template_id"] == values["onboarding_template_id"]
        assert result["template_version"] >= 1
        tasks = {task["template_task_id"]: task for task in result["tasks"]}
        assert result["count"] == len(result["tasks"]) == len(tasks) == 8
        assert result["required_count"] == sum(t["required"] for t in tasks.values()) == 7
        assert tasks["goals_30"]["depends_on"] == ["first_week_plan"]
        assert tasks["first_week_plan"]["owner_role"] == "manager"
        assert tasks["fixed:insurance_list"]["kind"] == "insurance_list_reminder"
        assert tasks["fixed:personnel_file"]["kind"] == "personnel_file"
        assert tasks["first_lunch"]["required"] is False
        assert date.fromisoformat(tasks["goals_30"]["due_date"]) > date.fromisoformat(
            result["start_date"]
        )
    elif tool in {"pazira.get_onboarding_status", "pazira.get_first_week_plan"}:
        if tool == "pazira.get_onboarding_status":
            (hire,) = result["items"]
            assert result["next_cursor"] is None
            assert hire["status"] == "draft"
            assert hire["tasks"] == {"total": 8, "done": 0, "overdue": 0}
            assert hire["documents"] == {"required": 0, "accepted": 0, "missing": 0}
            assert hire["offer_status"] is None
            assert hire["contract_status"] is None
        else:
            hire = result["new_hire"]
            (item,) = result["items"]
            assert result["published"] is False
            assert item["published"] is False
            assert item["item_id"].startswith("agd_")
            assert item["title"] == f"Orientation {marker}"
            assert item["online"] is False
            assert item["with_user_ids"] == []
            assert (
                datetime.fromisoformat(item["starts_at"]).date().isoformat() == hire["start_date"]
            )
        assert hire["new_hire_id"] == values["new_hire_id"]
        assert hire["position_title"] == f"Data engineer {marker}"
        assert {"mobile", "email", "mobile_masked"}.isdisjoint(hire)
    else:
        raise AssertionError(f"Unexpected recruiting workflow tool: {tool}")
