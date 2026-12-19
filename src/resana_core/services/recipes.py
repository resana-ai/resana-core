"""Ready rules a person starts from. A recipe only fills the form: it is tried on past events,
saved and switched on like any other rule, and it is offered only when a product that is installed
publishes its event."""

from typing import Any

WEEKDAYS = ["sat", "sun", "mon", "tue", "wed"]
COPILOT = "resana.hire_copilot"


def _event(name: str) -> dict[str, Any]:
    return {"type": "event", "event": name}


def _notify(to: str, fa: str, en: str) -> dict[str, Any]:
    return {"type": "notify", "to": to, "text": {"fa": fa, "en": en}}


def _agent(fa: str, en: str) -> dict[str, Any]:
    return {"type": "agent", "agent": COPILOT, "message": {"fa": fa, "en": en}}


NEW = _notify(
    "recruiters",
    "یک درخواست جدید رسید. برای دیدنش وارد رسانا شوید.",
    "A new application arrived. Open Resana to read it.",
)
RECIPES: tuple[dict[str, Any], ...] = (
    {
        "id": "new_application",
        "name": {
            "fa": "خبر درخواست جدید به تیم جذب",
            "en": "Tell recruiters about a new application",
        },
        "trigger": _event("core.application.created"),
        "actions": [NEW],
    },
    {
        "id": "new_candidate_kadr",
        "name": {
            "fa": "خبر متقاضی جدید در کادر",
            "en": "Tell recruiters about a new Kadr candidate",
        },
        "trigger": _event("kadr.application.received"),
        "actions": [NEW],
    },
    {
        "id": "new_candidate_fori",
        "name": {
            "fa": "خبر متقاضی جدید در فوری",
            "en": "Tell recruiters about a new Fori candidate",
        },
        "trigger": _event("fori.application.received"),
        "actions": [NEW],
    },
    {
        "id": "interviews_tomorrow",
        "name": {"fa": "آمادگی برای مصاحبه‌های فردا", "en": "Prepare tomorrow’s interviews"},
        "trigger": {"type": "schedule", "days": ["fri", "sat", "sun", "mon", "tue"], "at": "17:00"},
        "actions": [
            _agent(
                "مصاحبه‌های فردا را پیدا کن. برای هر کدام ساعت، نقش و سه پرسش مرتبط با شرح شغل را "
                "بنویس. یادآوری متقاضی را فقط پیش‌نویس کن و برای ارسال تأیید بگیر.",
                "Find tomorrow’s interviews. For each one give the time, the role and three "
                "questions drawn from the job description. Draft the candidate’s reminder only, "
                "and ask for approval before sending it.",
            )
        ],
    },
    {
        "id": "silent_candidates",
        "name": {"fa": "پیگیری متقاضی‌های بی‌خبر", "en": "Follow up with candidates left waiting"},
        "trigger": {"type": "schedule", "days": WEEKDAYS, "at": "10:00"},
        "actions": [
            _agent(
                "متقاضی‌هایی را پیدا کن که پنج روز یا بیشتر خبری از ما نگرفته‌اند. فهرستشان را با "
                "تاریخ آخرین تغییر بیاور و برای هر نفر یک پیام پیگیری کوتاه پیش‌نویس کن. چیزی را "
                "بدون تأیید نفرست و دربارهٔ کسی تصمیم نگیر.",
                "Find candidates who have heard nothing from us for five days or more. List them "
                "with the date of the last change and draft a short follow-up for each. Send "
                "nothing without approval, and decide nothing about anyone.",
            )
        ],
    },
    {
        "id": "offers_expiring",
        "name": {"fa": "پیشنهادهای همکاری‌ای که مهلتشان نزدیک است", "en": "Offers about to expire"},
        "trigger": {"type": "schedule", "days": WEEKDAYS, "at": "09:00"},
        "actions": [
            _agent(
                "پیشنهادهای همکاری‌ای را پیدا کن که سه روز دیگر مهلتشان تمام می‌شود و "
                "پاسخی ندارند. نقش و مهلت هر کدام را بنویس و قدم بعدی را پیشنهاد کن.",
                "Find sent offers with no answer that expire within three days. Give the role and "
                "the last day of each, and suggest the next step.",
            )
        ],
    },
    {
        "id": "weekly_pipeline",
        "name": {"fa": "گزارش هفتگی جذب", "en": "Weekly hiring report"},
        "trigger": {"type": "schedule", "days": ["sat"], "at": "08:30"},
        "actions": [
            _agent(
                "وضعیت استخدام هفتهٔ گذشته را خلاصه کن: آگهی‌های باز، درخواست‌های جدید، مصاحبه‌ها، "
                "پیشنهادها و هر مرحله‌ای که کار در آن مانده است. فقط عددهایی را بنویس که از "
                "ابزارها گرفته‌ای.",
                "Summarise last week’s hiring: open jobs, new applications, interviews, offers "
                "and any stage where work is stuck. Give only numbers you read from your tools.",
            )
        ],
    },
    {
        "id": "job_to_channel",
        "name": {"fa": "خبر آگهی جدید در کانال", "en": "Announce a new job in a channel"},
        "trigger": _event("core.job.published"),
        "actions": [
            {
                "type": "channel",
                "connection": "",
                "text": {
                    "fa": "یک آگهی جدید منتشر کردیم. جزئیات در صفحهٔ شرکت ما.",
                    "en": "We published a new job. The details are on our company page.",
                },
            }
        ],
    },
    {
        "id": "missed_meeting",
        "name": {"fa": "غیبت در جلسهٔ مصاحبه", "en": "A missed interview"},
        "trigger": _event("vaght.booking.no_show"),
        "actions": [
            _agent(
                "در این جلسه کسی حاضر نشده است. مصاحبه را پیدا کن و پیام مودبانه‌ای برای تعیین "
                "زمان جدید پیش‌نویس کن. پیش از ارسال تأیید بگیر.",
                "Nobody came to this meeting. Find the interview and draft a polite message to "
                "agree on a new time. Ask for approval before sending.",
            )
        ],
    },
    {
        "id": "new_hire_ready",
        "name": {"fa": "شروع کار همکار جدید", "en": "A new hire is about to start"},
        "trigger": _event("pazira.contract.signed"),
        "actions": [
            _notify(
                "managers",
                "همکار جدید قرارداد را امضا کرد. کارهای پیش از شروع را در پذیرا ببینید.",
                "A new hire signed the contract. See what is left before day one in Pazira.",
            )
        ],
    },
)


def _in(value: Any, locale: str) -> Any:
    if isinstance(value, dict) and set(value) == {"fa", "en"}:
        return value["fa" if locale == "fa" else "en"]
    if isinstance(value, dict):
        return {k: _in(v, locale) for k, v in value.items()}
    return [_in(v, locale) for v in value] if isinstance(value, list) else value


def offered(events: set[str], locale: str) -> list[dict[str, Any]]:
    return [
        _in(r, locale)
        for r in RECIPES
        if r["trigger"]["type"] == "schedule" or r["trigger"]["event"] in events
    ]


def rule(recipe_id: str, events: set[str], locale: str) -> dict[str, Any] | None:
    """The form a recipe fills, or None when it is unknown or its product is not installed."""
    found = next((r for r in offered(events, locale) if r["id"] == recipe_id), None)
    if found is None:
        return None
    outward = any(a["type"] == "channel" for a in found["actions"])
    return {**{k: v for k, v in found.items() if k != "id"}, "conditions": [], "ask_first": outward}
