"""The person's own page in the talent network: what companies see, who asked, who is kept out."""

import re
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form
from fastapi.responses import Response

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.models.network import VISIBLE_FIELDS
from resana_core.services import network
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.problems import explain

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
PAGE = "/account/network"
WORDS = {"headline": 200, "city": 120, "summary": 1200}
LISTS = {"skills": 60, "industries": 20}
MAX_YEARS = 60
DONE = {
    "saved": ("Your profile is saved.", "پروفایل ذخیره شد."),
    "deleted": ("Your profile is deleted.", "پروفایل حذف شد."),
    "accept": (
        "Accepted. The company sees your name and e-mail now.",
        "پذیرفته شد. شرکت حالا نام و ایمیل شما را می‌بیند.",
    ),
    "decline": ("Declined. Nothing was shown.", "رد شد. چیزی نشان داده نشد."),
    "revoke": ("The access has ended.", "دسترسی قطع شد."),
    "block": (
        "This company no longer finds you and cannot ask you.",
        "این شرکت دیگر شما را پیدا نمی‌کند و نمی‌تواند درخواست بفرستد.",
    ),
    "unblock": (
        "This company may find you again while your profile is open.",
        "تا وقتی پروفایل باز است، این شرکت دوباره می‌تواند شما را پیدا کند.",
    ),
}
PROBLEMS = {
    "headline": (
        "Write a headline first, so that companies know what you do.",
        "اول یک عنوان بنویسید تا شرکت‌ها بدانند کار شما چیست.",
    ),
    "visible": (
        "Choose at least one part that companies may see, or close the profile.",
        "دست‌کم یک بخش را برای دیدن شرکت‌ها انتخاب کنید یا پروفایل را ببندید.",
    ),
    "experience_years": (
        "Years of experience is a whole number from 0 to 60.",
        "سال‌های تجربه عددی کامل از ۰ تا ۶۰ است.",
    ),
    "company": (
        "No confirmed company on Resana has exactly this name. Take the name from its page.",
        "هیچ شرکت تأییدشده‌ای در رسانا دقیقاً این نام را ندارد. نام را از صفحهٔ شرکت بردارید.",
    ),
}


def _signed_out(v: Visitor) -> Response | None:
    return redirect(v, f"/signin?{urlencode({'next': PAGE})}") if v.user is None else None


def _say(v: Visitor, pair: tuple[str, str]) -> str:
    return pair[1] if v.t.locale == "fa" else pair[0]


def _list(text: str) -> list[str]:
    return list(dict.fromkeys(p.strip() for p in re.split(r"[,،؛;\n]", text) if p.strip()))


async def _page(v: Visitor, *, status: int = 200, **more: Any) -> Response:
    profile = await network.profile_of(v.session, v.me.id)
    typed = {name: getattr(profile, name, None) or "" for name in WORDS} | {
        name: "، ".join(getattr(profile, name, None) or [])
        if v.t.locale == "fa"
        else ", ".join(getattr(profile, name, None) or [])
        for name in LISTS
    }
    years = getattr(profile, "experience_years", None)
    typed |= {
        "experience_years": "" if years is None else str(years),
        "remote_ok": bool(getattr(profile, "remote_ok", False)),
        "visible": list(getattr(profile, "visible_fields", None) or []),
        "discoverable": bool(getattr(profile, "discoverable", False)),
    }
    requests = await network.my_requests(v.session, v.me)
    for item in requests:
        item["expires"] = datetime.fromisoformat(item["expires_at"])
        item["created"] = datetime.fromisoformat(item["created_at"])
        item["decided"] = datetime.fromisoformat(item["decided_at"]) if item["decided_at"] else None
    blocked = await network.blocked_orgs(v.session, v.me)
    context = {"typed": typed, "error": None, "notice": None, "company": ""} | more
    return render(
        v,
        "account/network.html",
        status=status,
        section="network",
        profile=profile,
        seen=network.visible(profile, v.me) if profile else None,
        fields=VISIBLE_FIELDS,
        waiting=[r for r in requests if r["status"] == "pending"],
        access=[r for r in requests if r["has_access"]],
        history=[r for r in requests if r["status"] != "pending" and not r["has_access"]],
        blocked=blocked,
        blocked_ids={b["org_id"] for b in blocked},
        **context,
    )


