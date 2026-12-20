"""Short, reviewable coaching notes derived exclusively from verified aggregates.

The model ranks choices. Local text keeps units, time windows and names consistent
even when the selected model has little Persian training data.
"""

from dataclasses import dataclass
from typing import Any

from resana_core.agents import guidance, readouts
from resana_core.i18n import Translator

_MODES = {
    "actions": (
        "Choose practical checks for the next 30 minutes.",
        "For the next 30 minutes",
        "برای ۳۰ دقیقهٔ آینده",
    ),
    "risks": (
        "Choose the two most consequential sources of uncertainty to check.",
        "Check these risks first",
        "ابتدا این ریسک‌ها را بررسی کنید",
    ),
    "handover": (
        "Choose what the person taking over most needs to verify.",
        "For the next person reviewing this",
        "برای کسی که بررسی را ادامه می‌دهد",
    ),
}


def heading(locale: str, mode: str) -> str:
    return _MODES[mode][2 if locale == "fa" else 1]


def instruction(mode: str) -> str:
    return _MODES[mode][0]


@dataclass(frozen=True)
class Brief:
    locale: str
    mode: str
    subject: str
    metrics: dict[str, int]
    notes: list[str]
    choices: dict[str, tuple[str, str]]

    def instruction(self) -> str:
        return (
            self.subject
            + " "
            + _MODES[self.mode][0]
            + " Use only the supplied measurements. Missing values are unknown. "
            "Return two distinct action keys in priority order using sort_priorities. "
            "A person will review the suggestions."
        )

    def render(self, picked: list[str]) -> str:
        pos = int(self.locale == "fa")
        num = Translator(self.locale).num
        return "\n".join(
            [
                *self.notes,
                heading(self.locale, self.mode),
                *(f"{num(idx)}. {self.choices[key][pos]}" for idx, key in enumerate(picked, 1)),
            ]
        )


def _valid(value: Any) -> bool:
    return type(value) is int and 0 <= value <= 10**15


def _counts(row: dict[str, Any], names: str) -> dict[str, int]:
    return {key: row[key] for key in names.split() if _valid(row.get(key))}


def _channels(locale: str, mode: str, rows: list[dict[str, Any]]) -> Brief | None:
    jobs, referrals, pools = rows
    if not all(_valid(row.get("returned")) for row in rows):
        return None
    fa = locale == "fa"
    num = Translator(locale).num
    m = {
        "jobs": jobs["returned"],
        "referable_jobs": referrals["returned"],
        "pools": pools["returned"],
    }
    if m["jobs"]:
        m.update(_counts(jobs, "headcount hired_count"))
    if (
        m["referable_jobs"]
        and _valid(referrals.get("with_personal_link"))
        and referrals["with_personal_link"] <= m["referable_jobs"]
    ):
        m.update(_counts(referrals, "with_personal_link"))
    if m["pools"]:
        m.update(_counts(pools, "members"))

    def line(product: str, title: str, values: list[tuple[str, str, str, str]]) -> str:
        summary = ("، " if fa else ", ").join(
            f"{num(m[k])} {persian if fa else singular if m[k] == 1 else plural}"
            for k, persian, singular, plural in values
            if k in m
        )
        return (title if fa else product) + " · " + summary

    notes = [
        line(
            "Kadr",
            "کادر",
            [
                ("jobs", "موقعیت", "job listing", "job listings"),
                ("headcount", "نیروی درخواستی", "position requested", "positions requested"),
                ("hired_count", "جذب‌شده", "hire", "hires"),
            ],
        ),
        line(
            "Moaref",
            "معرف",
            [
                (
                    "referable_jobs",
                    "موقعیت برای معرفی",
                    "opening for referrals",
                    "openings for referrals",
                ),
                (
                    "with_personal_link",
                    "موقعیت با پیوند شخصی",
                    "with a personal link",
                    "with personal links",
                ),
            ],
        ),
        line(
            "Ahanroba",
            "آهنربا",
            [
                ("pools", "گروه", "talent pool", "talent pools"),
                ("members", "عضویت", "membership", "memberships"),
            ],
        ),
        "این فهرست‌ها ممکن است هم‌پوشانی داشته باشند. اعداد را با هم جمع نکنید."
        if fa
        else "These lists may overlap. Keep their totals separate.",
    ]
    choices = {
        "demand": (
            "Confirm the remaining positions with the hiring lead before sourcing.",
            "با مسئول جذب بررسی کنید که هنوز برای کدام موقعیت‌ها نیرو لازم است.",
        ),
        "eligibility": (
            "Match role IDs to check which jobs qualify for referrals.",
            "شناسهٔ موقعیت‌ها را تطبیق دهید و ببینید برای کدام‌یک می‌توان نیرو معرفی کرد.",
        ),
        "pool_scope": (
            "Check membership criteria and duplicates before shortlisting anyone.",
            "پیش از انتخاب افراد، معیارهای عضویت و موارد تکراری را بررسی کنید.",
        ),
    }
    if "with_personal_link" in m and m["with_personal_link"] < m["referable_jobs"]:
        choices["missing_links"] = (
            "Check access on referral openings without a personal link before sharing.",
            "پیش از اشتراک‌گذاری، دسترسی موقعیت‌های بدون پیوند شخصی را بررسی کنید.",
        )
    return Brief(locale, mode, "Review recruiting channels. Lists may overlap.", m, notes, choices)


