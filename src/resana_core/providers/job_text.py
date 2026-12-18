"""A job posting read out of a post's own words, by rules alone: no model, no guessing.

The rules are the ones Jooya reads forwarded Telegram and Bale posts with; the two are compared on
the same posts (tests/unit/test_job_text.py). What the text does not say stays empty and is named
in ``missing``. The text is somebody else's: it is never obeyed, and nothing in it is opened here.
"""

import re
from decimal import Decimal
from typing import Any, Final

from resana_core.providers.job_sources import pay

MOST = 20_000
TECH: Final = (
    "Python", "FastAPI", "Django", "Flask", "PostgreSQL", "MySQL", "Redis", "Kafka", "Docker",
    "Kubernetes", "React", "Next.js", "Vue", "Angular", "TypeScript", "JavaScript", "Node.js",
    "Go", "Golang", "Java", "Spring", "C#", ".NET", "Rust", "GraphQL", "gRPC", "Git", "CI/CD",
    "Linux", "Microservices", "RabbitMQ", "Celery", "MongoDB", "Elasticsearch", "Machine Learning",
    "Deep Learning", "PyTorch", "TensorFlow", "Pandas", "NumPy", "AWS", "Terraform", "Prometheus",
    "Grafana",
)  # fmt: skip
CITIES: Final = (
    "تهران", "مشهد", "اصفهان", "شیراز", "تبریز", "کرج", "قم", "اهواز", "کرمانشاه", "رشت",
    "کرمان", "ارومیه", "یزد", "همدان", "زاهدان", "قزوین",
)  # fmt: skip
SPOKEN: Final = {
    "پایتون": "Python", "جنگو": "Django", "فست‌ای‌پی‌آی": "FastAPI", "داکر": "Docker",
    "کوبرنتیز": "Kubernetes", "پستگرس": "PostgreSQL", "ردیس": "Redis", "کافکا": "Kafka",
    "ریکت": "React", "نکست": "Next.js", "نودجی‌اس": "Node.js", "تایپ‌اسکریپت": "TypeScript",
    "جاوااسکریپت": "JavaScript", "میکروسرویس": "Microservices", "گولنگ": "Go", "جاوا": "Java",
}  # fmt: skip
_TITLE: Final = (
    r"^[\W_]*(?:عنوان\s*(?:شغلی)?|موقعیت\s*(?:شغلی)?|سمت|شغل|Job\s*Title|Position|Role)"
    r"\s*[:：\-]\s*(.+)$",
    r"^[\W_]*(?:استخدام\s*فوری|استخدام|نیازمند|دعوت\s*به\s*همکاری|Hiring|We\s*are\s*hiring)"
    r"\s*[:：\-]?\s*(.+)$",
)
_COMPANY: Final = (
    r"^[\W_]*(?:شرکت|مجموعه|سازمان|استارتاپ|کمپانی|Company|Organization)\s*[:：\-]\s*(.+)$",
    r"^[\W_]*در\s+(?:شرکت|مجموعه)\s+(.+)$",
)
_ROLE: Final = (
    "مهندس", "برنامه‌نویس", "توسعه‌دهنده", "مدیر", "طراح", "کارشناس", "developer", "engineer",
    "designer", "lead", "senior", "junior", "specialist",
)  # fmt: skip
_HIRING: Final = re.compile(
    r"استخدام|نیازمند|دعوت به همکاری|جذب|موقعیت شغلی|ارسال رزومه|hiring|vacancy|job opening|"
    r"apply|join our team|we are looking",
    re.IGNORECASE,
)
_SKILLS: Final = (
    "مهارت", "الزامات", "شرایط", "نیازمندی", "تخصص", "requirements", "skills", "qualifications",
    "tech stack",
)  # fmt: skip
_AFTER: Final = ("تماس", "ارسال", "حقوق", "مزایا", "contact", "apply", "salary")
_TYPES: Final = (
    ("internship", r"کارآموز|\bintern(ship)?\b"),
    ("part_time", r"پاره[\s‌]*وقت|نیمه[\s‌]*وقت|\bpart[\s-]*time\b"),
    ("full_time", r"تمام[\s‌]*وقت|\bfull[\s-]*time\b"),
    ("contract", r"پروژه[\s‌]*ای|قراردادی|\bcontract\b|\bfreelance\b"),
    ("temporary", r"\bموقت\b|\btemporary\b"),
    ("volunteer", r"داوطلب|\bvolunteer\b"),
)
_LEVELS: Final = (
    ("intern", r"کارآموز|\bintern(ship)?\b"),
    ("lead", r"سرپرست|راهبر|تیم[\s‌]*لید|لید\s*تیم|\blead\b"),
    ("senior", r"ارشد|سنیور|\bsenior\b|\bsr\b"),
    ("junior", r"جونیور|تازه[\s‌]*کار|\bjunior\b|\bjr\b"),
    ("mid", r"میدلول|میان[\s‌]*رده|\bmid[\s-]*level\b|\bmid\b"),
)
_AMOUNT = r"\d+(?:[.,،٬٫]\d+)*"
_PAY: Final = re.compile(
    rf"(?:({_AMOUNT})\s*(میلیون)?\s*(?:تومان|ریال)?\s*(?:تا|الی|-|–|—)\s*)?"
    rf"({_AMOUNT})\s*(میلیون)?\s*(تومان|ریال)"
)
_QUOTES = re.compile(r"^[«\"']|[»\"']$")


