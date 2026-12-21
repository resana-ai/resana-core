"""Notification targets are provisioned on the server. Managers choose events, never URLs."""

import asyncio
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form
from fastapi.responses import Response
from sqlalchemy import select

from resana_core import audit
from resana_core.errors import ProblemError, invalid, not_found
from resana_core.models import Org
from resana_core.models.integrations import AlertDelivery, AlertRoute
from resana_core.services import alerts, orgs
from resana_core.web.core import Visit, check_csrf, redirect, render
from resana_core.web.routes_org import _context, _load

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]


@router.get("/orgs/{org_id}/destinations", response_model=None)
async def destinations(org_id: str, v: Visit) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    catalog = await asyncio.to_thread(alerts.directory)
    targets = []
    deliveries = []
    if role in orgs.MANAGERS:
        for name, target in alerts.configured(v.rt, org_id).items():
            rule = await v.session.get(AlertRoute, (org_id, name))
            active = bool(rule and rule.enabled and rule.binding == target["binding"])
            targets.append(
                {
                    "id": name,
                    "provider": target["provider"],
                    "title": target["title"],
                    "enabled": active,
                    "events": list(rule.events) if rule else [],
                    "revision": rule.revision if rule else 0,
                }
            )
        history = await v.session.scalars(
            select(AlertDelivery)
            .where(AlertDelivery.org_id == org_id)
            .order_by(AlertDelivery.created_at.desc())
            .limit(30)
        )
        deliveries = [
            {
                "target": d.target,
                "event": d.event,
                "status": d.status,
                "at": d.created_at,
                "attempts": d.attempts,
            }
            for d in history
        ]
    return render(
        v,
        "orgs/destinations.html",
        section="integrations",
        providers=catalog,
        destinations=targets,
        groups=await alerts.groups(v.session, org_id),
        deliveries=deliveries,
        **ctx,
    )


@router.post("/orgs/{org_id}/destinations/{key}", response_model=None)
async def configure(
    org_id: str, key: str, v: Visit, csrf: Text, revision: Annotated[int, Form()], action: Text
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, orgs.MANAGERS)
    org = await v.session.get(Org, org_id, with_for_update=True)
    target = alerts.configured(v.rt, org_id).get(key)
    if not org or org.deleted_at or not target:
        raise not_found("destination")
    rule = await v.session.get(AlertRoute, (org_id, key), with_for_update=True)
    if (rule.revision if rule else 0) != revision:
        raise ProblemError(409, "stale", "Reload the current event selection first")
    if action == "test":
        allowed, _ = await v.rt.limiter.hit(f"alerts-test:{org_id}", limit=5, window_seconds=60)
        if not allowed:
            raise ProblemError(429, "rate_limited", "Too many test notices")
        alerts.test_delivery(v.session, org_id, key, target["binding"], revision)
    elif action in ("save", "pause"):
        if action == "save":
            requested = sorted({str(e) for e in (await v.request.form()).getlist("event")})
            allowed_events = {
                e for events in (await alerts.groups(v.session, org_id)).values() for e in events
            }
            if not requested or set(requested) - allowed_events:
                raise invalid("Choose events from the installed products")
            if not rule:
                rule = AlertRoute(org_id=org_id, target=key)
                v.session.add(rule)
            rule.events = requested
            rule.binding = target["binding"]
        if not rule:
            raise not_found("route")
        rule.revision = revision + 1
        rule.enabled = action == "save"
        rule.configured_at = datetime.now(UTC)
    else:
        raise invalid("Unknown action")
    await audit.record(
        v.session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": v.me.id},
        action="notifications.route." + action,
        subject=key,
        meta={"provider": target["provider"]},
    )
    return redirect(
        v, f"/orgs/{org_id}/destinations#" + ("delivery-log" if action == "test" else "configured")
    )