def _saved(locale: str, mode: str, rows: list[dict[str, Any]]) -> Brief | None:
    saved, tracked = rows
    if not all(_valid(row.get("returned")) for row in rows):
        return None
    fa = locale == "fa"
    num = Translator(locale).num
    m = {
        "saved": saved["returned"],
        "tracked": tracked["returned"],
        **_counts(saved, "open closed"),
        **_counts(tracked, "with_next_action interview"),
    }
    if (
        m.get("open", 0) + m.get("closed", 0) > m["saved"]
        or max(m.get("with_next_action", 0), m.get("interview", 0)) > m["tracked"]
    ):
        return None
    notes = [
        (
            f"جریان · {num(m['saved'])} آگهی ذخیره‌شده و {num(m['tracked'])} درخواست در فهرست پیگیری."
            if fa
            else f"Jaryan · Saved jobs {num(m['saved'])} · Tracked applications {num(m['tracked'])}"
        ),
    ]
    details = [
        ("open", "Open listings", "آگهی باز"),
        ("closed", "Closed listings", "آگهی بسته"),
        ("with_next_action", "With a next step scheduled", "درخواست با زمان پیگیری"),
        ("interview", "At interview stage", "درخواست در مرحلهٔ مصاحبه"),
    ]
    for section in [details[:2], details[2:]]:
        detail = " · ".join(
            f"{num(m[k])} {persian}" if fa else f"{english} {num(m[k])}"
            for k, english, persian in section
            if k in m
        )
        if detail:
            notes.append(detail)
    choices = {
        "shortlist": (
            "Check the closing date and requirements before preparing an application.",
            "پیش از آماده‌کردن درخواست، مهلت و شرایط آگهی را بررسی کنید.",
        ),
        "follow_up": (
            "Review active applications and choose a follow-up date where one is missing.",
            "درخواست‌های فعال را مرور کنید و برای موارد بدون موعد، زمان پیگیری تعیین کنید.",
        ),
        "status": (
            "Compare the application stages with the latest replies from employers.",
            "مرحلهٔ هر درخواست را با آخرین پاسخ کارفرما تطبیق دهید.",
        ),
    }
    if m.get("closed"):
        choices["closed"] = (
            "Check for an existing application before archiving any closed listing.",
            "پیش از بایگانی آگهی بسته، بررسی کنید که قبلاً برای آن درخواست فرستاده‌اید یا نه.",
        )
    if m.get("interview"):
        choices["prepare"] = (
            "Check each interview invitation for the time zone, meeting link and preparation.",
            "منطقهٔ زمانی، پیوند جلسه و موارد لازم برای مصاحبه را در دعوت‌نامه بررسی کنید.",
        )
    if not m["saved"] and not m["tracked"]:
        choices = {
            "search": (
                "Pick a role and location to begin a search.",
                "برای جست‌وجو نقش و شهر دلخواه را انتخاب کنید.",
            ),
            "save": (
                "Check the deadline before saving a suitable job.",
                "پیش از ذخیرهٔ آگهی مناسب، مهلت آن را بررسی کنید.",
            ),
            "track": (
                "Add a past application if you already sent one.",
                "اگر پیش‌تر درخواستی فرستاده‌اید، آن را برای پیگیری اضافه کنید.",
            ),
        }
    return Brief(
        locale, mode, "Review a job seeker's saved jobs and application tracker.", m, notes, choices
    )


_CURRENCY = {"IRR": "ریال", "IRT": "تومان", "USD": "دلار آمریکا"}
_PERIOD = {"monthly": "ماهانه", "annual": "سالانه", "hourly": "ساعتی"}
_PAY = {"net": "خالص", "gross": "ناخالص"}
_BASIS = {"real": "به قیمت ثابت", "nominal": "اسمی"}


