"""Google Calendar authorisation stays on Core's browser session."""

from typing import Annotated

from fastapi import APIRouter, Form
from fastapi.responses import Response

from resana_core.models import Org
from resana_core.services import google_links
from resana_core.web.core import Visit, check_csrf, redirect, render

router = APIRouter(include_in_schema=False)


@router.get("/calendar/google/connect/{connection_id}", response_model=None)
async def confirm(v: Visit, connection_id: str) -> Response:
    link = await google_links.owned(v.session, user_id=v.me.id, connection_id=connection_id)
    await google_links.access(v.session, link)
    google_links.pending(link)
    google_links.require_config(v.rt)
    v.allow_form_target(google_links.AUTHORIZE)
    back = await google_links.destination(v.session, link.config["return_to"])
    return render(
        v,
        "google_calendar.html",
        back=back,
        org=await v.session.get(Org, link.org_id),
        writing=link.config["level"] == "events",
    )


@router.post("/calendar/google/connect/{connection_id}", response_model=None)
async def consent(v: Visit, connection_id: str, csrf: Annotated[str, Form()]) -> Response:
    check_csrf(v, csrf)
    link = await google_links.owned(
        v.session, user_id=v.me.id, connection_id=connection_id, lock=True
    )
    await google_links.access(v.session, link)
    google_links.pending(link)
    return redirect(v, google_links.begin(v.rt, link, v.current.id))


@router.get(google_links.CALLBACK, response_model=None)
async def callback(v: Visit, state: str, code: str = "", error: str = "") -> Response:
    target = await google_links.complete(
        v.session,
        v.rt,
        user_id=v.me.id,
        session_id=v.current.id,
        state=state,
        code="" if error else code,
    )
    response = redirect(v, target)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
