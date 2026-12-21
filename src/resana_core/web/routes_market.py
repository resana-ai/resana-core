from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import select

from resana_core.errors import ProblemError, invalid
from resana_core.models import MarketApplication, MarketJob, Org, StoredFile
from resana_core.services import calendar, files, marketplace, narration
from resana_core.web.core import Visit, Visitor, check_csrf, client_ip, redirect, render
from resana_core.web.routes_account import save_upload

router = APIRouter(include_in_schema=False)
OptText = Annotated[str, Form()]


def _error_text(v: Visitor, exc: ProblemError) -> str:
    key = f"errors.{exc.code}"
    return v.t(key) if v.t.has(key) else exc.detail


@router.get("/jobs", response_model=None)
async def board(v: Visit, q: str = "", city: str = "", remote: str = "", page: int = 1) -> Response:
    page = max(1, min(page, 200))
    qp = v.request.query_params
    age = qp.get("posted_days", "") or "0"
    order = qp.get("order", "recent")
    minimum = qp.get("min_pay_toman", "").strip().replace(",", "").replace("٬", "") or "0"
    employment = qp.get("employment", "")
    employer = qp.get("employer", "").strip()[:120]
    if (
        not minimum.isdecimal()
        or len(minimum) > 16
        or int(minimum) > 10**15
        or order not in ("recent", "oldest", "pay")
        or age not in ("0", "1", "3", "7", "14", "30", "90")
        or employment not in ("", "full_time", "part_time", "internship", "contract", "project")
    ):
        raise invalid("Check the pay, employment and date filters")
    filters = {
        k: v
        for k, v in dict(
            q=q,
            city=city,
            remote=remote,
            employer=employer,
            employment=employment,
            posted_days=age if int(age) else "",
            min_pay_toman=str(int(minimum)) if int(minimum) else "",
            order=order if order != "recent" else "",
            verified="1" if qp.get("verified") == "1" else "",
            disclosed="1" if qp.get("disclosed") == "1" else "",
        ).items()
        if v
    }
    rows, total = await marketplace.search(
        v.session,
        q=q or None,
        city=city or None,
        remote=remote or None,
        page=page,
        employer=employer,
        employment=employment,
        min_pay_toman=int(minimum),
        order=order,
        posted_days=int(age),
        verified="verified" in filters,
        disclosed="disclosed" in filters,
    )
    return render(
        v,
        "market/board.html",
        rows=rows,
        total=total,
        page=page,
        pages=max(1, (total + 19) // 20),
        q=q,
        city=city,
        remote=remote,
        cities=await marketplace.cities(v.session),
        filters=filters,
        board_query=urlencode(filters),
        without={
            name: urlencode({k: v for k, v in filters.items() if k != name}) for name in filters
        },
    )


async def _job(v: Visitor, job_id: str) -> tuple[MarketJob, Org] | None:
    job = await v.session.get(MarketJob, job_id)
    if job is None or job.status not in ("published", "closed"):
        return None
    if not await marketplace.listed(v.session, job):  # its product was uninstalled
        return None
    org = await v.session.get(Org, job.org_id)
    return (job, org) if org is not None and org.deleted_at is None else None


@router.get("/jobs/{job_id}", response_model=None)
async def job_page(job_id: str, v: Visit, applied: str = "") -> Response:
    found = await _job(v, job_id)
    if found is None:
        return render(
            v,
            "error.html",
            status=404,
            title=v.t("errors.not_found_title"),
            message=v.t("market.job_missing"),
        )
    job, org = found
    existing = None
    resume = None
    if v.user is not None:
        existing = await v.session.scalar(
            select(MarketApplication).where(
                MarketApplication.job_id == job.id, MarketApplication.user_id == v.me.id
            )
        )
        if v.me.default_resume_file_id:
            resume = await v.session.get(StoredFile, v.me.default_resume_file_id)
    return render(
        v,
        "market/job.html",
        job=job,
        org=org,
        can_listen=job.status == "published" and narration.available(),
        existing=existing,
        resume=resume,
        notice=v.t("market.applied") if applied else None,
    )


@router.get("/jobs/{job_id}/preview.wav", response_model=None)
async def job_preview(job_id: str, v: Visit) -> Response:
    found = await _job(v, job_id)
    if found is None or found[0].status != "published":
        return Response(status_code=404)
    allowed, _ = await v.rt.limiter.hit(
        f"job-spoken:{client_ip(v.request)}", limit=12, window_seconds=60
    )
    if not allowed:
        return Response(status_code=429, headers={"Retry-After": "60"})
    job, _ = found
    english = bool(job.description_en and (v.t.locale == "en" or not job.description_fa))
    title = job.title_en if english and job.title_en else job.title
    description = job.description_en if english else job.description_fa
    brief = f"{title}. {job.city or ''}. {description or ''}"
    await v.session.commit()
    data = await narration.preview(brief, "en" if english else "fa")
    if not data:
        return Response(status_code=503)
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "private, no-store"})