def salary_units(locale: str, salary: dict[str, Any]) -> tuple[list[str], list[str]] | None:
    """Display and comparison units from the same short list of recognised values."""
    fa = locale == "fa"
    currency = salary.get("currency")
    period = salary.get("pay_period")
    if not isinstance(currency, str) or currency not in _CURRENCY:
        return None
    if not isinstance(period, str) or period not in _PERIOD:
        return None
    units = [_CURRENCY[currency] if fa else currency, _PERIOD[period] if fa else period]
    qualifiers = [currency, period]
    for field, names in [("pay", _PAY), ("basis", _BASIS)]:
        key = salary.get(field)
        if isinstance(key, str) and key in names:
            units.append(names[key] if fa else key)
            qualifiers.append(key)
    return units, qualifiers


def _salary(locale: str, mode: str, rows: list[dict[str, Any]]) -> Brief | None:
    salary = rows[0]
    fa = locale == "fa"
    num = Translator(locale).num
    labels = salary_units(locale, salary)
    if labels is None:
        return None
    units, qualifiers = labels
    band = salary.get("median_range")
    if isinstance(band, dict):
        m = _counts(band, "min max")
        if len(m) != 2 or m["min"] > m["max"]:
            return None
        amount = (
            f"بازهٔ میانه از {num(m['min'])} تا {num(m['max'])}"
            if fa
            else f"Median range {num(m['min'])} to {num(m['max'])}"
        )
    elif _valid(salary.get("p50")):
        m = {"median": salary["p50"]}
        amount = f"میانهٔ پرداخت {num(m['median'])}" if fa else f"Median pay {num(m['median'])}"
    else:
        return None
    notes = [
        " · ".join(["شفاف" if fa else "Shafaf", amount, *units]),
        "عدد میانه به‌تنهایی مبلغ پیشنهادی برای یک نفر را تعیین نمی‌کند."
        if fa
        else "A market median alone cannot determine an individual offer.",
    ]
    choices = {
        "scope": (
            "Match the role, seniority and city to the benchmark group.",
            "نقش، سطح تجربه و شهر را با گروه مرجع مقایسه کنید.",
        ),
        "period": (
            "Check currency, pay period and deductions before comparing amounts.",
            "پیش از مقایسهٔ مبلغ‌ها، واحد پول، دورهٔ پرداخت و کسورات را بررسی کنید.",
        ),
        "sample": (
            "Check the survey date and sample size before using this estimate.",
            "پیش از استفاده از این برآورد، تاریخ نظرسنجی و اندازهٔ نمونه را بررسی کنید.",
        ),
        "benefits": (
            "Separate base pay from bonuses and benefits in the comparison.",
            "در مقایسه، حقوق پایه را از پاداش و مزایا جدا کنید.",
        ),
    }
    return Brief(
        locale,
        mode,
        "Review a salary benchmark in " + ", ".join(qualifiers) + ".",
        m,
        notes,
        choices,
    )


_TOPICS = {
    "channel_review": (
        ["kadr.list_jobs", "moaref.list_referable_jobs", "ahanroba.list_pools"],
        _channels,
    ),
    "jaryan_saved": (["jaryan.list_saved_jobs", "jaryan.list_tracked_applications"], _saved),
    "shafaf_salary": (["shafaf.get_salary_benchmark"], _salary),
}


def prepare(play: str, locale: str, mode: str, facts: list[dict[str, Any]]) -> Brief | None:
    if locale not in ("en", "fa") or mode not in _MODES:
        return None
    sources = readouts.WORKFLOWS.get(play)
    if sources:
        tools = [
            "shafaf.get_salary_benchmark" if code == "pay" else readouts.SOURCES[code].tool
            for code in sources
        ]
    elif play in _TOPICS:
        tools = _TOPICS[play][0]
    else:
        return None
    if [row.get("tool") for row in facts] != tools:
        return None
    rows = []
    for entry in facts:
        data = entry.get("result")
        if not isinstance(data, dict) or any(k in data for k in ("cut", "error", "truncated")):
            return None
        rows.append(data)
    result: Brief | None
    if sources:
        report = readouts.Readout()
        for code, row in zip(sources, rows, strict=True):
            if code == "pay":
                salary = _salary(locale, mode, [row])
                if salary is None:
                    return None
                report.metrics.update({"pay_" + k: v for k, v in salary.metrics.items()})
                report.notes.extend(salary.notes)
                report.choices.update({"pay_" + k: v for k, v in salary.choices.items()})
            elif not report.add(code, row, locale):
                return None
        subject = (guidance.TOPICS | guidance.TALENT_TOPICS)[play]
        result = Brief(locale, mode, subject, report.metrics, report.notes, report.choices)
    else:
        result = _TOPICS[play][1](locale, mode, rows)
    if result and any(row.get("more_pages") is True for row in rows):
        result.notes.append(
            "فقط صفحهٔ فعلی بررسی شده است."
            if locale == "fa"
            else "Only the current page is included."
        )
    return result
