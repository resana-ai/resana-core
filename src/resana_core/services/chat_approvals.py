"""Approve or reject one job application from the person's own Telegram or Bale chat.

Jooya says that an application waits (``jooya.application.prepared``). Core reads its summary as
that person and puts a notice in their linked chat: the company, the job, the names of the
documents that would go and an address that asks for sign-in, never the text of any of them.

A press becomes a ``chat_decision`` token for Jooya only: this person, this application, the
version they were shown, one decision, once, for two minutes. It carries no scope and no actor, so
it opens nothing else in Jooya or in Core. Jooya refuses it when anything changed since. No
database connection is held while Jooya answers, and a press is never repeated by itself.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.kit.events import CloudEvent
from resana_core.kit.ids import new_id
from resana_core.mcp.tokens import delegated_token
from resana_core.models import ChatAction, Notification, User
from resana_core.services import chat_actions, comms, person_chats
from resana_core.services.chat_actions import Answer
from resana_core.services.oauth import CHAT_DECISION, OAuthError

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

PRODUCT: Final = "jooya"
WAITS: Final = "jooya.application.prepared"
SECONDS = 120  # a token's life
KEEP = timedelta(days=1)  # how long the buttons stay
WAIT = 20.0
_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

SENT = ("درخواست به کارفرما فرستاده شد.", "Your application was sent to the employer.")
QUEUED = ("تأیید شد و به‌زودی فرستاده می‌شود.", "Approved. It will be sent shortly.")
REJECTED = ("رد شد. چیزی فرستاده نمی‌شود.", "Rejected. Nothing will be sent.")
DECIDED = ("قبلاً دربارهٔ این درخواست تصمیم گرفته شده است.", "This application was already decided.")
CHANGED = (
    "این درخواست عوض شده است و چیزی فرستاده نشد. نسخهٔ جدید را در جویا ببینید.",
    "This application has changed. Read the new version in Jooya; nothing was sent.",
)
REFUSED = (
    "فرستاده نشد. دلیل را در جویا ببینید.",
    "It was not sent. See the reason in Jooya.",
)
UNSURE = (
    "جویا پاسخ نداد. پیش از تلاش دوباره، در جویا ببینید درخواست فرستاده شده یا نه.",
    "Jooya did not answer. Check the application there before you try again.",
)
PROBLEMS: Final = {
    "already-decided": DECIDED,
    "button-used": DECIDED,
    "text-changed": CHANGED,
}
DONE: Final = {"submitted": SENT, "queued": QUEUED, "cancelled": REJECTED}


@dataclass(slots=True)
class Waiting:
    """What Core may show of one waiting application."""

    user_id: str
    approval_id: str
    title: dict[str, str]
    link: str | None
    version: str = ""
    company: str = ""
    job: str = ""
    documents: list[dict[str, str]] = field(default_factory=list)
    choices: list[str] = field(default_factory=list)

    def lines(self, locale: str) -> str:
        """Company, job and the names of the documents, each without numbers or addresses."""
        names = [d.get(locale) or d.get("en") or "" for d in self.documents[:6]]
        sent = ("، " if locale == "fa" else ", ").join(person_chats.safe(n) for n in names if n)
        what = " · ".join(person_chats.safe(x) for x in (self.job, self.company) if x)
        if not sent:
            return what
        return f"{what}\n{'فرستاده می‌شود' if locale == 'fa' else 'Would be sent'}: {sent}"

    async def offer(self, session: AsyncSession, user_id: str, where: str) -> chat_actions.Buttons:
        if user_id != self.user_id or not self.version or not self.choices:
            return []
        return await chat_actions.offer(
            session,
            user_id,
            "application",
            self.approval_id,
            self.choices,
            where=where,
            data={"version": self.version, "company": self.company[:120], "link": self.link},
            keep=KEEP,
        )


async def _url(rt: Runtime, approval_id: str, end: str) -> str | None:
    entry = (await rt.registry()).products.get(PRODUCT)
    if entry is None or not entry.api_url:
        return None
    return f"{entry.api_url.rstrip('/')}/v1/approvals/{approval_id}/{end}"


async def read(rt: Runtime, event: CloudEvent) -> Waiting | None:
    """The application an event is about, as Jooya shows it to its own person. When Jooya does not
    answer, only that something waits, with no buttons."""
    user_id = str(event.data.get("user_id") or "")
    approval_id = str(event.data.get("approval_id") or "")
    if event.data.get("requires_approval") is not True or not _ID.fullmatch(approval_id):
        return None
    async with rt.sessionmaker() as session:
        user = await session.get(User, user_id)
        if user is None or user.disabled_at is not None:
            return None
        try:
            token = await delegated_token(
                session,
                rt,
                subject={"sub": user_id},
                product=PRODUCT,
                run_id=None,
                agent=None,
                scope="jooya.approvals:read",
            )
        except OAuthError as exc:
            log.warning("chat_approvals.no_token", error=exc.error)
            token = ""
    entry = (await rt.registry()).products.get(PRODUCT)
    page = (
        f"{entry.public_url.rstrip('/')}/approvals/{approval_id}"
        if entry and entry.public_url
        else None
    )
    plain = Waiting(
        user_id=user_id,
        approval_id=approval_id,
        title={
            "fa": "یک درخواست شغلی منتظر تأیید شماست",
            "en": "A job application waits for your approval",
        },
        link=page,
    )
    url = await _url(rt, approval_id, "summary")
    if not token or url is None:
        return plain
    try:
        res = await rt.http.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=WAIT)
        if res.status_code == 404:  # not this person's, or gone: nothing to tell anyone
            return None
        res.raise_for_status()
        body = res.json()
        return await _shown(rt, plain, body)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("chat_approvals.no_summary", error=type(exc).__name__)
        return plain


async def _shown(rt: Runtime, plain: Waiting, body: dict[str, Any]) -> Waiting | None:
    if body["status"] != "pending":
        return None
    documents = [
        {k: str(v) for k, v in d.items() if k in ("fa", "en")}
        for d in body.get("documents") or []
        if isinstance(d, dict)
    ]
    choices = [c for c in ("approve", "reject") if c in (body.get("chat_choices") or [])]
    if not documents:  # nobody approves what they were not told about
        choices = [c for c in choices if c != "approve"]
    return Waiting(
        user_id=plain.user_id,
        approval_id=plain.approval_id,
        title={k: str(v) for k, v in dict(body["line"]).items() if k in ("fa", "en")}
        or plain.title,
        link=await person_chats.onward(rt, str(body.get("review_url") or "")) or plain.link,
        version=str(body["confirm"])[:100],
        company=str(body["company_name"]),
        job=str(body["job_title"]),
        documents=documents,
        choices=choices,
    )


async def tell(session: AsyncSession, rt: Runtime, waiting: Waiting) -> None:
    await comms.notify_users(
        session,
        rt,
        org_id=None,
        product=PRODUCT,
        user_ids=[waiting.user_id],
        kind="approval_requested",
        title=waiting.title,
        body=None,
        link=waiting.link,
        chat=waiting,
    )


async def press(session: AsyncSession, rt: Runtime, row: ChatAction, user: User) -> Answer:
    """What a pressed button does; ``chat_actions.press`` has checked the person, the chat, the
    time and that it is the first press."""
    fa = user.locale == "fa"
    if row.choice == "leave":
        return Answer("تصمیمی ثبت نشد." if fa else "Nothing was decided.")
    company = person_chats.safe(str(row.data.get("company") or ""))
    if row.choice == "approve":
        sure = await chat_actions.offer(
            session,
            user.id,
            "application",
            row.target,
            ["approve_sure", "leave"],
            where=row.place,
            data=dict(row.data),
            keep=chat_actions.SURE,
        )
        if fa:
            return Answer(f"درخواست شما برای {company} فرستاده شود؟", sure)
        return Answer(f"Send your application to {company}?", sure)
    approve = row.choice == "approve_sure"
    via = row.place.partition(":")[0]
    return Answer("", later=_later(row.id, user.id, row.target, dict(row.data), approve, via))


def _later(
    press_id: str, user_id: str, approval_id: str, data: dict[str, Any], approve: bool, via: str
) -> Callable[[Runtime], Awaitable[Answer]]:
    async def run(rt: Runtime) -> Answer:
        outcome, words = await decide(
            rt,
            press_id=press_id,
            user_id=user_id,
            approval_id=approval_id,
            version=str(data.get("version") or ""),
            approve=approve,
            via=via,
        )
        link = data.get("link")
        async with rt.sessionmaker() as session, session.begin():
            user = await session.get(User, user_id)
            text = words[0 if user is not None and user.locale == "fa" else 1]
            await audit.record(
                session,
                org_id=None,
                product=PRODUCT,
                actor={"type": "user", "id": user_id},
                action="chat.application_approved" if approve else "chat.application_rejected",
                subject=f"{PRODUCT}:{approval_id}",
                meta={"via": via, "outcome": outcome, "version": str(data.get("version") or "")},
            )
            if user is not None:
                session.add(
                    Notification(
                        id=new_id("ntf"),
                        org_id=None,
                        user_id=user_id,
                        product=PRODUCT,
                        kind="approval_requested",
                        title=f"{data.get('company') or ''}: {text}".removeprefix(": "),
                        body=None,
                        link=link,
                        created_at=datetime.now(UTC),
                    )
                )
        return Answer(f"{text}\n{link}" if link else text)

    return run


async def decide(
    rt: Runtime,
    *,
    press_id: str,
    user_id: str,
    approval_id: str,
    version: str,
    approve: bool,
    via: str,
) -> tuple[str, tuple[str, str]]:
    """Sign the press, hand it to Jooya once, and say what Jooya did with it."""
    url = await _url(rt, approval_id, "chat-decision")
    if url is None:
        return "not_connected", REFUSED
    token = await rt.keys.sign(
        {
            "aud": [PRODUCT],
            "sub": user_id,
            "token_type": CHAT_DECISION,
            "jti": press_id,
            "approval_id": approval_id,
            "version": version,
            "decision": "approved" if approve else "rejected",
            "via": via,
        },
        SECONDS,
    )
    try:
        res = await rt.http.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=WAIT)
        body = res.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("chat_approvals.no_answer", error=type(exc).__name__)
        return "unknown", UNSURE
    if not isinstance(body, dict) or res.status_code >= 500:
        return "unknown", UNSURE
    if res.is_success:
        status = str(body.get("status") or "")
        return status or "unknown", DONE.get(status, UNSURE)
    problem = str(body.get("type") or "").rstrip("/").rpartition("/")[2]
    return f"refused:{problem or res.status_code}"[:80], PROBLEMS.get(problem, REFUSED)
