"""Which tools a model sees in one turn.

The products together offer hundreds of tools, and a model shown all of them chooses badly, slowly
and at a high price. Above ``SHOWN`` tools a turn holds the ones the run already used, the ones
``core.find_tools`` found, a few that every conversation needs, and those whose words fit what the
person wrote. The rest stay one search away. This only decides what is *shown*: whether a call is
allowed is the gateway's decision, for every tool, shown or not.
"""

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from resana_core.mcp.gateway import ToolSpec

FINDER = "core.find_tools"
QUALIFIED = re.compile(r"(?<![\w./-])([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)(?![\w/-]|\.[\w])")
SHOWN = 32
FOUND = 12  # tools one search returns
ALWAYS = (
    FINDER,
    "core.whoami",
    "core.my_work",
    "core.search_workspace",
    "core.remember",
    "core.recall",
    "core.request_approval",
)

# Tools are described in English; people write in both languages. The start of a Persian word on
# the left, the English words that tools use on the right.
PERSIAN: dict[str, str] = {
    "آزمون": "test assessment",
    "آفر": "offer",
    "آگهی": "job posting",
    "آموزش": "course learning",
    "اعلان": "notice notification",
    "ارجاع": "referral",
    "ارسال": "send",
    "استخدام": "hire hiring",
    "اضافه": "add create",
    "امضا": "sign signature",
    "انتشار": "publish",
    "بایگانی": "archive",
    "بپرس": "ask",
    "بررسی": "review check",
    "بساز": "create",
    "پاک": "delete remove",
    "پاسخ": "answer reply",
    "پروژه": "project",
    "پرونده": "case",
    "پرسش": "question",
    "پیام": "message",
    "پیشنهاد": "offer suggest",
    "تأیید": "approve confirm",
    "تایید": "approve confirm",
    "تغییر": "update change",
    "تقویم": "calendar",
    "تمرین": "practice exercise",
    "جستجو": "search find",
    "جست": "search find",
    "جریان": "jaryan",
    "جویا": "jooya",
    "درصد": "percent progress",
    "پیشرفت": "progress",
    "جلسه": "session meeting",
    "جلسات": "sessions meetings",
    "جدید": "create new",
    "حذف": "delete remove",
    "حقوق": "salary pay",
    "حقوقم": "salary pay wages labor rights",
    "خروجی": "export",
    "درخواست": "application request",
    "دستمزد": "wages labor pay",
    "دعوت": "invite",
    "دوره": "course",
    "رد": "reject decline",
    "رزرو": "book reserve",
    "ذخیره": "save saved",
    "رزومه": "resume",
    "سؤال": "question",
    "سوال": "question",
    "سوابق": "records history",
    "سپر": "separ",
    "زمان": "time schedule",
    "ساخت": "create",
    "شعبه": "branch",
    "شیفت": "shift",
    "شغل": "job",
    "فرصت": "opportunity job",
    "قانون": "law",
    "قرارداد": "contract",
    "کارجو": "candidate",
    "کد": "code",
    "کارنامه": "report result",
    "کتابخانه": "library",
    "کتاب": "book",
    "مطالعه": "reading",
    "یادداشت": "notes",
    "گزارش": "report",
    "گواهی": "certificate credential",
    "لغو": "cancel",
    "لینک": "link",
    "متقاضی": "applicant candidate",
    "محاسبه": "calculate",
    "مدرک": "document credential",
    "مربی": "mentor",
    "مرخصی": "leave",
    "مسیر": "masir roadmap path",
    "مصاحبه": "interview",
    "معرف": "referral reference",
    "مقایسه": "compare",
    "منتشر": "publish",
    "منتور": "mentor",
    "موقعیت": "job opening",
    "مهارت": "skill",
    "نامزد": "candidate",
    "نامه": "letter",
    "نظر": "feedback review",
    "نوبت": "slot booking",
    "ورود": "onboarding",
    "وقت": "slot time",
    "ویرایش": "edit update",
    "ویترین": "vitrin",
    "هدف": "goal",
    "یادآور": "reminder",
}
_STOP = (  # one string reads better than sixty quoted words
    "a an and are as at be by can do does for from get has have how i in is it its me my of on or "
    "please that the their them then there this to want what when which who will with you your "
    "از است این آن با برای به تا در را رو که من تو ما شما می های ها یک کن کنم کنید لطفا چه و یا"
)
STOP = frozenset(_STOP.split())
_WORD = re.compile(r"[^\W_]+")
_LETTERS = str.maketrans({"ي": "ی", "ك": "ک", "أ": "ا", "إ": "ا", "\u200c": " ", "ـ": None})


