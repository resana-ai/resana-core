"""One message that cannot be written must not hold up the mail of everybody else."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, _csrf
from sqlalchemy import select, update

from resana_core.models import Message
from resana_core.providers.mail import SmtpMailer
from resana_core.services import comms

pytestmark = pytest.mark.integration


async def test_bad_messages_fail_alone(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    good = f"good.{secrets.token_hex(3)}@resana.test"
    async with core.rt.sessionmaker() as session, session.begin():
        ids = [
            (
                await comms.enqueue(
                    session, product="core", channel="email", to=f"{n}.{good}", body="b", subject=n
                )
            ).id
            for n in ("letters", "breaks", "fine")
        ]
        early = datetime.now(UTC) - timedelta(minutes=5)
        await session.execute(
            update(Message)
            .where(Message.id == ids[0])
            .values(recipient="سارا@resana.test", next_attempt_at=early)
        )
        await session.execute(
            update(Message).where(Message.id == ids[1]).values(next_attempt_at=early)
        )
    build = SmtpMailer.build

    def broken(self: SmtpMailer, mail: comms.OutgoingMail) -> object:
        if mail.subject == "breaks":
            raise RuntimeError("something nobody thought of")
        return build(self, mail)

    monkeypatch.setattr(SmtpMailer, "build", broken)
    await comms.dispatch_due(core.rt)
    async with core.rt.sessionmaker() as session:
        found = {
            m.id: m.status
            for m in await session.scalars(select(Message).where(Message.id.in_(ids)))
        }
    assert [found[i] for i in ids] == ["failed", "retrying", "delivered"]
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(Message)
            .where(Message.id == ids[1])
            .values(status="failed", next_attempt_at=None)
        )


async def test_an_address_no_mail_can_reach_is_refused_at_sign_up(core: Core) -> None:
    page = await core.http.get("/signup")
    form = {
        "name": "سارا", "email": "سارا@resana.test", "password": secrets.token_urlsafe(18) + "Aa1!",
        "csrf": _csrf(page.text), "accept": "yes",
    }  # fmt: skip
    core.http.cookies.update(page.cookies)
    refused = await core.http.post("/signup", data=form)
    core.http.cookies.clear()
    assert refused.status_code == 422, refused.text[:300]
