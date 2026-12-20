"""Measured notes for fixed, read-only product workflows.

Only declared integer fields enter the ranking request. Product records, links,
applicant names and arbitrary response keys are never used to construct an option.
"""

from dataclasses import dataclass, field
from typing import Any

from resana_core.i18n import Translator

type Text = tuple[str, str]
type Measure = tuple[str, str, str]
type Action = tuple[str, str, str]


@dataclass(frozen=True)
class Source:
    tool: str
    caption: Text
    fields: tuple[Measure, ...]
    actions: tuple[Action, ...]
    qualification: Text | None = None


SOURCES = {
    "roles": Source(
        "kadr.list_jobs",
        ("Kadr", "کادر"),
        (
            ("returned", "Listings", "آگهی"),
            ("headcount", "Requested positions", "ظرفیت درخواستی"),
            ("hired_count", "Hires", "استخدام"),
            ("total", "Applications", "درخواست"),
            ("new", "New", "تازه"),
            ("needs_review", "Awaiting review", "در انتظار بررسی"),
        ),
        (
            (
                "queue",
                "Open the review queue and assign a reviewer to the oldest waiting application.",
                "صف بررسی را باز کنید و برای قدیمی‌ترین درخواست منتظر، بررسی‌کننده تعیین کنید.",
            ),
            (
                "capacity",
                "Check each role’s approved headcount against hires before reposting.",
                "پیش از انتشار دوباره، ظرفیت مصوب هر نقش را با شمار استخدام‌ها مقایسه کنید.",
            ),
            (
                "intake",
                "Check the public application link for each role with no recent submissions.",
                "پیوند درخواست موقعیت‌هایی را که به‌تازگی ورودی نداشته‌اند آزمایش کنید.",
            ),
        ),
        (
            "A vacancy and a pending application are different measures.",
            "ظرفیت جذب و تعداد درخواست‌های در انتظار بررسی دو شاخص جدا هستند.",
        ),
    ),
    "projects": Source(
        "niroo.list_hires",
        ("Niroo", "نیرو"),
        (
            ("returned", "Hiring projects", "پروژهٔ جذب"),
            ("headcount", "Requested positions", "ظرفیت درخواستی"),
            ("hired_count", "Hires", "استخدام"),
            ("candidates_count", "Candidates", "متقاضی"),
            ("completed_count", "Completed", "تکمیل‌شده"),
            ("pending_approvals", "Pending approvals", "تأیید معطل"),
            ("shortlists_ready", "Ready shortlists", "فهرست کوتاه آماده"),
        ),
        (
            (
                "approvals",
                "Review outstanding approvals with the project lead before scheduling interviews.",
                "پیش از زمان‌بندی مصاحبه، تأییدهای معطل را با مسئول پروژه مرور کنید.",
            ),
            (
                "coverage",
                "Compare staffing needs with filled positions for each project.",
                "نیاز هر پروژه را با جایگاه‌های پرشده در همان پروژه مقایسه کنید.",
            ),
            (
                "shortlist",
                "Check shortlist readiness and identify who can review the next group.",
                "آمادگی فهرست کوتاه را بررسی و مسئول بررسی گروه بعد را مشخص کنید.",
            ),
        ),
    ),
    "funnel": Source(
        "niroo.get_hire_summary",
        ("Hiring funnel", "مسیر جذب"),
        (
            ("views", "Views", "بازدید"),
            ("starts", "Started", "شروع"),
            ("completions", "Completed", "تکمیل"),
            ("shortlisted", "Shortlisted", "فهرست کوتاه"),
            ("interviews", "Interviews", "مصاحبه"),
            ("hired", "Hired", "استخدام"),
        ),
        (
            (
                "completion",
                "Try the application on a phone and check whether the final step confirms submission.",
                "فرم را روی تلفن آزمایش و پیام تأیید ثبت در گام آخر را بررسی کنید.",
            ),
            (
                "window",
                "Confirm the reporting window before comparing views with completed applications.",
                "پیش از مقایسهٔ بازدید و درخواست تکمیل‌شده، بازهٔ گزارش را بررسی کنید.",
            ),
            (
                "handoff",
                "Check which shortlisted applications are waiting for an interview owner.",
                "مشخص کنید کدام درخواست‌های فهرست کوتاه منتظر تعیین مسئول مصاحبه‌اند.",
            ),
        ),
    ),
    "branches": Source(
        "fori.list_branches",
        ("Fori", "فوری"),
        (("returned", "Branches listed", "شعبهٔ فهرست‌شده"),),
        (
            (
                "roster",
                "Compare the branch directory with the operating roster.",
                "فهرست شعبه‌ها را با فهرست شعبه‌های فعال تطبیق دهید.",
            ),
            (
                "shifts",
                "Confirm each branch’s unfilled shifts with its shift lead.",
                "شیفت‌های خالی هر شعبه را با سرپرست همان شعبه بررسی کنید.",
            ),
            (
                "contact",
                "Check who can confirm interview times for each branch.",
                "مشخص کنید چه کسی می‌تواند زمان مصاحبهٔ هر شعبه را تأیید کند.",
            ),
        ),
        (
            "This directory does not measure staffing levels.",
            "تعداد کارکنان از روی فهرست شعبه‌ها مشخص نمی‌شود.",
        ),
    ),
    "branch": Source(
        "fori.get_branch_funnel",
        ("Branch funnel", "مسیر جذب شعبه"),
        (
            ("views", "Views", "بازدید"),
            ("apply_started", "Started forms", "شروع فرم"),
            ("applied", "Applications", "درخواست"),
            ("eligible", "Eligible", "واجد شرایط"),
            ("booked", "Booked", "رزرو"),
            ("attended", "Attended", "حضور"),
            ("offered", "Offers", "پیشنهاد"),
            ("accepted", "Accepted", "پذیرش"),
            ("started", "Started work", "شروع کار"),
        ),
        (
            (
                "attendance",
                "Match bookings and attendance within the same shift before following up.",
                "پیش از پیگیری، رزرو و حضور را برای یک شیفت یکسان تطبیق دهید.",
            ),
            (
                "offers",
                "Check the start date and responsible manager for each accepted offer.",
                "تاریخ شروع و مسئول هر پیشنهاد پذیرفته‌شده را بررسی کنید.",
            ),
            (
                "entry",
                "Test the branch’s application link and its list of interview times.",
                "پیوند درخواست شعبه و فهرست زمان‌های مصاحبه را آزمایش کنید.",
            ),
        ),
    ),
    "pools": Source(
        "ahanroba.list_pools",
        ("Ahanroba", "آهنربا"),
        (("returned", "Pools", "گروه"), ("members", "Memberships", "عضویت")),
        (
            (
                "overlap",
                "Compare pool membership before counting distinct candidates.",
                "پیش از شمارش افراد، عضویت‌های مشترک بین گروه‌ها را بررسی کنید.",
            ),
            (
                "consent",
                "Check source permissions, consent and prior opt-outs before preparing outreach.",
                "پیش از آماده‌سازی پیام، مجوز منبع، رضایت و انصراف‌های قبلی را بررسی کنید.",
            ),
            (
                "fit",
                "Match each pool’s inclusion criteria with one active job description.",
                "معیارهای ورود به هر گروه را با شرح یک موقعیت فعال تطبیق دهید.",
            ),
        ),
        ("One person can have several memberships.", "یک نفر ممکن است عضو چند گروه باشد."),
    ),
    "referrals": Source(
        "moaref.list_referable_jobs",
        ("Moaref", "معرف"),
        (
            ("returned", "Eligible jobs", "موقعیت قابل معرفی"),
            ("with_personal_link", "With a personal link", "دارای پیوند شخصی"),
        ),
        (
            (
                "eligibility",
                "Verify who may refer someone under each role’s current terms.",
                "برای هر نقش بررسی کنید طبق شرایط فعلی چه کسی مجاز به معرفی است.",
            ),
            (
                "link",
                "Preview each referral link and confirm the correct role opens.",
                "پیش‌نمایش هر پیوند معرفی را باز کنید و موقعیت مقصد را بررسی کنید.",
            ),
            (
                "privacy",
                "Check the candidate consent step before requesting contact details.",
                "پیش از درخواست اطلاعات تماس، گام رضایت متقاضی را بررسی کنید.",
            ),
        ),
    ),
    "template": Source(
        "pazira.draft_onboarding_plan",
        ("Onboarding preview", "پیش‌نمایش ورود"),
        (("count", "Template tasks", "کار در الگو"), ("required_count", "Required", "الزامی")),
        (
            (
                "assignee",
                "Confirm each required task has a named owner and due date.",
                "برای هر کار الزامی، مسئول و مهلت را بررسی کنید.",
            ),
            (
                "documents",
                "Remove document requests that do not apply to this role.",
                "درخواست مدارک نامرتبط با نقش را برای حذف مشخص کنید.",
            ),
            (
                "sequence",
                "Check that equipment and account setup precede the first activity that needs them.",
                "بررسی کنید آماده‌سازی تجهیزات و حساب‌ها پیش از نخستین کار وابسته انجام شود.",
            ),
        ),
        ("This preview assigned no tasks.", "در این پیش‌نمایش کاری واگذار نشد."),
    ),
    "starts": Source(
        "pazira.get_onboarding_status",
        ("Pazira", "پذیرا"),
        (
            ("returned", "Onboarding records", "پروندهٔ ورود"),
            ("tasks.total", "Tasks", "کار"),
            ("tasks.done", "Completed tasks", "کار انجام‌شده"),
            ("tasks.overdue", "Overdue", "کار عقب‌افتاده"),
            ("documents.required", "Required documents", "مدرک لازم"),
            ("documents.accepted", "Accepted documents", "مدرک پذیرفته‌شده"),
            ("documents.missing", "Missing documents", "مدرک ناقص"),
        ),
        (
            (
                "delays",
                "Identify which overdue tasks could block the first day and confirm their owners.",
                "مشخص کنید کدام کار عقب‌افتاده مانع روز اول می‌شود و مسئول آن کیست.",
            ),
            (
                "documents",
                "Check the document list before asking anyone to resubmit.",
                "پیش از درخواست ارسال دوباره، فهرست مدارک را بررسی کنید.",
            ),
            (
                "access",
                "Verify who can resolve access issues before the new hire arrives.",
                "پیش از ورود همکار تازه، مسئول رسیدگی به مشکلات دسترسی را مشخص کنید.",
            ),
        ),
    ),
    "week": Source(
        "pazira.get_first_week_plan",
        ("First week", "هفتهٔ اول"),
        (("returned", "Agenda items", "برنامه"), ("online", "Online", "آنلاین")),
        (
            (
                "agenda",
                "Check whether the first-week agenda is visible to the new hire.",
                "بررسی کنید همکار تازه می‌تواند برنامهٔ هفتهٔ اول را ببیند.",
            ),
            (
                "host",
                "Confirm the host, meeting link or room for each agenda item.",
                "میزبان، پیوند جلسه یا اتاق هر برنامه را بررسی کنید.",
            ),
        ),
    ),
    "calendar": Source(
        "vaght.list_bookings",
        ("Vaght", "وقت"),
        (
            ("returned", "Bookings", "رزرو"),
            ("confirmed", "Confirmed", "تأییدشده"),
            ("pending", "Pending", "در انتظار"),
            ("cancelled", "Cancelled", "لغوشده"),
            ("completed", "Completed", "انجام‌شده"),
        ),
        (
            (
                "confirm",
                "Check which bookings still need the host’s confirmation.",
                "بررسی کنید کدام رزروها هنوز تأیید میزبان را می‌خواهند.",
            ),
            (
                "details",
                "Compare the time zone and meeting link in each invitation with the calendar.",
                "منطقهٔ زمانی و پیوند هر دعوت را با تقویم تطبیق دهید.",
            ),
            (
                "changes",
                "Check whether a cancelled slot needs a new invitation before reopening it.",
                "پیش از باز کردن زمان لغوشده، نیاز به دعوت دوباره را بررسی کنید.",
            ),
        ),
        (
            "The booking list does not establish free time.",
            "زمان آزاد از روی فهرست رزروها مشخص نمی‌شود.",
        ),
    ),
    "kits": Source(
        "sohbat.list_interviews",
        ("Sohbat", "صحبت"),
        (
            ("returned", "Interview kits", "مجموعهٔ مصاحبه"),
            ("min_duration_min", "Shortest duration in minutes", "کمترین مدت به دقیقه"),
            ("max_duration_min", "Longest duration in minutes", "بیشترین مدت به دقیقه"),
        ),
        (
            (
                "timing",
                "Compare the kit duration with the actual slot and leave time for questions.",
                "مدت مجموعه را با زمان جلسه بسنجید و برای پرسش‌های متقاضی وقت بگذارید.",
            ),
            (
                "rubric",
                "Confirm that interviewers use the same role criteria and scoring anchors.",
                "یکسان بودن معیارهای نقش و راهنمای امتیازدهی مصاحبه‌کننده‌ها را بررسی کنید.",
            ),
            (
                "access",
                "Check interviewer access to the selected kit before the session.",
                "پیش از جلسه دسترسی مصاحبه‌کننده به مجموعه را بررسی کنید.",
            ),
        ),
        (
            "A kit is a template. Scheduled sessions are tracked separately.",
            "هر مجموعه یک الگو است. زمان جلسه جداگانه ثبت می‌شود.",
        ),
    ),
    "tests": Source(
        "tavan.list_assessments",
        ("Tavan", "توان"),
        (
            ("returned", "Assessments", "ارزیابی"),
            ("min_max_minutes", "Lowest time limit in minutes", "کمترین سقف زمان به دقیقه"),
            ("max_max_minutes", "Highest time limit in minutes", "بیشترین سقف زمان به دقیقه"),
        ),
        (
            (
                "workload",
                "Compare assessment time limits with the full candidate schedule.",
                "سقف زمانی ارزیابی‌ها را با کل برنامهٔ متقاضی مقایسه کنید.",
            ),
            (
                "accessibility",
                "Confirm how to request timing accommodations before an invitation goes out.",
                "پیش از دعوت، روش درخواست زمان متناسب با نیاز فرد را بررسی کنید.",
            ),
            (
                "review",
                "Check who reviews the results and by when.",
                "مسئول بررسی نتیجه‌ها و مهلت بررسی را مشخص کنید.",
            ),
        ),
    ),
    "checks": Source(
        "tik.list_verification_packages",
        ("Tik", "تیک"),
        (
            ("returned", "Available packages", "بستهٔ موجود"),
            ("min_sla_days", "Shortest target in days", "کوتاه‌ترین زمان هدف به روز"),
            ("max_sla_days", "Longest target in days", "بلندترین زمان هدف به روز"),
        ),
        (
            (
                "permission",
                "Confirm the person’s consent and the permitted purpose before any order.",
                "پیش از هر سفارش، رضایت فرد و هدف مجاز بررسی را تأیید کنید.",
            ),
            (
                "deadline",
                "Compare the stated turnaround with the hiring deadline. Confirm any exceptions.",
                "زمان اعلام‌شده را با مهلت استخدام بسنجید و استثناها را بررسی کنید.",
            ),
            (
                "minimum",
                "Identify the checks essential to the role and exclude unrelated requests.",
                "نیازهای ضروری نقش را مشخص و درخواست‌های نامرتبط را کنار بگذارید.",
            ),
        ),
        ("This review placed no verification order.", "در این مرور سفارشی ثبت نشد."),
    ),
    "vacancies": Source(
        "jaryan.search_jobs",
        ("Jaryan", "جریان"),
        (("returned", "Search results", "نتیجهٔ جست‌وجو"),),
        (
            (
                "close",
                "Check the closing dates of roles that match your requirements.",
                "مهلت موقعیت‌هایی را که با نیازهای شما هم‌خوان هستند بررسی کنید.",
            ),
            (
                "criteria",
                "Compare the required skills, location and working hours with your preferences.",
                "مهارت‌های لازم، محل و ساعت کار را با ترجیحات خود بسنجید.",
            ),
        ),
        (
            "The search covers the returned page only.",
            "جست‌وجو فقط همین صفحه از نتایج را پوشش می‌دهد.",
        ),
    ),
    "documents": Source(
        "vitrin.list_resumes",
        ("Vitrin", "ویترین"),
        (
            ("returned", "Résumés", "رزومه"),
            ("master", "Master copies", "نسخهٔ اصلی"),
            ("variant", "Tailored copies", "نسخهٔ اختصاصی"),
            ("never_analysed", "Without analysis", "بدون تحلیل"),
        ),
        (
            (
                "summary",
                "Compare the opening paragraph of the chosen résumé with the role.",
                "خلاصهٔ ابتدای رزومهٔ انتخابی را با نقش بسنجید.",
            ),
            (
                "claims",
                "Confirm every claim against your work history before sharing a tailored copy.",
                "پیش از اشتراک نسخهٔ اختصاصی، هر ادعا را با سابقهٔ کاری خود تطبیق دهید.",
            ),
            (
                "analysis",
                "Check which version still needs a document review.",
                "بررسی کنید کدام نسخه هنوز به بازبینی متن نیاز دارد.",
            ),
        ),
        (
            "Feedback concerns the document. It cannot determine suitability for a role.",
            "بازخورد به متن رزومه مربوط است و برای تعیین شایستگی فرد کافی نیست.",
        ),
    ),
    "applications": Source(
        "jooya.list_jooya_applications",
        ("Jooya applications", "درخواست‌های جویا"),
        (
            ("returned", "Applications", "درخواست"),
            ("awaiting_user", "Awaiting you", "منتظر شما"),
            ("failed", "Failed", "ناموفق"),
            ("veto_window", "Within cancellation window", "در مهلت لغو"),
            ("draft", "Drafts", "پیش‌نویس"),
            ("queued", "Queued", "در صف"),
            ("submitted", "Submitted", "ثبت‌شده"),
        ),
        (
            (
                "review",
                "Open applications awaiting your decision and review the exact text and attachment.",
                "درخواست‌های منتظر تصمیم خود را باز و متن و پیوست را دقیق بررسی کنید.",
            ),
            (
                "reconcile",
                "Check the destination receipt for each failed application before considering a retry.",
                "پیش از تلاش دوباره برای هر درخواست ناموفق، رسید مقصد را بررسی کنید.",
            ),
            (
                "deadline",
                "Check which applications still have a cancellation window.",
                "بررسی کنید مهلت لغو کدام درخواست‌ها هنوز تمام نشده است.",
            ),
        ),
    ),
    "opportunities": Source(
        "jooya.list_jooya_opportunities",
        ("Jooya opportunities", "فرصت‌های جویا"),
        (
            ("returned", "Opportunities", "فرصت"),
            ("interview", "At interview", "مرحلهٔ مصاحبه"),
            ("saved", "Saved", "ذخیره‌شده"),
            ("preparing", "In preparation", "در حال آماده‌سازی"),
        ),
        (
            (
                "duplicate",
                "Compare saved opportunities with prior submissions to prevent duplicates.",
                "فرصت‌های ذخیره‌شده را با سوابق ارسال تطبیق دهید تا درخواست تکراری ثبت نشود.",
            ),
        ),
    ),
    "cases": Source(
        "separ.list_my_cases",
        ("Separ", "سپر"),
        (
            ("returned", "Cases", "پرونده"),
            ("reviewed", "Completed reviews", "بررسی تکمیل‌شده"),
            ("offer", "Offers", "پیشنهاد"),
            ("contract", "Contracts", "قرارداد"),
        ),
        (
            (
                "due",
                "Open each incomplete review and confirm the response deadline.",
                "پرونده‌های با بررسی ناتمام را باز و مهلت پاسخ را بررسی کنید.",
            ),
            (
                "terms",
                "List unclear obligations and ask for written clarification before deciding.",
                "تعهدهای مبهم را فهرست کنید و پیش از تصمیم توضیح کتبی بخواهید.",
            ),
            (
                "version",
                "Compare the version reviewed with the document awaiting a response.",
                "نسخهٔ بررسی‌شده را با سند منتظر پاسخ مقایسه کنید.",
            ),
        ),
        (
            "This checklist cannot replace professional advice.",
            "این فهرست جای مشاورهٔ تخصصی را نمی‌گیرد.",
        ),
    ),
    "learning": Source(
        "masir.get_next_steps",
        ("Masir", "مسیر"),
        (
            ("open_tasks", "Open tasks", "کار باز"),
            ("tasks_this_week", "Tasks this week", "کار این هفته"),
            (
                "open_est_minutes",
                "Estimated minutes for open tasks",
                "زمان تخمینی کارهای باز به دقیقه",
            ),
        ),
        (
            (
                "time",
                "Compare remaining learning time with your free time this week.",
                "زمان لازم برای یادگیری را با وقت آزاد خود در این هفته مقایسه کنید.",
            ),
            (
                "practice",
                "Choose a small exercise and define what a finished attempt should demonstrate.",
                "یک تمرین کوتاه انتخاب و نتیجهٔ قابل مشاهدهٔ آن را مشخص کنید.",
            ),
            (
                "sequence",
                "Check prerequisites before choosing which learning task to start.",
                "پیش از انتخاب کار بعدی، پیش‌نیازهای یادگیری را مرور کنید.",
            ),
        ),
    ),
    "mentors": Source(
        "tajrobe.find_mentors",
        ("Tajrobe", "تجربه"),
        (
            ("returned", "Mentors shown", "منتور در فهرست"),
            ("with_open_time", "With a listed time", "دارای زمان اعلام‌شده"),
        ),
        (
            (
                "question",
                "Bring one blocked exercise and a concrete question to a mentor.",
                "یک تمرین حل‌نشده و یک پرسش مشخص برای گفت‌وگو با منتور انتخاب کنید.",
            ),
            (
                "availability",
                "Verify availability and time zone before planning a mentoring session.",
                "پیش از برنامه‌ریزی جلسه، زمان آزاد و منطقهٔ زمانی منتور را بررسی کنید.",
            ),
        ),
    ),
    "sessions": Source(
        "tajrobe.list_my_sessions",
        ("Tajrobe", "تجربه"),
        (
            ("returned", "Sessions", "جلسه"),
            ("upcoming", "Upcoming confirmed sessions", "جلسهٔ آیندهٔ تأییدشده"),
        ),
        (
            (
                "access",
                "Review the meeting link and time zone for your next confirmed session.",
                "پیوند و منطقهٔ زمانی جلسهٔ تأییدشدهٔ بعدی را بررسی کنید.",
            ),
            (
                "question",
                "Write down one decision you want the session to help with.",
                "یک تصمیم را که برای آن از جلسه کمک می‌خواهید یادداشت کنید.",
            ),
            (
                "materials",
                "Select a short work sample and remove confidential details before sharing.",
                "نمونه‌کار کوتاهی انتخاب و پیش از اشتراک، جزئیات محرمانهٔ آن را حذف کنید.",
            ),
        ),
    ),
}

