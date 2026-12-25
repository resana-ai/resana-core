"""Search and guided read fixtures for the opt-in disposable product fleet.

Tavan and Vaght have private creation APIs. Tik always sends an invitation when
creating a request with an eligible contact. Shafaf exposes company suggestions
only to normal users, pending staff moderation. Seed those two read models on
the isolated fleet databases without contact information, consent or privileges.
Guided reads additionally exercise Sohbat without inviting or enrolling anyone.
Only product APIs, through the ordinary delegated identity, service the reads.
"""

import re
import secrets
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
from fleet_fixture import records
from harness import Core, Person, authorize

_PORT = {"vaght": 25207, "tik": 25208, "tavan": 25209, "shafaf": 25210}
_SCOPES = {
    "vaght": (
        "vaght.event_types:write vaght.event_types:read vaght.schedules:write vaght.schedules:read"
    ),
    "tik": "tik.requests:read",
    "tavan": "tavan.assessments:write tavan.assessments:read",
    "shafaf": "shafaf.companies:read",
}


async def _save(client: httpx.AsyncClient, path: str, **values: Any) -> str:
    response = await client.post(path, json=values, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 201, (path, response.status_code)
    value = response.json()["id"]
    assert isinstance(value, str)
    assert value
    return value


async def _tik(core: Core, owner: Person, org: str, title: str) -> str:
    # A verification can be found before consent. No invitation or report exists.
    key = "vrq_" + secrets.token_hex(12)
    async with records(core, "tik") as db:
        await db.execute(
            """
            INSERT INTO public.verification_requests
                (id, tenant_id, requested_by, purpose, role_title, status, source, locale,
                 price_estimate, test_mode, fit_warnings, version, created_at, updated_at)
            VALUES ($1, $2, $3, 'pre_employment', $4, 'awaiting_consent', 'employer', 'fa',
                    0, true, '[]'::jsonb, 1, now(), now())
            """,
            key,
            org,
            owner.user_id,
            title,
        )
        await db.execute(
            """
            INSERT INTO public.checks
                (id, tenant_id, request_id, type, status, environment, evidence_refs, params,
                 price, self_initiated, inputs_complete, version, created_at, updated_at)
            VALUES ($1, $2, $3, 'reference', 'pending_consent', 'sandbox', '[]'::jsonb,
                    '{"min_referees":2,"slot":1}'::jsonb, 0, false, false, 1, now(), now())
            """,
            "chk_" + secrets.token_hex(12),
            org,
            key,
        )
    return key


async def _shafaf(core: Core, title: str) -> str:
    # Public directory only. No reviews, salary data, claims or staff accounts.
    key = "cmp_" + secrets.token_hex(12)
    async with records(core, "shafaf") as db:
        await db.execute(
            """
            INSERT INTO shafaf_api.companies
                (id, tenant_id, slug, name_fa, name_en, aliases, extra_domains, cities,
                 claim_status, status, rating_cache, search_text, version, created_at, updated_at)
            VALUES ($1, 'public', $1, $2, $2, '{}', '{}', '{}', 'unclaimed', 'active',
                    '{}'::jsonb, $3, 1, now(), now())
            """,
            key,
            title,
            title.lower(),
        )
    return key


async def seed(core: Core, owner: Person, org: str, marker: str) -> dict[str, str]:
    """Return expected record IDs in the same product order as test_product_fleet."""
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert org
    assert owner.org_id == org
    assert marker.strip()
    assert len(marker) <= 72
    found: dict[str, str] = {}
    for product, port in _PORT.items():
        token = await authorize(
            core, owner.browser, product + "-web", "openid profile email " + _SCOPES[product]
        )
        headers = {"Authorization": f"Bearer {token}", "X-Resana-Org": org}
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers=headers, timeout=20, trust_env=False
        ) as client:
            if product == "vaght":
                suffix = secrets.token_hex(6)
                host = await client.post(
                    "/v1/host",
                    headers={"Idempotency-Key": str(uuid4())},
                    json={
                        "username": "host" + suffix,
                        "display_name": "Fleet host",
                        "time_zone": "Asia/Tehran",
                    },
                )
                assert host.status_code == 201, (product, host.status_code)
                path = "/v1/event-types"
                key = await _save(
                    client,
                    path,
                    title=marker,
                    slug="interview-" + suffix,
                    durations=[60],
                    locations=[
                        {"kind": "custom", "label": "QA", "url": "https://meet.example.test/qa"}
                    ],
                )
            elif product == "tik":
                path = "/v1/verification-requests"
                key = await _tik(core, owner, org, marker)
            elif product == "tavan":
                path = "/v1/assessments"
                key = await _save(client, path, title=marker)
            else:
                path = "/v1/companies"
                key = await _shafaf(core, marker)
            result = await client.get(path + "/" + key)
            assert result.status_code == 200, (product, result.status_code)
            assert result.json()["id"] == key
            if product == "tik":
                assert result.json()["consented_checks"] == 0
            if product == "tavan":
                assert result.json()["status"] == "draft"
            found[product] = key
    found["sohbat"] = await _interview(core, owner, org, marker, kit_title="Private support kit")
    return found