@router.post("/jobs/{job_id}/apply", response_model=None)
async def apply(
    job_id: str,
    v: Visit,
    csrf: Annotated[str, Form()],
    consent: OptText = "",
    cover_letter: OptText = "",
    phone: OptText = "",
    use_saved: OptText = "",
    resume: Annotated[UploadFile | None, File()] = None,
) -> Response:
    check_csrf(v, csrf)
    if v.user is None:
        return redirect(v, f"/signin?{urlencode({'next': f'/jobs/{job_id}'})}")
    found = await _job(v, job_id)
    if found is None:
        return redirect(v, "/jobs")
    job, org = found
    if consent != "yes":
        return render(
            v,
            "market/job.html",
            status=422,
            job=job,
            org=org,
            existing=None,
            resume=None,
            error=v.t("market.consent_required"),
        )
    form = await v.request.form()
    answers = [
        {
            "question": str(q.get("text") or q.get("question") or ""),
            "answer": str(form.get(f"q_{i}") or ""),
        }
        for i, q in enumerate(job.questions)
    ]
    if any(
        len(answer["answer"]) > 1500 or (q.get("required") and not answer["answer"].strip())
        for q, answer in zip(job.questions, answers, strict=True)
    ):
        return render(
            v,
            "market/job.html",
            status=422,
            job=job,
            org=org,
            existing=None,
            resume=None,
            saved_answers=answers,
            error=v.t("hire.bad_answers"),
        )
    try:
        stored: StoredFile | None = None
        if resume is not None and resume.filename:
            data = await resume.read(v.rt.settings.max_upload_bytes + 1)
            stored = await save_upload(
                v, data, resume.filename, resume.content_type or "application/pdf"
            )
            if v.me.default_resume_file_id is None:
                v.me.default_resume_file_id = stored.id
        elif use_saved == "yes" and v.me.default_resume_file_id:
            stored = await v.session.get(StoredFile, v.me.default_resume_file_id)
        await marketplace.apply(
            v.session,
            job=job,
            user=v.me,
            file=stored,
            cover_letter=cover_letter,
            answers=answers,
            phone=phone or None,
        )
    except ProblemError as exc:
        await v.rollback(job, org)
        return render(
            v,
            "market/job.html",
            status=exc.status,
            job=job,
            org=org,
            existing=None,
            resume=None,
            error=_error_text(v, exc),
        )
    return redirect(v, f"/jobs/{job_id}?applied=1")


@router.get("/companies/{slug}", response_model=None)
async def company(slug: str, v: Visit) -> Response:
    org = await v.session.scalar(select(Org).where(Org.slug == slug, Org.deleted_at.is_(None)))
    if org is None:
        return render(
            v,
            "error.html",
            status=404,
            title=v.t("errors.not_found_title"),
            message=v.t("market.company_missing"),
        )
    jobs = (
        await v.session.scalars(
            select(MarketJob)
            .where(MarketJob.org_id == org.id, MarketJob.status == "published")
            .order_by(MarketJob.published_at.desc())
        )
    ).all()
    return render(v, "market/company.html", org=org, jobs=jobs)


@router.get("/calendar/feeds/{token}.ics")
async def feed(token: str, v: Visit) -> Response:
    found = await calendar.feed_for_token(v.session, token)
    if found is None:
        return Response(status_code=404)
    user, events = found
    return Response(
        calendar.feed_document(events, name=f"{user.name} — {v.rt.settings.brand_name_en}"),
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/files/{file_id}/logo")
async def logo(file_id: str, v: Visit) -> Response:
    org = await v.session.scalar(select(Org).where(Org.logo_file_id == file_id))
    if org is None:
        return Response(status_code=404)
    stored = await files.load(v.session, file_id)
    data = await files.read(v.rt, stored)
    return Response(
        data,
        media_type=stored.content_type,
        headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )
