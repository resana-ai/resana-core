"""Seed the isolated product fleet through the same HTTP APIs as the web apps.

Use Core's signed-in search reader for private Separ titles. A general agent
can only find cases by kind and day. The public Tajrobe profile and offering
never carry the marker. Only the private question does.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from fleet_fixture import records as fixture_records
from harness import Core, Person, authorize, sign_up

from resana_core import scopes
from resana_core.mcp.gateway import Principal

PORTS = {"vitrin": 25212, "separ": 25216, "tajrobe": 25217}


async def _create(
    http: httpx.AsyncClient,
    product: str,
    path: str,
    token: str,
    body: dict[str, object],
    org: str | None = None,
) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    if org:
        headers["X-Resana-Org"] = org
    response = await http.post(
        f"http://127.0.0.1:{PORTS[product]}/v1/{path}", headers=headers, json=body
    )
    assert response.status_code == 201, (product, path, response.status_code)
    return str(UUID(response.json()["id"]))


async def seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    """All accounts, notifications and records stay inside the disposable fleet."""
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert 2 <= len(marker.strip()) <= 80
    assert any(c.isalnum() for c in marker)
    registry = await core.rt.registry()
    for product, port in PORTS.items():
        actual = registry.products[product].mcp["url"].rstrip("/")
        assert actual == f"http://127.0.0.1:{port}/mcp"

    async with httpx.AsyncClient(trust_env=False, timeout=15) as http:
        records = {}
        for name, collection in (("vitrin", "resumes"), ("separ", "cases")):
            token = await authorize(
                core,
                owner.browser,
                f"{name}-web",
                f"openid profile email {name}.{collection}:read {name}.{collection}:write",
            )
            body: dict[str, object] = {"title": marker}
            if name == "separ":
                body["kind"] = "offer"
            records[name] = await _create(http, name, collection, token, body, org)

        # Sign-up uses the harness's Mailpit capture. No product notification
        # worker runs in the isolated API fleet. Both profiles are synthetic.
        mentor = await sign_up(
            core,
            "Fleet Mentor",
            client_id="tajrobe-web",
            scope="openid profile email tajrobe.mentor:read tajrobe.mentor:write",
        )
        try:
            assert mentor.user_id != owner.user_id
            await _create(
                http,
                "tajrobe",
                "mentors/me",
                mentor.token,
                {
                    "display_name": "Example Mentor",
                    # Unique across repeated runs but unrelated to the private marker.
                    "headline": f"Interview preparation cohort{uuid4().hex[:12]}",
                    "industry": "Engineering",
                    "bio": "Practice technical interviews with a mentor.",
                },
            )
            offering = await _create(
                http,
                "tajrobe",
                "offerings",
                mentor.token,
                {
                    "offering_type": "short_question",
                    "title": "Interview practice",
                    "description": "Ask one question about an interview.",
                    "is_free": True,
                    "price_toman": 0,
                },
            )
        finally:
            await mentor.browser.aclose()

        learner = await authorize(
            core,
            owner.browser,
            "tajrobe-web",
            "openid profile email tajrobe.questions:read tajrobe.questions:write",
        )
        records["tajrobe"] = await _create(
            http,
            "tajrobe",
            "questions",
            learner,
            {"offering_id": offering, "question_text": f"How can I explain this project? {marker}"},
            org,
        )
        return records


async def _mentor_session(core: Core, owner: Person, question: str) -> dict[str, str]:
    """A future session in the booking history, without checkout, room or invitations."""
    offering, booking = uuid4(), uuid4()
    start = (datetime.now(UTC) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    async with fixture_records(core, "tajrobe") as db:
        mentor = await db.fetchrow(
            """SELECT m.id, m.headline
               FROM question_threads q JOIN mentor_profiles m ON m.id = q.mentor_id
               WHERE q.id = $1 AND q.mentee_id = $2 AND m.user_id <> $2 AND m.is_active""",
            UUID(question),
            owner.user_id,
        )
        assert mentor
        assert mentor["headline"].startswith("Interview preparation cohort")
        await db.execute(
            """INSERT INTO offerings
               (id, mentor_id, offering_type, title, description, duration_minutes,
                price_toman, is_free, language, intake_questions, is_active, created_at)
               VALUES ($1, $2, 'session_1on1', 'Mock interview', 'Practice explaining a project.',
                       45, 0, true, 'en', '[]', true, now())""",
            offering,
            mentor["id"],
        )
        await db.execute(
            """INSERT INTO session_bookings
               (id, booking_code, offering_id, mentor_id, mentee_id, start_time_utc,
                end_time_utc, price_toman_snapshotted, cancellation_policy, status,
                pre_session_goal, intake_answers, pre_session_files, escrow_held,
                has_connection_rescheduled, reschedule_proposals, reminders_sent,
                preparation, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, 0, '{}', 'confirmed',
                       'Practice explaining a project.', '[]', '[]', false, false, '[]',
                       '[]', '{}', now())""",
            booking,
            "TEST" + booking.hex[:12],
            offering,
            mentor["id"],
            owner.user_id,
            start,
            start + timedelta(minutes=45),
        )
    return {
        "mentor_job": mentor["headline"],
        "tajrobe_mentor": str(mentor["id"]),
        "tajrobe_offering": str(offering),
        "tajrobe_session": str(booking),
        "tajrobe_start": start.isoformat(),
    }


async def _saved_jobs(core: Core, owner: Person, tracker: str, marker: str) -> dict[str, str]:
    """Populate the disposable PostgreSQL catalogue with no crawl, indexer or alert."""
    active, closed = uuid4(), uuid4()
    async with fixture_records(core, "jaryan") as db:
        user = await db.fetchval(
            """UPDATE tracker_items t SET next_action_at = now() + interval '1 day'
               FROM users u WHERE u.id = t.user_id AND u.core_user_id = $1
               AND t.id = $2 AND t.title = $3 RETURNING t.user_id""",
            owner.user_id,
            UUID(tracker),
            "Planner " + marker,
        )
        assert user is not None
        for job, status, role in (
            (active, "active", "Planner"),
            (closed, "closed", "Planner assistant"),
        ):
            title = f"{role} {marker}"
            await db.execute(
                """INSERT INTO canonical_jobs
                   (id, title, company, is_remote, skills, search_text, published_at,
                    first_seen_at, last_seen_at, closed_at, scam_score, quality_tier,
                    source_count, redistribution, display_full_text, status, version,
                    search_indexed_version, updated_at)
                   VALUES ($1, $2, 'Example', false, '[]', $3, now(), now(), now(),
                           CASE WHEN $4::text = 'closed' THEN now() END,
                           0, 2, 0, false, false, $4, 1, 0, now())""",
                job,
                title,
                title.lower() + " example",
                status,
            )
            await db.execute(
                """INSERT INTO saved_jobs (id, user_id, job_id, saved_at)
                   VALUES ($1, $2, $3, now())""",
                uuid4(),
                user,
                job,
            )
    return {"jaryan_open": str(active), "jaryan_closed": str(closed), "jaryan_tracker": tracker}


async def _waiting_application(core: Core, owner: Person, opportunity: str) -> dict[str, str]:
    """Jooya's assisted handoff is waiting for a person, with no recipient or sent event."""
    application = uuid4()
    async with fixture_records(core, "jooya") as db:
        saved = await db.fetchval(
            """WITH package AS (
                 INSERT INTO application_packages
                    (id, opportunity_id, seeker_id, cover_letter, screening_answers,
                     fact_lock_provenance, status, created_at, updated_at)
                 SELECT $1, o.id, o.seeker_id, 'Private practice letter', '{}', '[]',
                        'prepared', now(), now()
                 FROM opportunities o JOIN seekers s ON o.seeker_id = s.id
                 WHERE o.id = $2 AND s.user_id = $3
                 RETURNING id, seeker_id
               )
               INSERT INTO application_submissions
                  (id, package_id, seeker_id, channel, status, created_at, updated_at)
               SELECT $4, id, seeker_id, 'assisted', 'awaiting_user', now(), now()
               FROM package RETURNING id""",
            uuid4(),
            UUID(opportunity),
            owner.user_id,
            application,
        )
        assert saved == application
    return {"jooya_opportunity": opportunity, "jooya_application": str(application)}