async def _appointment(core: Core, owner: Person, org: str, marker: str, event: str) -> None:
    # Use the OAuth owner's actual event and occupy its slot. There is no guest
    # contact, calendar synchronization, reminder, management link or outbox row.
    async with records(core, "vaght") as db:
        saved = await db.execute(
            """
            WITH reserved AS (
                INSERT INTO public.bookings
                    (id, tenant_id, event_type_id, host_ids, start_at, end_at, duration_min,
                     status, guest_time_zone, guest_calendar, location_kind, location_detail,
                     external_event_ids, calendar_write, source, reschedule_count, late_cancel,
                     utm, conflict_noticed, version, created_at, updated_at)
                SELECT $1, h.tenant_id, e.id, ARRAY[h.id],
                       date_trunc('hour', now()) + interval '48 hours',
                       date_trunc('hour', now()) + interval '49 hours',
                       60, 'confirmed', 'Asia/Tehran', 'jalali', 'custom', e.locations -> 0,
                       '{}', 'none', 'page', 0, false, '{}', false, 1, now(), now()
                FROM public.event_types e JOIN public.hosts h ON h.id = e.host_id
                WHERE h.tenant_id = $2 AND h.user_id = $3 AND e.tenant_id = $2
                    AND e.id = $4 AND e.title = $5 AND 60 = ANY(e.durations)
                RETURNING id, tenant_id, host_ids[1] AS host_id, start_at, end_at
            )
            INSERT INTO public.host_blocks
                (tenant_id, host_id, blocked, source, source_id, active)
            SELECT tenant_id, host_id, tstzrange(start_at, end_at, '[)'), 'booking', id, true
            FROM reserved
            """,
            "bkg_" + secrets.token_hex(12),
            org,
            owner.user_id,
            event,
            marker,
        )
        assert saved == "INSERT 0 1", "Missing fleet host or event type"


async def _interview(
    core: Core, owner: Person, org: str, marker: str, *, kit_title: str | None = None
) -> str:
    # Copy the platform's published, unchanged question/rubric snapshot into
    # this tenant. Limit the round to text. No invitations or public links.
    interview = "int_" + secrets.token_hex(12)
    kit = "kit_" + secrets.token_hex(12)
    version = "kv_" + secrets.token_hex(12)
    async with records(core, "sohbat") as db:
        await db.execute(
            """
            INSERT INTO public.kits
                (id, tenant_id, title, language, modes, status, current_version_id, duration_min,
                 source, role, created_by, version, created_at, updated_at)
            VALUES ($1, $2, $3, 'fa', '["text"]', 'published', $4, 15,
                    'template', 'customer_support', $5, 1, now(), now())
            """,
            kit,
            org,
            kit_title or marker,
            version,
            owner.user_id,
        )
        saved = await db.execute(
            """
            INSERT INTO public.kit_versions
                (id, tenant_id, kit_id, version, content_hash, title, language, duration_min,
                 modes, questions_json, rubric_json, probe_audio_keys, audio_status,
                 published_at, published_by)
            SELECT $1, $2, $3, 1, v.content_hash, $4, v.language, v.duration_min,
                   '["text"]', v.questions_json, v.rubric_json, '{}', 'not_required', now(), $5
            FROM public.kit_versions v JOIN public.kits k ON k.current_version_id = v.id
            WHERE k.id = 'kit_tpl_customer_support' AND k.tenant_id = 'sohbat'
                AND v.tenant_id = k.tenant_id AND v.language = 'fa' AND v.duration_min = 15
                AND jsonb_array_length(v.questions_json) > 0
                AND jsonb_array_length(v.rubric_json) > 0
            """,
            version,
            org,
            kit,
            kit_title or marker,
            owner.user_id,
        )
        assert saved == "INSERT 0 1", "Missing Sohbat practice template at API startup"
        await db.execute(
            """
            INSERT INTO public.interviews
                (id, tenant_id, kit_version_id, title, language, duration_min, status,
                 deadline_days, allowed_modes, public_link_enabled, retention_days,
                 alt_path_contact, about_text, notice_text, company_name, created_by,
                 version, created_at, updated_at)
            VALUES ($1, $2, $3, $4, 'fa', 15, 'open', 5, '["text"]', false, 90,
                    'access@example.test', '', '', 'Private fleet', $5, 1, now(), now())
            """,
            interview,
            org,
            version,
            marker,
            owner.user_id,
        )
    return interview