def _bare(text: str) -> str:
    return _QUOTES.sub("", text.strip()).strip()


def title(lines: list[str]) -> str:
    for one in lines[:8]:
        for pattern in _TITLE:
            found = re.match(pattern, one, re.IGNORECASE)
            if found and len(_bare(found.group(1))) > 2:
                return _bare(found.group(1))[:220]
    if not lines:
        return ""
    first = re.sub(r"^[\W_]*[«\"']|[»\"']$", "", lines[0]).strip()
    if any(word in lines[0].lower() for word in _ROLE):
        return first[:220]
    return first if len(first) < 80 else first[:77].rstrip() + "…"


def company(lines: list[str]) -> str:
    """Only what is named as the employer. A channel or a mail domain in the text is not."""
    for one in lines[:8]:
        for pattern in _COMPANY:
            found = re.match(pattern, one, re.IGNORECASE)
            if found and _bare(found.group(1)):
                return _bare(found.group(1))[:140]
    return ""


def skills(text: str, lines: list[str]) -> list[str]:
    found = {
        word
        for word in TECH
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", text, re.IGNORECASE)
    }
    found |= {latin for spoken, latin in SPOKEN.items() if spoken in text}
    inside = False
    for one in lines:
        low = one.lower()
        if any(word in low for word in _SKILLS) and len(one) < 40:
            inside = True
        elif inside and any(word in low for word in _AFTER):
            inside = False
        elif inside:
            item = re.sub(r"^[-*•✓+\d.]\s*", "", one).strip()
            if item and len(item) < 60:
                found.add(item)
    return sorted(found)[:40]


def contacts(text: str) -> list[dict[str, str]]:
    found: list[tuple[str, str]] = [
        ("email", v)
        for v in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text)
    ]
    found += [
        ("telegram", "@" + v)
        for v in re.findall(r"(?:https?://t\.me/|(?<![\w.+-])@)([a-zA-Z0-9_]{5,32})", text)
    ]
    found += [("phone", v) for v in re.findall(r"(?<!\d)(?:\+98|0098|0)?9\d{9}(?!\d)", text)]
    found += [("url", v.rstrip(".,،)»")) for v in re.findall(r"https?://(?!t\.me/)[^\s]+", text)]
    return [{"kind": k, "value": v[:300]} for k, v in dict.fromkeys(found)][:20]


def _toman(number: str, millions: bool, rial: bool) -> Decimal | None:
    if millions:
        whole = re.sub(r"[.,،٬٫]", ".", number)
        if whole.count(".") > 1:
            return None
        amount = Decimal(whole) * 1_000_000
    else:
        amount = Decimal(re.sub(r"[.,،٬٫]", "", number))
    return amount / 10 if rial else amount


def salary(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """The amount in toman and the words it came from. One amount is the least that is paid."""
    found = _PAY.search(text)
    if not found:
        return None, None
    low, low_millions, high, millions, unit = found.groups()
    top = _toman(high, bool(millions), unit == "ریال")
    least = _toman(low, bool(low_millions or millions), unit == "ریال") if low else None
    if top is None:
        return None, found.group(0).strip()[:120]
    if least is not None and least > top:
        least = None
    around = text[max(0, found.start() - 40) : found.end() + 25]
    period = "month" if re.search(r"ماه|month", around, re.IGNORECASE) else None
    low_end, top_end = (top, None) if least is None else (least, top)
    return pay(low_end, top_end, "IRT", period), found.group(0).strip()[:120]


def mode(text: str) -> str | None:
    low = text.lower()
    for name, words in (
        ("remote", ("دورکاری", "دورکار", "کاملا ریموت", "remote")),
        ("hybrid", ("هیبرید", "ترکیبی", "hybrid")),
        ("on_site", ("حضوری", "on-site", "onsite")),
    ):
        if any(word in low for word in words):
            return name
    return None


def _first(rules: tuple[tuple[str, str], ...], text: str) -> str | None:
    return next((k for k, p in rules if re.search(p, text, re.IGNORECASE)), None)


FIELDS: Final = (
    "title", "company", "place", "mode", "type", "level", "pay", "tags", "contacts", "expires_at",
)  # fmt: skip


def missing(draft: dict[str, Any]) -> list[str]:
    return [name for name in FIELDS if not draft.get(name)]


def read(text: str) -> tuple[dict[str, Any], bool]:
    """The draft of a posting and whether the text looks like one."""
    text = text.replace("\r\n", "\n").strip()[:MOST]
    lines = [one.strip() for one in text.splitlines() if one.strip()]
    where = mode(text)
    amount, words = salary(text)
    name = title(lines)
    draft: dict[str, Any] = {
        "title": name,
        "company": company(lines),
        "place": next((c for c in CITIES if re.search(rf"(?<!\w){c}(?!\w)", text)), ""),
        "remote": True if where == "remote" else False if where == "on_site" else None,
        "mode": where,
        "type": _first(_TYPES, text),
        "level": _first(_LEVELS, name) or _first(_LEVELS[:1], text),
        "pay": amount,
        "pay_text": words,
        "tags": skills(text, lines),
        "contacts": contacts(text),
        "expires_at": None,
        "text": text,
    }
    signs = sum(bool(draft[k]) for k in ("company", "pay", "tags", "contacts", "place", "type"))
    likely = bool(_HIRING.search(text)) or (
        any(word in name.lower() for word in _ROLE) and signs >= 1
    )
    return draft, likely
