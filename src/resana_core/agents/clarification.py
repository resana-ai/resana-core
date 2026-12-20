"""A bare first request should not open personal records before its purpose is clear."""

import re

_WORDS = re.compile(r"[^\W_]+")
_ALLOWED = frozenset(
    [
        "a",
        "an",
        "the",
        "for",
        "my",
        "me",
        "please",
        "could",
        "can",
        "would",
        "you",
        "like",
        "to",
        "i",
        "want",
        "in",
        "on",
        "یک",
        "یه",
        "برای",
        "برایم",
        "برام",
        "من",
        "در",
        "از",
        "با",
        "را",
        "رو",
        "لطفا",
        "لطفاً",
        "می",
        "خواهم",
        "میخواهم",
        "میشه",
        "وقت",
        "جلسه",
        "رزرو",
        "کن",
        "کنید",
        "بگیر",
        "بگیرید",
        "هماهنگ",
        "تنظیم",
        "book",
        "reserve",
        "schedule",
        "set",
        "up",
        "arrange",
        "session",
        "interview",
        "مصاحبه",
        "meeting",
        "mentor",
        "mentoring",
        "tajrobe",
        "منتور",
        "منتوری",
        "مربی",
        "تجربه",
    ]
)
_SCHEDULE = frozenset(
    ["book", "reserve", "arrange", "schedule", "set", "رزرو", "بگیر", "بگیرید", "هماهنگ", "تنظیم"]
)
_INTERVIEW = frozenset(["interview", "مصاحبه"])
_SESSION = frozenset(["meeting", "session", "جلسه", "وقت", *_INTERVIEW])
_MENTOR = frozenset(["mentor", "mentoring", "tajrobe", "منتور", "منتوری", "مربی", "تجربه"])


def scheduling_key(message: str) -> str | None:
    """Only bare requests. Names, times, attachments and further instructions stay intact."""
    text = message.lower().translate(str.maketrans("يك", "یک", "ً"))
    words = set(_WORDS.findall(text))
    if not words <= _ALLOWED or not words & _SESSION or not words & _SCHEDULE:
        return None
    if words & _INTERVIEW and not words & _MENTOR:
        return "agents.interview_details"
    return "agents.mentor_details" if words & _MENTOR else "agents.meeting_details"


# Avoid guessing which role, city, records or paid service the person intended.
# A query with its own criteria, a name or another task keeps the normal workflow.
_POLITE = frozenset(
    [
        "i",
        "a",
        "an",
        "the",
        "this",
        "me",
        "my",
        "for",
        "you",
        "can",
        "could",
        "would",
        "please",
        "to",
        "help",
        "with",
        "لطفا",
        "من",
        "منو",
        "با",
        "یک",
        "یه",
        "این",
        "را",
        "رو",
        "برام",
        "برای",
        "برایم",
        "کن",
        "کنید",
    ]
)
_JOBS = _POLITE | frozenset(
    [
        "find",
        "get",
        "want",
        "need",
        "work",
        "jobs",
        "job",
        "employment",
        "good",
        "new",
        "suitable",
        "looking",
        "search",
        "کار",
        "شغل",
        "موقعیت",
        "شغلی",
        "جور",
        "خوب",
        "مناسب",
        "جدید",
        "می",
        "خواهم",
        "میخواهم",
        "میخوام",
        "بگرد",
        "پیدا",
        "برام",
    ]
)
_LEARNING = _POLITE | frozenset(
    [
        "fix",
        "improve",
        "plan",
        "learning",
        "roadmap",
        "study",
        "career",
        "set",
        "up",
        "مسیرم",
        "مسیر",
        "برنامه",
        "یادگیری",
        "آموزش",
        "آموزشم",
        "نقشه",
        "راه",
        "درس",
        "درست",
        "تنظیم",
        "بهتر",
        "بساز",
        "بچین",
    ]
)
_CALL = _POLITE | frozenset(
    [
        "call",
        "phone",
        "employer",
        "recruiter",
        "hiring",
        "manager",
        "company",
        "and",
        "negotiate",
        "salary",
        "offer",
        "pay",
        "تماس",
        "بگیر",
        "بگیرید",
        "زنگ",
        "بزن",
        "بزنید",
        "کارفرما",
        "به",
        "شرکت",
        "مذاکره",
        "حقوق",
        "و",
        "درباره",
    ]
)
_BUY = _POLITE | frozenset(
    [
        "pay",
        "buy",
        "purchase",
        "course",
        "courses",
        "enrol",
        "enroll",
        "and",
        "coursera",
        "card",
        "credit",
        "debit",
        "دوره",
        "ثبت",
        "نام",
        "کن",
        "پول",
        "هزینه",
        "بخر",
        "بخرید",
        "پرداخت",
        "کارت",
        "کورسرا",
    ]
)


def first_question(agent: str, message: str) -> str | None:
    """Restrict only short, unqualified first turns of the personal assistant."""
    if meeting := scheduling_key(message):
        return meeting
    if agent != "resana.talent_copilot" or len(message) > 170 or "--- file:" in message:
        return None
    text = message.casefold().translate(str.maketrans("يك", "یک", "ًٔ"))
    words = set(_WORDS.findall(text))
    if (
        words <= _JOBS
        and words & {"job", "jobs", "employment", "work", "کار", "شغل", "موقعیت"}
        and words
        & {
            "find",
            "get",
            "need",
            "want",
            "looking",
            "search",
            "پیدا",
            "بگرد",
            "جور",
            "خواهم",
            "میخواهم",
            "میخوام",
        }
    ):
        return "agents.job_search_details"
    if (
        words <= _LEARNING
        and words
        & {"learning", "roadmap", "study", "career", "مسیرم", "مسیر", "یادگیری", "آموزشم", "آموزش"}
        and words & {"help", "fix", "improve", "set", "درست", "تنظیم", "بهتر", "بساز", "بچین"}
    ):
        return "agents.learning_details"
    if (
        words <= _CALL
        and words & {"call", "phone", "بگیر", "بگیرید", "بزن", "بزنید"}
        and words & {"employer", "recruiter", "company", "کارفرما", "شرکت"}
    ):
        return "agents.employer_call_details"
    if (
        words <= _BUY
        and words & {"pay", "purchase", "buy", "پرداخت", "بخر", "بخرید"}
        and words & {"course", "courses", "دوره"}
    ):
        return "agents.course_purchase_details"
    return None