async def _assessment(core: Core, owner: Person, org: str, marker: str, assessment: str) -> None:
    # This deployment has no optional library seed. Supply one synthetic,
    # human-graded org question and use the normal versioned publication path.
    assert re.fullmatch(r"asm_[0-9A-HJKMNP-TV-Z]{26}", assessment)
    item = "itm_" + secrets.token_hex(13).upper()
    async with records(core, "tavan") as db:
        await db.execute(
            """
            INSERT INTO tavan_api.items
                (id, tenant_id, version, type, pool, skill_ids, lang, title, body_md, options,
                 rubric, attachments, difficulty, points, exposure_count, exposure_cap, status,
                 origin, author_id, bias_flags, created_at, updated_at)
            VALUES ($1, $2, 1, 'essay', 'org', '{communication}', 'en', 'Support handover',
                    'What would you include in a support handover?', '[]',
                    '{"criteria":[{"id":"context","title":"Relevant context","max":5}]}',
                    '[]', 'medium', 5, 0, 5000, 'active', 'seed', $3, '[]', now(), now())
            """,
            item,
            org,
            owner.user_id,
        )
    token = await authorize(
        core, owner.browser, "tavan-web", "openid profile email " + _SCOPES["tavan"]
    )
    path = "/v1/assessments/" + assessment
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{_PORT['tavan']}",
        headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org},
        timeout=20,
        trust_env=False,
    ) as client:
        draft = await client.get(path)
        assert draft.status_code == 200
        assert draft.json()["title"] == marker
        assert draft.json()["status"] == "draft"
        component = {
            "id": "c1",
            "kind": "items",
            "title": "Support handover",
            "item_ids": [item],
            "minutes": 10,
            "skill_id": "communication",
        }
        changed = await client.patch(
            path,
            headers={"If-Match": draft.headers["etag"], "Idempotency-Key": str(uuid4())},
            json={"components": [component]},
        )
        assert changed.status_code == 200, changed.status_code
        current = await client.get(path)
        assert current.status_code == 200
        review = current.json()["publication_review"]
        assert review["ready"] is True
        assert [r["id"] for r in review["rows"]] == [item]
        published = await client.post(
            path + "/publish",
            headers={"X-Tavan-Review": review["key"], "Idempotency-Key": str(uuid4())},
        )
        assert published.status_code == 200, published.status_code
        assert published.json()["status"] == "active"
        assert published.json()["components"][0]["pins"] == {item: 1}


async def _package(core: Core, org: str, marker: str) -> None:
    # The test-only provider registry must still consider the check available.
    # Neither a check request nor a referee is created by listing this package.
    async with records(core, "tik") as db:
        await db.execute(
            """
            INSERT INTO public.packages
                (id, tenant_id, name_fa, name_en, checks, price, sla_days, lang, status,
                 version, created_at, updated_at)
            VALUES ($1, $2, $3, $3,
                    '[{"type":"reference","count":1,"min_referees":2,"require_manager":false}]',
                    1200000, 3, 'fa', 'active', 1, now(), now())
            """,
            "pkg_" + secrets.token_hex(12),
            org,
            marker,
        )


async def _benchmark(core: Core, marker: str) -> str:
    # Only the synthetic public read model is populated. Use a shipped role.
    # The delegated owner has no salary contribution or entitlement to raw figures.
    slug = "software-engineer"
    version = "dv_" + marker[:36]
    async with records(core, "shafaf") as db:
        role = await db.fetchval("SELECT id FROM shafaf_api.role_refs WHERE slug = $1", slug)
        assert role, "Missing shipped Shafaf role directory"
        await db.execute(
            """
            INSERT INTO shafaf_api.aggregate_versions
                (version, status, cell_count, cpi_base_month, published_at, reason, note,
                 created_at, updated_at)
            VALUES ($1, 'active', 1, '1405-06', now(), 'nightly',
                    'Disposable fleet example', now(), now())
            """,
            version,
        )
        await db.execute(
            """
            INSERT INTO shafaf_api.aggregate_cells
                (tenant_id, cell_key, data_version, series, basis, pay, currency, level,
                 role_id, location, experience_band, dimensions, p25, p50, p75, n_bucket,
                 companies_bucket, confidence, cpi_base_month, trend, histogram, published_at)
            VALUES ('public', $1, $2, 'reported', 'real', 'net', 'IRR', 'country',
                    $3, 'country:ir', 'all', '{}', 380000000, 450000000, 540000000, '25-49',
                    '10-24', 'medium', '1405-06', '[]', '[]', now())
            """,
            role + "|country:ir|all|all",
            version,
            role,
        )
    return slug