WORKFLOWS = {
    "kadr_roles": ("roles",),
    "niroo_hires": ("projects",),
    "niroo_hire": ("funnel",),
    "fori_branch": ("branch",),
    "fori_branches": ("branches",),
    "ahanroba_pools": ("pools",),
    "moaref_roles": ("referrals",),
    "onboarding_preview": ("template",),
    "first_week": ("starts", "week"),
    "vaght_calendar": ("calendar",),
    "sohbat_interviews": ("kits",),
    "tavan_library": ("tests",),
    "tik_packages": ("checks",),
    "interview_kit": ("calendar", "kits", "tests"),
    "staffing": ("branches", "projects"),
    "offer_checks": ("pay", "checks"),
    "job_search": ("vacancies", "documents", "applications"),
    "offer_review": ("cases", "pay"),
    "career_plan": ("learning", "mentors"),
    "jooya_applications": ("applications", "opportunities"),
    "vitrin_resumes": ("documents",),
    "separ_cases": ("cases",),
    "masir_next": ("learning",),
    "tajrobe_sessions": ("sessions",),
}

# Only these subset counts have the same unit as their parent.
_SUBSETS = {
    "roles": {"needs_review": "total", "new": "total"},
    "projects": {"shortlists_ready": "returned"},
    "referrals": {"with_personal_link": "returned"},
    "template": {"required_count": "count"},
    "starts": {
        "tasks.done": "tasks.total",
        "tasks.overdue": "tasks.total",
        "documents.accepted": "documents.required",
        "documents.missing": "documents.required",
    },
    "week": {"online": "returned"},
    "calendar": dict.fromkeys(("confirmed", "pending", "cancelled", "completed"), "returned"),
    "documents": dict.fromkeys(("master", "variant", "never_analysed"), "returned"),
    "applications": dict.fromkeys(
        ("awaiting_user", "failed", "veto_window", "draft", "queued", "submitted"), "returned"
    ),
    "opportunities": dict.fromkeys(("interview", "saved", "preparing"), "returned"),
    "learning": {"open_tasks": "tasks_this_week"},
    "cases": dict.fromkeys(("offer", "contract", "reviewed"), "returned"),
    "mentors": {"with_open_time": "returned"},
    "sessions": {"upcoming": "returned"},
}


