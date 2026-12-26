"""Applicant-only step notifications, using the real outbox and the Mailpit test sink."""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, Person, _csrf, new_org, sign_up
from sqlalchemy import select

from resana_core.errors import ProblemError
from resana_core.kit.ids import new_id
from resana_core.models import (
    Grant,
    MarketApplication,
    MarketJob,
    Message,
    Notification,
    NotificationPreference,
    Org,
    User,
)
from resana_core.models.marketplace import CandidateStep
from resana_core.services import candidate_steps

PORTAL = "https://step.example.test"
LINK = PORTAL + "/c/" + "A" * 43


@dataclass
class Case:
    core: Core
    applicant: Person
    owner: Person
    org: str
    application: str

    async def share(self, *, link: str = LINK, remove: str = "") -> str:
        settings = self.core.rt.settings.model_copy(
            update={"tik_portal_url": PORTAL, "quiet_hours": None}
        )
        async with self.core.rt.sessionmaker() as session, session.begin():
            await candidate_steps.share(
                session,
                settings,
                org=self.org,
                application=self.application,
                actor=self.owner.user_id,
                product="tik",
                link=link,
                days=7,
                remove=remove,
            )
            await session.flush()
            step = await session.scalar(
                select(CandidateStep.id).where(CandidateStep.application_id == self.application)
            )
            return step or ""

    async def notice(self) -> Notification | None:
        async with self.core.rt.sessionmaker() as session:
            rows = await session.scalars(
                select(Notification).where(
                    Notification.kind == "candidate_step",
                    Notification.user_id == self.applicant.user_id,
                )
            )
            return rows.one_or_none()

    async def mail(self) -> Message | None:
        async with self.core.rt.sessionmaker() as session:
            rows = await session.scalars(
                select(Message).where(
                    Message.kind == "candidate_step",
                    Message.recipient_ref == f"user:{self.applicant.user_id}",
                )
            )
            return rows.one_or_none()


async def _case(core: Core) -> Case:
    owner = await sign_up(core, "Step Owner")
    applicant = await sign_up(core, "Step Applicant")
    org = await new_org(core, owner, f"Private Employer {secrets.token_hex(3)}")
    job, application, grant = new_id("mjob"), new_id("mapp"), new_id("grt")
    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        employer = await session.get(Org, org)
        assert employer
        employer.verified_at = now
        user = await session.get(User, applicant.user_id)
        assert user
        user.locale = "en"
        session.add(
            MarketJob(
                id=job,
                org_id=org,
                product="core",
                external_id=job,
                title="Confidential vacancy",
                description_fa="Private role",
            )
        )
        await session.flush()
        session.add(
            Grant(
                id=grant,
                subject_type="user",
                user_id=applicant.user_id,
                org_id=org,
                product="core",
                purpose="application",
                resource=job,
                scope=["name"],
                created_at=now,
            )
        )
        session.add(
            MarketApplication(
                id=application,
                job_id=job,
                org_id=org,
                user_id=applicant.user_id,
                grant_id=grant,
                applicant={"name": "Private applicant", "email": "other@resana.test"},
                status="interview",
            )
        )
    return Case(core, applicant, owner, org, application)