@router.get(PAGE, response_model=None)
async def network_page(v: Visit, done: str = "") -> Response:
    if gate := _signed_out(v):
        return gate
    return await _page(v, notice=_say(v, DONE[done]) if done in DONE else None)


@router.post(PAGE, response_model=None)
async def save_network(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    if gate := _signed_out(v):
        return gate
    typed: dict[str, Any] = {
        name: str(form.get(name) or "").strip()[:limit] for name, limit in WORDS.items()
    } | {name: str(form.get(name) or "").strip()[:4000] for name in LISTS}
    typed |= {
        "experience_years": str(form.get("experience_years") or "").strip(),
        "remote_ok": bool(form.get("remote_ok")),
        "visible": [f for f in VISIBLE_FIELDS if f in form.getlist("visible")],
        "discoverable": bool(form.get("discoverable")),
    }
    wrong = None
    years = typed["experience_years"]
    if years and not (years.isdecimal() and int(years) <= MAX_YEARS):
        wrong = "experience_years"
    elif typed["discoverable"] and not typed["headline"]:
        wrong = "headline"
    elif typed["discoverable"] and not typed["visible"]:
        wrong = "visible"
    if wrong:
        return await _page(v, status=422, typed=typed, error=_say(v, PROBLEMS[wrong]), wrong=wrong)
    await network.upsert_profile(
        v.session,
        v.rt,
        v.me,
        network.ProfileInput(
            headline=typed["headline"] or None,
            city=typed["city"] or None,
            summary=typed["summary"] or None,
            skills=_list(typed["skills"]),
            industries=_list(typed["industries"]),
            remote_ok=typed["remote_ok"],
            experience_years=int(years) if years else None,
            visible_fields=typed["visible"],
            discoverable=typed["discoverable"],
        ),
    )
    return redirect(v, f"{PAGE}?done=saved")


@router.post(f"{PAGE}/delete", response_model=None)
async def delete_network(v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _signed_out(v):
        return gate
    if profile := await network.profile_of(v.session, v.me.id):
        await network.delete_profile(v.session, profile)
    return redirect(v, f"{PAGE}?done=deleted")


@router.post(f"{PAGE}/requests/{{request_id}}", response_model=None)
async def answer_request(request_id: str, v: Visit, csrf: Text, decision: Text) -> Response:
    """Accept, decline or end an access; ``block`` also keeps the company out from then on."""
    check_csrf(v, csrf)
    if gate := _signed_out(v):
        return gate
    try:
        if decision == "block":
            mine = {r["id"]: r["org_id"] for r in await network.my_requests(v.session, v.me)}
            if request_id not in mine:
                raise not_found("contact request")
            await network.block(v.session, v.me, mine[request_id])
        elif decision in ("accept", "decline", "revoke"):
            await network.decide(v.session, v.me, request_id, decision)
        else:
            raise invalid("choose accept, decline, revoke or block", field="decision")
    except ProblemError as exc:
        return await _page(v, status=exc.status, error=explain(v.t, exc))
    return redirect(v, f"{PAGE}?done={decision}")


@router.post(f"{PAGE}/blocks", response_model=None)
async def block_company(v: Visit, csrf: Text, company: Text = "") -> Response:
    """Keeps out a company that has not asked, for example the person's present employer."""
    check_csrf(v, csrf)
    if gate := _signed_out(v):
        return gate
    try:
        org = await network.org_named(v.session, v.me, company)
    except ProblemError as exc:
        return await _page(
            v,
            status=exc.status,
            company=company[:200],
            error=_say(v, PROBLEMS["company"]),
            wrong="company",
        )
    await network.block(v.session, v.me, org.id)
    return redirect(v, f"{PAGE}?done=block")


@router.post(f"{PAGE}/blocks/{{org_id}}/remove", response_model=None)
async def unblock_company(org_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _signed_out(v):
        return gate
    await network.unblock(v.session, v.me, org_id)
    return redirect(v, f"{PAGE}?done=unblock")
