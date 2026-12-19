"""What a person can do from their linked chat: a few commands, the buttons under a notice, and a
question in their own words.

Answers follow the rules of any message in a chat: short lines without phone numbers, addresses or
amounts, and an address that asks for sign-in. A question starts the same run as the Copilot page,
for that person, in an organization they belong to, where everything but reading waits for
approval; its answer is read in Core, and the chat only says that it is ready.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.errors import ProblemError
from resana_core.i18n import Translator
from resana_core.models import AgentRun, ChatAction, Membership, Org, PersonChat, User
from resana_core.providers.messengers import MessengerError
from resana_core.services import chat_actions, job_alerts, person_chats, work
from resana_core.services.chat_actions import Answer

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

HELP: Final = (
    "/today کارهای امروز\n/interviews مصاحبه‌ها و جلسه‌ها\n/applications درخواست‌های شغلی من\n"
    "/jobs جست‌وجوهای ذخیره‌شده\n/link تنظیم این گفت‌وگو\n/stop قطع\nیا سؤال خود را بنویسید.",
    "/today what waits for you\n/interviews interviews and meetings\n/applications my applications\n"
    "/jobs saved searches\n/link settings of this chat\n/stop end\nOr write a question.",
)
ORGS = 5
LONGEST = 2000  # characters of a question
ASKS = 6  # questions in ten minutes


async def handle(
    session: AsyncSession, rt: Runtime, provider: str, update: dict[str, Any]
) -> tuple[str, Answer] | None:
    """The chat and Core's answer to one update of its bot, or None when there is none to give."""
    query = update.get("callback_query")
    if isinstance(query, dict):
        return await _pressed(session, rt, provider, query)
    message = update.get("message")
    chat = message.get("chat") if isinstance(message, dict) else None
    if not isinstance(chat, dict) or chat.get("type") != "private" or not chat.get("id"):
        return None  # a group would show one person's notices to others
    chat_id = str(chat["id"])
    said = str(message.get("text") or "").strip() if isinstance(message, dict) else ""
    command = said.split()[0].partition("@")[0].lower() if said.startswith("/") else ""
    people = await _people(session, provider, chat_id)
    if command in ("/start", "/stop") or not people:
        text = await person_chats.take(session, provider, update)
        return (chat_id, Answer(text)) if text else None
    user = people[0]
    if command in COMMANDS:
        return chat_id, await COMMANDS[command](
            session, rt, user, chat_actions.place(provider, chat_id)
        )
    if command or not said:
        return chat_id, Answer(HELP[0 if user.locale == "fa" else 1])
    try:
        async with session.begin_nested():
            place, key = (
                chat_actions.place(provider, chat_id),
                f"{chat_id}:{update.get('update_id')}",
            )
            return chat_id, await _question(session, rt, user, place, said[:LONGEST], key)
    except ProblemError as exc:
        return chat_id, Answer(_problem(user, exc))


async def _people(session: AsyncSession, provider: str, chat_id: str) -> list[User]:
    """Who linked this chat: usually one; the latest speaks for a chat two accounts share."""
    rows = await session.scalars(
        select(User)
        .join(PersonChat, PersonChat.user_id == User.id)
        .where(
            PersonChat.provider == provider,
            PersonChat.chat_id == chat_id,
            User.disabled_at.is_(None),
        )
        .order_by(PersonChat.linked_at.desc())
    )
    return list(rows)


def _problem(user: User, exc: ProblemError) -> str:
    from resana_core.web.problems import explain

    return explain(Translator(user.locale), exc)


async def _pressed(
    session: AsyncSession, rt: Runtime, provider: str, query: dict[str, Any]
) -> tuple[str, Answer] | None:
    message, sender = query.get("message"), query.get("from")
    chat = message.get("chat") if isinstance(message, dict) else None
    if (
        not isinstance(chat, dict)
        or not isinstance(sender, dict)
        or chat.get("type") != "private"
        or not chat.get("id")
        or chat["id"] != sender.get("id")
    ):
        return None
    chat_id, answer = str(chat["id"]), None
    data = str(query.get("data") or "")
    for user in await _people(session, provider, chat_id):
        try:
            async with session.begin_nested():
                answer = await chat_actions.press(
                    session,
                    rt,
                    data,
                    user.id,
                    chat_actions.place(provider, chat_id),
                )
            await _log(session, provider, user.id, data, "taken")
            break
        except ProblemError as exc:
            answer = Answer(_problem(user, exc))
            await _log(session, provider, user.id, data, exc.code)
            if exc.code != "button_gone":
                break
    api = person_chats.bot(rt, provider)
    if api is not None and query.get("id"):
        try:
            await api.answer_callback(str(query["id"]), text=None, show_alert=False, cache_time=0)
        except MessengerError as exc:  # only the button's spinner; the answer itself follows
            log.info("chat.spinner", provider=provider, code=exc.code)
    return (chat_id, answer) if answer else None