def _number(data: dict[str, Any], path: str) -> int | None:
    part: Any = data
    for key in path.split("."):
        if not isinstance(part, dict):
            return None
        part = part.get(key)
    if type(part) is int and 0 <= part <= 10**15:
        return part
    return None


def valid_fields(code: str, data: dict[str, Any]) -> dict[str, int]:
    source = SOURCES[code]
    counts = {
        key: value for key, _, _ in source.fields if (value := _number(data, key)) is not None
    }
    anchor = source.fields[0][0]
    if anchor not in counts:
        return {}
    if anchor == "returned" and not counts["returned"]:
        return {"returned": 0}
    for subset, total in _SUBSETS.get(code, {}).items():
        if subset in counts and total in counts and counts[subset] > counts[total]:
            del counts[subset]
    for key, _, _ in source.fields:
        if key.startswith("min_"):
            upper = "max_" + key[4:]
            if key in counts and upper in counts and counts[key] > counts[upper]:
                del counts[key], counts[upper]
    return counts


@dataclass
class Readout:
    metrics: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    choices: dict[str, Text] = field(default_factory=dict)

    def add(self, code: str, data: dict[str, Any], locale: str) -> bool:
        source = SOURCES[code]
        counts = valid_fields(code, data)
        if not counts:
            return False
        num = Translator(locale).num
        fa = locale == "fa"
        parts = [source.caption[int(fa)]]
        for key, en, persian in source.fields:
            if key not in counts:
                continue
            value = counts[key]
            self.metrics[f"{code}_{key.replace('.', '_')}"] = value
            parts.append(f"{persian} {num(value)}" if fa else f"{en} {num(value)}")
        if code == "week" and type(data.get("published")) is bool:
            self.metrics["week_published"] = int(data["published"])
            if data["published"]:
                parts.append("منتشر شده" if fa else "Published")
            else:
                parts.append("منتشر نشده" if fa else "Unpublished")
        self.notes.append(" · ".join(parts))
        if source.qualification:
            self.notes.append(source.qualification[int(fa)])
        self.choices.update(
            {f"{code}_{name}": (en, persian) for name, en, persian in source.actions}
        )
        return True