async def _weekly_task(
    core: Core, owner: Person, org: str, goal: str, marker: str
) -> dict[str, str]:
    """Let Masir calculate the current Jalali week and initialize its empty plan."""
    name = "masir.get_next_steps"
    principal = Principal(
        user_id=owner.user_id,
        org_id=org,
        agent="resana.talent_copilot",
        client_id=core.rt.settings.copilot_client_id,
        scope=" ".join(sorted(scopes.AGENT)),
        tools=(name,),
    )
    initial = await core.rt.ai.tools.call(principal, name, {"goal_id": goal})
    assert initial.status == "ok"
    assert initial.tool_class == "read"
    assert isinstance(initial.result, dict)
    assert initial.result["tasks"] == []
    week = initial.result["week"]
    year, number = week.split("-W")
    assert year.isdecimal()
    assert number.isdecimal()
    assert 1 <= int(number) <= 53
    # The owner adds a task through the same authenticated route as Masir's web app.
    token = await authorize(
        core, owner.browser, "masir-web", "openid profile email masir.goals:read masir.goals:write"
    )
    async with httpx.AsyncClient(trust_env=False, timeout=15) as http:
        response = await http.post(
            f"http://127.0.0.1:25215/api/v1/weekly-plans/{year}/{number}/tasks",
            params={"goal_id": goal},
            headers={"Authorization": f"Bearer {token}"},
            json={"title": f"Practice SQL {marker}", "estimated_hours": 1.5},
        )
    assert response.status_code == 201, ("masir", response.status_code)
    return {"masir_week": week, "masir_task": str(UUID(response.json()["id"]))}