async def prepare_workflows(
    core: Core, owner: Person, org: str, marker: str, seeds: dict[str, str]
) -> dict[str, str]:
    """Extend this fleet owner's search fixtures for interview and offer checks."""
    assert org
    assert owner.org_id == org
    assert marker.strip()
    assert len(marker) <= 72
    await _appointment(core, owner, org, marker, seeds["vaght"])
    assert seeds["sohbat"].startswith("int_")
    await _assessment(core, owner, org, marker, seeds["tavan"])
    await _package(core, org, marker)
    return {"salary_job": await _benchmark(core, marker)}


def validate_workflow(
    tool: str, result: dict[str, Any], values: dict[str, Any], marker: str
) -> None:
    """Validate the delegated product result, including the same reads in combined guides."""
    assert not result.get("error")
    assert "cut" not in result
    assert "truncated" not in result
    if tool == "vaght.list_bookings":
        assert result["shown"] == "1-1 of 1"
        assert result["next_page"] is None
        (booking,) = result["items"]
        assert booking["booking_id"].startswith("bkg_")
        assert booking["event_type_title"] == marker
        assert booking["role"] == "host"
        assert booking["status"] == "confirmed"
        assert booking["location_kind"] == "custom"
        assert booking["external_ref"] is None
        assert booking["start"].endswith("Z")
        assert booking["end"].endswith("Z")
        start = datetime.fromisoformat(booking["start"])
        assert datetime.fromisoformat(booking["end"]) - start == timedelta(hours=1)
    elif tool == "sohbat.list_interviews":
        assert result["total"] == 1
        assert result["next_cursor"] is None
        (interview,) = result["items"]
        assert interview["interview_id"].startswith("int_")
        assert interview["title"] == marker
        assert interview["status"] == "open"
        assert interview["duration_min"] == 15
        assert interview["language"] == "fa"
        assert not {"invitations", "recordings", "transcript", "sessions"} & interview.keys()
    elif tool == "tavan.list_assessments":
        assert result["total"] == 1
        assert result["next_cursor"] is None
        (assessment,) = result["items"]
        assert assessment["id"].startswith("asm_")
        assert assessment["title"] == marker
        assert assessment["status"] == "active"
        assert assessment["skills"] == ["communication"]
        assert assessment["max_minutes"] == 10
        assert not {"components", "snapshot", "items", "rubric"} & assessment.keys()
    elif tool == "tik.list_verification_packages":
        assert result["verification_available"] is True
        (package,) = [p for p in result["packages"] if p["name"] == marker]
        assert package["custom"] is True
        assert package["id"].startswith("pkg_")
        assert package["sla_days"] == 3
        assert package["checks"] == [
            {"type": "reference", "count": 1, "min_referees": 2, "require_manager": False}
        ]
        price = package["price"]
        assert price["amount"] == 1_200_000
        assert price["currency"] == "IRR"
        assert price["toman"] == 120_000
        assert price["words"]
    elif tool == "shafaf.get_salary_benchmark":
        assert result["role"]["slug"] == values["job"] == "software-engineer"
        assert result["data_version"] == "dv_" + marker[:36]
        assert result["level"] == "country"
        assert result["location"]["id"] == "country:ir"
        assert result["experience_band"] == "all"
        assert result["fallback_from"] is None
        assert result["series"] == "reported"
        assert result["n_bucket"] == "25-49"
        assert result["basis"] == "real"
        assert result["pay"] == "net"
        assert result["pay_period"] == "monthly"
        assert result["currency"] == "IRR"
        assert result["url"].endswith("/salaries/software-engineer")
        # An agent acting for this non-contributor must never receive the paid view.
        assert result["access"] == {"level": "public", "unlock_until": None}
        assert not {"percentiles", "companies_bucket", "p25", "p50", "p75"} & result.keys()
        band = result["p50_range"]
        assert band["currency"] == "IRR"
        assert (band["min"], band["max"]) == (400_000_000, 500_000_000)
        assert (band["min_toman"], band["max_toman"]) == (40_000_000, 50_000_000)
    else:
        raise AssertionError(f"Unexpected Shared workflow tool {tool}")