def _stem(word: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            word = word[: -len(end)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


_PERSIAN = sorted(
    ((k.translate(_LETTERS), v.split()) for k, v in PERSIAN.items()), key=lambda p: -len(p[0])
)


def words(text: str) -> set[str]:
    """The stems of a text, with the English words for the Persian ones it holds."""
    out: set[str] = set()
    for word in _WORD.findall(text.lower().translate(_LETTERS)):
        if word in STOP or len(word) < 2:
            continue
        out.add(_stem(word))
        for start, english in _PERSIAN:
            # a two-letter word ("رد") must stand alone: too many others begin with it
            if word == start or (len(start) > 2 and word.startswith(start)):
                out.update(_stem(e) for e in english)
                break
    return out


def rank(specs: Iterable[ToolSpec], text: str, *, floor: float = 1.0) -> list[ToolSpec]:
    """The tools whose name, title or description fit the text, best first."""
    wanted = words(text)
    if not wanted:
        return []
    scored: list[tuple[float, str, ToolSpec]] = []
    for spec in specs:
        name = words(spec.tool.replace("_", " "))
        about = words(f"{spec.title or ''} {spec.description}")
        score = 3.0 * len(wanted & name) + 1.0 * len(wanted & (about - name))
        if _stem(spec.product) in wanted:
            score += 2.0
        if score >= floor:
            # of two equal fits the one with the shorter name is the more general one
            scored.append((-score - 1.0 / (1 + len(name)), spec.name, spec))
    return [spec for _, _, spec in sorted(scored, key=lambda s: s[:2])]


def found_in(outcomes: Iterable[dict[str, Any]]) -> list[str]:
    """The names that earlier searches of the run returned, the newest search first."""
    out: list[str] = []
    for outcome in outcomes:
        if outcome.get("tool") != FINDER or outcome.get("status") != "ok":
            continue
        result = outcome.get("result")
        tools = result.get("tools") if isinstance(result, dict) else None
        names = [str(t["name"]) for t in tools or [] if isinstance(t, dict) and t.get("name")]
        out = names + out
    return out


def _personal_read(terms: set[str], said: str) -> str | None:
    if terms & {"jooya", "masir"} and not terms & words(
        "create add edit change update set remove delete pause stop dismiss save approve reject "
        "send apply submit cancel rule resume undo متوقف نگه ویرایش تغییر حذف رد ثبت بفرست"
    ):
        if "masir" in terms and "library" in terms and not terms & words("note notes link"):
            return "masir.list_my_library"
        if "jooya" in terms:
            if terms & words("application applications"):
                return "jooya.list_jooya_applications"
            if terms & words("opportunity opportunities job jobs opening openings"):
                return "jooya.list_jooya_opportunities"
    if terms & words("tajrobe تجربه mentor"):
        if "code" in terms and terms & words("session booking records"):
            return "tajrobe.search_records"
        if "session" in terms and not terms & words("cancel book reserve reschedule change search"):
            return "tajrobe.list_my_sessions"
    if (
        "jaryan" in terms
        and "job" in terms
        and terms & words("saved")
        and not terms & words("delete remove unsave apply")
        and not re.search(r"ذخیره[\s\u200c]+(?:ب?کن|نکن)", said.translate(_LETTERS))
    ):
        return "jaryan.list_saved_jobs"
    return None


def career_hint(shown: Sequence[ToolSpec], said: str, model_name: Callable[[str], str]) -> str:
    """Clarify common multi-step requests with the product's visible, callable tools.

    No user values or returned data become system instructions. The model still
    has to check the person's intent, missing inputs and previous outcomes.
    """
    visible = {spec.name for spec in shown}
    terms = words(said)
    hints = []

    def add(name: str, detail: str) -> None:
        if name in visible:
            hints.append(f"{model_name(name)} {detail}")

    # Asking which information to provide is not permission to read a record.
    # Scope this hint to a single visible detail tool so a large registry does
    # not force an arbitrary product or request six different identifiers.
    if len(visible) == 1:
        tool = next(iter(visible))
        lookup = {
            "ahanroba.get_campaign": "campaign",
            "kadr.get_job": "job",
            "niroo.get_hire": "hiring project",
            "moaref.get_job": "referral job",
            "fori.get_requisition_part": "requisition",
            "pazira.get_onboarding_status": "onboarding record",
        }.get(tool)
        if lookup and re.search(
            r"\b(?:which|what)\s+(?:details|information|id(?:entifier)?|do you need)\b"
            r"|چه شناسه|شناسه.{0,48}(?:لازم|نگفته|بپرس)",
            said.casefold().translate(_LETTERS),
        ):
            add(
                tool,
                f"needs the {lookup} ID. If the person is asking what to provide, "
                "ask one short question for that ID in the person's language, without calling "
                "a tool. Never guess an ID or promise unverified fields.",
            )

    wanted = _personal_read(terms, said)
    if wanted == "masir.list_my_library":
        add(
            wanted,
            "use progress_only true for titles, formats, authors and percentages. Never request "
            "private notes for a progress check. Keep the same filters on subsequent pages.",
        )
    if wanted == "jooya.list_jooya_opportunities":
        add(
            wanted,
            "shows existing matches, normally from the last seven days. For a matches request, "
            "start with one call to this list alone. No parallel status check is needed. "
            "Report the returned period and total. Do not start a search or change any opening.",
        )
    if wanted == "jooya.list_jooya_applications":
        add(
            wanted,
            "lists this person's applications. For a sent count, start with one call to this "
            "list alone. No parallel status check is needed. Count only submitted applications, "
            "excluding drafts, waiting and cancelled items. Check pagination before reporting "
            "a total. Never use the unfiltered total as the number sent.",
        )
    if wanted == "jaryan.list_saved_jobs":
        add(
            wanted,
            "lists the person's saved jobs. Use its job titles, employers and statuses. A question about saved jobs never authorizes a change.",
        )
    if terms & words("tajrobe تجربه mentor"):
        if wanted == "tajrobe.list_my_sessions":
            add(
                "tajrobe.list_my_sessions",
                "lists the person's existing bookings directly. For their list, report the "
                "returned names, times and statuses as given. Distinguish cancelled sessions.",
            )
        if "session" in terms and "cancel" in terms:
            add(
                "tajrobe.cancel_session",
                "takes an existing one-to-one booking ID. With the ID and reason supplied, no group or session lookup is needed.",
            )
        if (
            "session" in terms
            and terms & words("book reserve")
            and wanted != "tajrobe.search_records"
        ):
            add(
                "tajrobe.book_session",
                "checks the offering and time itself. With an offering ID, exact time with offset and goal, no previous lookup is needed.",
            )
        if "question" in terms:
            add(
                "tajrobe.ask_question",
                "accepts the short-question offering ID and exact question. A draft alone is never a request to send.",
            )
        if wanted == "tajrobe.search_records":
            add(
                wanted,
                "takes the booking code as q with booking_only=true. Only an exact_session_id proves a match. Use the matching item to answer directly. Checking a code never authorizes a new booking.",
            )
        elif terms & words("search records"):
            add(
                "tajrobe.search_records",
                "searches this person's records directly, including by booking code.",
            )
    if terms & words("separ wages labor"):
        if terms & words("wages labor rights law"):
            add(
                "separ.ask_labor_law",
                "is the first step for a labor law question. Use only returned approved sources. Without sources offer a lawyer and state no rules. A question alone never authorizes opening a case.",
            )
        elif "case" in terms:
            add(
                "separ.create_case",
                "can open a case directly when requested with a title. After success, explain how the person can delete it on its page. A request for instructions never authorizes deletion.",
            )
    if not hints:
        return ""
    return (
        "Use the following available tools only for the person's explicit requests. "
        "Do not search for a tool already shown, repeat completed work or bypass confirmation.\n"
        + "\n".join(hints)
    )


def choose(
    specs: Sequence[ToolSpec], *, said: str, used: Sequence[str], found: Sequence[str]
) -> list[ToolSpec]:
    """The tools of one turn. All of them when they are few, or when this agent has no finder:
    hiding a tool from a model that cannot look for it would take the tool away."""
    by_name = {s.name: s for s in specs}
    # An explicit qualified name pinpoints a tool, never a permission or an instruction.
    named = {name for name in QUALIFIED.findall(said) if name in by_name}
    priority = list(named) if len(named) == 1 else []
    if not named and (wanted := _personal_read(words(said), said)) and wanted in by_name:
        priority.append(wanted)
    if len(specs) <= SHOWN or FINDER not in by_name:
        return sorted(specs, key=lambda s: s.name not in priority) if priority else list(specs)
    order = [
        *priority,
        *ALWAYS,
        *found[: FOUND * 2],
        *reversed(used),
        *(s.name for s in rank(specs, said)),
    ]
    picked = [by_name[n] for n in dict.fromkeys(order) if n in by_name][:SHOWN]
    shown = {s.name for s in picked}
    # the same order every turn, so that the model's provider can reuse what it already read
    return [by_name[name] for name in priority] + [
        s for s in specs if s.name in shown and s.name not in priority
    ]


def note(shown: Sequence[ToolSpec], specs: Sequence[ToolSpec]) -> str:
    """What the system prompt says when only a part of the tools is shown."""
    if len(shown) >= len(specs):
        return ""
    counts = Counter(s.product for s in specs)
    listing = ", ".join(f"{product} {n}" for product, n in sorted(counts.items()))
    return (
        f"You see {len(shown)} of your {len(specs)} tools ({listing}). The person can do through "
        f"you what they can do in the products. If no tool you see fits, call {FINDER} with a few "
        "English words for the action before you say that something is not possible."
    )