async def prepare_workflows(
    core: Core, owner: Person, org: str, marker: str, seeds: dict[str, str]
) -> dict[str, str]:
    """Extend one fresh fleet_personal + fleet_talent owner for the nine read-only guides.

    The catalogue rows exist only in this separate workflow test, never in the
    private-search visibility test. Only mentor_job is an additional playbook input.
    The other fields are expected results and must stay in the test harness.
    """
    assert owner.org_id == org
    assert org
    assert marker.strip()
    assert len(marker) <= 80
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    registry = await core.rt.registry()
    ports = PORTS | {"jooya": 25213, "jaryan": 25214, "masir": 25215}
    for name, port in ports.items():
        assert registry.products[name].mcp["url"].rstrip("/") == f"http://127.0.0.1:{port}/mcp"
        assert str(UUID(seeds[name])) == seeds[name]
    values = {"vitrin_resume": seeds["vitrin"], "separ_case": seeds["separ"]}
    values.update(await _mentor_session(core, owner, seeds["tajrobe"]))
    values.update(await _saved_jobs(core, owner, seeds["jaryan"], marker))
    values.update(await _waiting_application(core, owner, seeds["jooya"]))
    values.update(await _weekly_task(core, owner, org, seeds["masir"], marker))
    return values


def validate_workflow(
    tool: str, result: dict[str, Any], values: dict[str, Any], marker: str
) -> None:
    """Check each real MCP result before transforming it into aggregate guidance."""
    assert not result.get("error")
    assert "cut" not in result
    assert "truncated" not in result
    assert not result.get("next_cursor")
    assert not result.get("more")
    if tool != "masir.get_next_steps":
        expected = 2 if tool == "jaryan.list_saved_jobs" else 1
        assert isinstance(result["total"], int)
        assert not isinstance(result["total"], bool)
        assert result["total"] == expected
    if tool == "vitrin.list_resumes":
        (resume,) = result["items"]
        assert resume["resume_id"] == values["vitrin_resume"]
        assert resume["title"] == marker
        assert resume["kind"] == "master"
        assert resume["last_score"] is None
        assert set(resume["languages"]) == {"fa", "en"}
        assert "content" not in resume
    elif tool == "separ.list_my_cases":
        (case,) = result["items"]
        assert case["case_id"] == values["separ_case"]
        assert case["kind"] == "offer"
        assert case["latest_review"] is None
        assert case["title"].startswith("پروندهٔ ")
        assert marker not in str(result)
        assert case["page"].endswith("/cases/" + values["separ_case"])
    elif tool == "jaryan.search_jobs":
        (opening,) = result["items"]
        assert values["job"] == marker
        assert opening["job_id"] == values["jaryan_open"]
        assert opening["title"] == f"Planner {marker}"
        assert opening["employer"]["name"] == "Example"
        assert opening["url"].endswith("/jobs/" + values["jaryan_open"])
    elif tool == "jaryan.list_saved_jobs":
        assert len(result["items"]) == 2
        assert {r["job_id"]: r["status"] for r in result["items"]} == {
            values["jaryan_open"]: "open",
            values["jaryan_closed"]: "closed",
        }
        assert all(marker in r["title"] and r["employer"] == "Example" for r in result["items"])
    elif tool == "jaryan.list_tracked_applications":
        (tracked,) = result["items"]
        assert tracked["item_id"] == values["jaryan_tracker"]
        assert tracked["title"] == f"Planner {marker}"
        assert tracked["stage"] == "saved"
        assert tracked["next_action_at"]
        assert "notes" not in tracked
        assert "Personal tracker notes" not in str(result)
    elif tool == "jooya.list_jooya_opportunities":
        (match,) = result["opportunities"]
        assert match["opportunity_id"] == values["jooya_opportunity"]
        assert match["title"] == f"Planner {marker}"
        assert match["company_name"] == "Example"
        assert match["status"] == "discovered"
        assert match["match_score"] == 0
        assert match["found_at"]
        assert result["found_after"]
    elif tool == "jooya.list_jooya_applications":
        (application,) = result["applications"]
        assert application["application_id"] == values["jooya_application"]
        assert application["opportunity_id"] == values["jooya_opportunity"]
        assert application["title"] == f"Planner {marker}"
        assert application["company_name"] == "Example"
        assert application["status"] == "awaiting_user"
        assert application["channel"] == "assisted"
        assert application["submitted_at"] is None
        assert application["employer_status"] is None
        assert "Private practice letter" not in str(result)
    elif tool == "masir.get_next_steps":
        (task,) = result["tasks"]
        assert result["week"] == values["masir_week"]
        assert task["task_id"] == values["masir_task"]
        assert task["title"] == f"Practice SQL {marker}"
        assert task["type"] == "project"
        assert task["status"] == "pending"
        assert task["est_minutes"] == 90
        assert result["progress"] == {"done_minutes": 0, "planned_minutes": 600}
        assert result["note"]
        assert result["next_milestone"] is None
    elif tool == "tajrobe.find_mentors":
        (mentor,) = result["mentors"]
        assert mentor["mentor_id"] == values["tajrobe_mentor"]
        assert mentor["name"] == "Example Mentor"
        assert mentor["headline"] == values["mentor_job"] == values["job"]
        assert marker not in str(result)
        assert not mentor["work_email_verified"]
        (offer,) = [r for r in mentor["offerings"] if r["type"] == "session_1on1"]
        assert offer["offering_id"] == values["tajrobe_offering"]
        assert offer["title"] == "Mock interview"
        assert offer["minutes"] == 45
        assert offer["price_toman"] == 0
    elif tool == "tajrobe.list_my_sessions":
        (session,) = result["sessions"]
        assert session["session_id"] == values["tajrobe_session"]
        assert session["status"] == "confirmed"
        assert session["mentor"] == "Example Mentor"
        assert session["title"] == "Mock interview"
        start = datetime.fromisoformat(values["tajrobe_start"])
        assert datetime.fromisoformat(session["start"]) == start
        assert datetime.fromisoformat(session["end"]) == start + timedelta(minutes=45)
        assert session["link"].endswith("/sessions/" + values["tajrobe_session"])
        private = {"meeting_url", "pre_session_goal", "intake_answers", "pre_session_files"}
        assert private.isdisjoint(session)
    else:
        raise AssertionError(f"Unexpected Talent workflow tool {tool}")