async def _log(session: AsyncSession, provider: str, user_id: str, data: str, outcome: str) -> None:
    """Every press by a known person, also a refused one. Never the chat's number."""
    row = await session.get(ChatAction, data.removeprefix(chat_actions.PREFIX)[:40])
    await audit.record(
        session,
        org_id=None,
        product="core",
        actor={"type": "user", "id": user_id},
        action="chat.button_pressed",
        subject=f"{row.kind}:{row.target}" if row is not None and row.user_id == user_id else None,
        meta={
            "via": provider,
            "outcome": outcome,
            "choice": row.choice if row is not None and row.user_id == user_id else None,
        },
    )


# ---- commands ---------------------------------------------------------------------------------------


def _open(rt: Runtime, path: str) -> str:
    return rt.settings.public_url.rstrip("/") + path


async def _orgs(session: AsyncSession, user: User) -> list[tuple[Org, str]]:
    rows = await session.execute(
        select(Org, Membership.role)
        .join(Membership, Membership.org_id == Org.id)
        .where(Membership.user_id == user.id, Org.deleted_at.is_(None))
        .order_by(Membership.created_at)
        .limit(20)
    )
    return [(org, role) for org, role in rows]


async def _today(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    t, now, out = Translator(user.locale), datetime.now(UTC), []
    for org, role in (await _orgs(session, user))[:ORGS]:
        card = await work.CARDS["approvals"](work.Desk(session, user, org, role, t.locale, now))
        if card.count:  # only a number: a title here could be a private one
            out.append(f"{person_chats.safe(org.name)} · {card.title}: {t.num(card.count)}")
    own = work.Desk(session, user, None, None, t.locale, now)
    for name in ("meetings", "applications", "notices"):
        card = await work.CARDS[name](own)
        if card.count:
            out.append(f"{card.title}: {t.num(card.count)}")
    if not out:
        out = ["چیزی منتظر شما نیست." if t.locale == "fa" else "Nothing waits for you."]
    return Answer("\n".join([*out, _open(rt, "/home")]))


async def _card(session: AsyncSession, rt: Runtime, user: User, name: str) -> Answer:
    t = Translator(user.locale)
    fa = t.locale == "fa"
    card = await work.CARDS[name](work.Desk(session, user, None, None, t.locale, datetime.now(UTC)))
    if not card.count:
        return Answer(f"{card.title}: {'موردی نیست.' if fa else 'none.'}\n{_open(rt, card.link)}")
    lines = [card.title]
    for item in card.items:
        when = t.datetime(item["at"], user.timezone) if item["at"] else ""
        note = person_chats.safe(item["note"])
        lines.append(
            "• " + " · ".join(x for x in (person_chats.safe(item["title"]), note, when) if x)
        )
    if (more := card.count - len(card.items)) > 0:
        lines.append(f"و {t.num(more)} مورد دیگر" if fa else f"and {more} more")
    return Answer("\n".join([*lines, _open(rt, card.link)]))


async def _interviews(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    return await _card(session, rt, user, "meetings")


async def _applications(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    return await _card(session, rt, user, "applications")


async def _jobs(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    t = Translator(user.locale)
    fa = t.locale == "fa"
    rows = (await job_alerts.saved(session, user.id))[:8]
    if not rows:
        none = "جست‌وجوی ذخیره‌شده‌ای ندارید." if fa else "You have no saved search."
        return Answer(f"{none}\n{_open(rt, '/discover')}")
    lines: list[str] = []
    buttons: chat_actions.Buttons = []
    for row in rows:
        if not row.enabled:
            state = "متوقف" if fa else "paused"
        elif row.last_new is None:
            state = "هنوز جست‌وجو نشده" if fa else "not checked yet"
        else:
            count = t.num(row.last_new)
            state = f"{count} آگهی جدید در آخرین جست‌وجو" if fa else f"{count} new at the last look"
        lines.append(f"• {person_chats.safe(row.name)}: {state}")
        choice = "pause" if row.enabled else "resume"
        label = chat_actions.LABELS["job_alert", choice][0 if fa else 1]
        buttons += await chat_actions.offer(
            session,
            user.id,
            "job_alert",
            row.id,
            [choice],
            where=where,
            names={choice: f"{label}: {row.name}"},
        )
    return Answer("\n".join([*lines, _open(rt, "/discover/saved")]), buttons)


async def _link(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    page = _open(rt, "/account/notifications#chats")
    if user.locale == "fa":
        return Answer(f"این گفت‌وگو وصل است. انتخاب اعلان‌ها:\n{page}")
    return Answer(f"This chat is linked. Choose your notices:\n{page}")


async def _help(session: AsyncSession, rt: Runtime, user: User, where: str) -> Answer:
    return Answer(HELP[0 if user.locale == "fa" else 1])


COMMANDS: Final = {
    "/today": _today,
    "/interviews": _interviews,
    "/applications": _applications,
    "/jobs": _jobs,
    "/link": _link,
    "/help": _help,
}


# ---- a question in the person's own words -------------------------------------------------------------


async def _question(
    session: AsyncSession, rt: Runtime, user: User, where: str, said: str, key: str
) -> Answer:
    fa, mine = user.locale == "fa", await _orgs(session, user)
    if not mine:
        text = (
            "دستیار داخل یک سازمان کار می‌کند. اول یک سازمان بسازید یا عضو یکی شوید."
            if fa
            else "The assistant works in an organization. Create or join one first."
        )
        return Answer(f"{text}\n{_open(rt, '/orgs/new')}")
    if len(mine) == 1:
        return await start_run(
            session,
            rt,
            user,
            org_id=mine[0][0].id,
            words=said,
            provider=where.partition(":")[0],
            key=key,
        )
    buttons: chat_actions.Buttons = []
    for org, _role in mine[:ORGS]:
        buttons += await chat_actions.offer(
            session,
            user.id,
            "ask",
            org.id,
            ["start"],
            where=where,
            data={"text": said},
            names={"start": org.name},
            keep=chat_actions.SURE,
        )
    return Answer(
        "برای کدام سازمان می‌پرسید؟" if fa else "Which organization is this about?", buttons
    )


async def start_run(
    session: AsyncSession,
    rt: Runtime,
    user: User,
    *,
    org_id: str,
    words: str,
    provider: str,
    key: str,
) -> Answer:
    """``launch`` checks the membership again; ``suggest`` lets the run read, and nothing else
    without an approval."""
    from resana_core.services import org_agents

    allowed, _ = await rt.limiter.hit(f"chat-ask:{user.id}", limit=ASKS, window_seconds=600)
    if not allowed:
        raise ProblemError(429, "rate_limited", "too many tries; wait a moment")
    run = await org_agents.launch(
        session,
        rt,
        org_id=org_id,
        person=user,
        agent_id=rt.settings.copilot_default_agent,
        message=words,
        title=words.split("\n", 1)[0][:120],
        kind=f"chat:{provider}",
        key=f"chat:{provider}:{key}",
        autonomy="suggest",
    )
    link = _open(rt, f"/copilot?org={org_id}&run={run.id}")
    if user.locale == "fa":
        return Answer(f"شروع کردم. وقتی تمام شد همین‌جا خبر می‌دهم.\n{link}")
    return Answer(f"Started. You will hear here when it is done.\n{link}")


async def announce(session: AsyncSession, rt: Runtime, run: AgentRun) -> None:
    """The run a chat asked for ended: say so there. Its answer is read after sign-in."""
    provider, user = run.kind.partition(":")[2], await session.get(User, run.on_behalf_of or "")
    chat_id = (await person_chats.chats(session, user.id)).get(provider) if user else None
    if user is None or chat_id is None:
        return
    good, link = run.status == "succeeded", _open(rt, f"/copilot?org={run.org_id}&run={run.id}")
    if user.locale == "fa":
        text = "پاسخ شما آماده است." if good else "این کار تمام نشد. دلیلش را ببینید."
    else:
        text = "Your answer is ready." if good else "This did not finish. See why."
    await person_chats.say(session, provider, chat_id, f"{text}\n{link}")