async def test_step_notice_is_private_and_once_per_share(core: Core) -> None:
    case = await _case(core)
    with pytest.raises(ProblemError) as invalid:
        await case.share(link=LINK + "?invalid=true")
    assert invalid.value.status == 422
    assert await case.notice() is None
    assert await case.mail() is None

    step = await case.share()
    assert step
    with pytest.raises(ProblemError) as duplicate:
        await case.share()
    assert duplicate.value.status == 409
    note = await case.notice()
    assert note
    assert note.org_id is None
    assert note.link == "/account/applications"
    assert note.emailed_at is not None
    inbox = "/platform/v1/notifications"
    auth = case.applicant.auth()
    result = await core.http.get(inbox, headers=auth)
    assert result.status_code == 200
    assert result.json()["unread"] >= 1
    (item,) = [row for row in result.json()["items"] if row["id"] == note.id]
    assert item["read"] is False
    assert item["link"] == "/account/applications"
    owner = await core.http.get(inbox, headers={"Authorization": f"Bearer {case.owner.token}"})
    assert owner.status_code == 200
    assert note.id not in owner.text
    path = "/account/notifications"
    applicant_view = await case.applicant.browser.get(path + "?unread=1")
    assert applicant_view.status_code == 200
    assert note.title in applicant_view.text
    assert f'value="{note.id}"' in applicant_view.text
    assert 'href="/account/applications"' in applicant_view.text
    assert PORTAL not in applicant_view.text
    subset = path + "?kind=candidate_step&period=1&copy=queued&unread=1"
    assert note.id in (await case.applicant.browser.get(subset)).text
    assert note.id not in (await case.applicant.browser.get(subset.replace("queued", "inbox"))).text
    assert (
        note.id
        not in (await case.applicant.browser.get(subset.replace("candidate_step", "mention"))).text
    )
    assert (await case.applicant.browser.get(path + "?copy=bogus")).status_code == 422
    empty = await case.applicant.browser.post(
        path + "/read", data={"target": "page", "csrf": _csrf(applicant_view.text)}
    )
    assert empty.status_code == 422
    owner_view = await case.owner.browser.get(path)
    assert note.id not in owner_view.text
    forged = await case.owner.browser.post(
        path + "/read", data={"csrf": _csrf(owner_view.text), "target": note.id}
    )
    assert forged.status_code == 303
    still_unread = await case.notice()
    assert still_unread
    assert still_unread.read_at is None
    seen = await case.applicant.browser.post(
        path + "/read?kind=candidate_step&period=1&copy=queued",
        data={
            "csrf": _csrf(applicant_view.text),
            "target": "page",
            "selected": note.id,
            "unread": "1",
        },
    )
    assert seen.status_code == 303
    assert "kind=candidate_step" in seen.headers["location"]
    assert note.id not in (await case.applicant.browser.get(path + "?unread=1")).text
    assert note.title in (await case.applicant.browser.get(path)).text
    retry = await core.http.post(inbox + "/read", headers=auth, json={"ids": [note.id]})
    assert retry.status_code == 204
    marked = await case.notice()
    assert marked
    assert marked.read_at is not None
    await core.deliver_mail()
    await core.deliver_mail()
    message = await case.mail()
    assert message
    assert message.notification_id == note.id
    assert message.status == "delivered"
    assert message.recipient is None
    mails = await core.mailpit.texts_to(case.applicant.email)
    received = [mail for mail in mails if mail["Subject"] == note.title]
    assert len(received) == 1
    body = received[0]["Text"] + received[0]["HTML"]
    assert core.base_url + "/account/applications" in body
    for sensitive in (
        PORTAL,
        "A" * 43,
        case.org,
        case.application,
        step,
        case.owner.email,
        "Private Employer",
        "Confidential vacancy",
        "Private applicant",
        "other@resana.test",
    ):
        assert sensitive not in f"{note.title} {note.body} {body}"
    assert await case.share(remove=step) == ""
    assert await case.notice() is None
    original = await case.mail()
    assert original
    assert original.status == "delivered"


async def test_step_email_preferences_verification_and_withdrawal(core: Core) -> None:
    case = await _case(core)
    user_id = case.applicant.user_id
    page = await case.applicant.browser.get("/account/notifications")
    assert 'name="mode_candidate_step"' in page.text
    saved = await case.applicant.browser.post(
        "/account/notifications", data={"csrf": _csrf(page.text)}
    )
    assert saved.status_code in (302, 303)
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get(User, user_id)
        assert user
        user.locale = "fa"
    step = await case.share()
    note = await case.notice()
    assert note
    assert note.title == "قدم بعدی درخواستتان آماده است"
    page = await case.applicant.browser.get("/account/notifications?lang=fa")
    assert "صندوق اعلان‌ها" in page.text
    assert note.title in page.text
    mark_all = await case.applicant.browser.post(
        "/account/notifications/read", data={"csrf": _csrf(page.text), "target": "all"}
    )
    assert mark_all.status_code == 303
    marked = await case.notice()
    assert marked
    assert marked.read_at is not None
    assert note.emailed_at is None
    assert await case.mail() is None
    await case.share(remove=step)

    async with core.rt.sessionmaker() as session, session.begin():
        pref = await session.get(NotificationPreference, user_id)
        assert pref
        pref.email_kinds = ["candidate_step"]
        user = await session.get(User, user_id)
        assert user
        user.email_verified_at = None
    step = await case.share()
    assert await case.notice() is not None
    assert await case.mail() is None
    await case.share(remove=step)

    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get(User, user_id)
        assert user
        user.email_verified_at = now
        user.timezone = "UTC"
        pref = await session.get(NotificationPreference, user_id)
        assert pref
        pref.quiet_hours = {
            "start": (now - timedelta(hours=1)).strftime("%H:%M"),
            "end": (now + timedelta(hours=1)).strftime("%H:%M"),
        }
    step = await case.share()
    queued = await case.mail()
    assert queued
    assert queued.status == "queued"
    assert queued.next_attempt_at
    assert queued.next_attempt_at > now
    await case.share(remove=step)
    assert await case.notice() is None
    cancelled = await case.mail()
    assert cancelled
    assert cancelled.status == "suppressed"
    assert cancelled.recipient is None
    assert cancelled.next_attempt_at is None
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get(User, user_id)
        assert user
        user.disabled_at = now
    await case.share()
    assert await case.notice() is None
    remaining = await case.mail()
    assert remaining
    assert remaining.id == cancelled.id
