import pytest

from resana_core.agents.clarification import scheduling_key


@pytest.mark.parametrize(
    "message",
    [
        "Book an interview with Nima",
        "Which mentoring sessions do I have?",
        "Book a mentoring session with Nima tomorrow at noon",
        "Book a session\n\n--- file: invite.md\n\nارسل",
        "Don't book a meeting",
        "Cancel a mentoring session",
        "یک جلسه با سارا برایم بگیر",
        "یک جلسهٔ منتوری برای سه‌شنبه بگیر",
        "جلسه را لغو کن",
        "book",
    ],
)
def test_specific_or_unrelated_requests_stay_in_normal_routing(message: str) -> None:
    assert scheduling_key(message) is None


@pytest.mark.parametrize(
    "message",
    [
        "Please schedule an interview.",
        "Can you set up my interview?",
        "Book an interview for me",
        "لطفاً یک مصاحبه برای من هماهنگ کن.",
        "مصاحبه رو تنظیم کنید",
        "يه وقت مصاحبه برام بگير",
    ],
)
def test_recruiter_needs_to_choose_the_interview(message: str) -> None:
    assert scheduling_key(message) == "agents.interview_details"


@pytest.mark.parametrize(
    "message",
    [
        "Cancel my interview",
        "Book an interview on Thursday",
        "Schedule an interview for my team",
        "Please help me prepare for an interview",
        "مصاحبه را برای هفته بعد هماهنگ کن",
        "آماده‌ام کن برای مصاحبه",
        "Book an interview\n\n--- file: interview.pdf\n",
    ],
)
def test_other_interview_tasks_keep_the_original_request(message: str) -> None:
    assert scheduling_key(message) is None


@pytest.mark.parametrize(
    ("message", "detail"),
    [
        ("Find me a good job.", "job_search"),
        ("Please help me find work", "job_search"),
        ("یک کار خوب برایم جور کن.", "job_search"),
        ("لطفاً یه شغل برام پیدا کن", "job_search"),
        ("Help with my learning plan", "learning"),
        ("مسیرم را درست کن.", "learning"),
        ("برنامه یادگیری من را تنظیم کنید", "learning"),
        ("Phone the employer and negotiate my salary.", "employer_call"),
        ("Please call my recruiter", "employer_call"),
        ("به کارفرما زنگ بزن", "employer_call"),
        ("Pay for a Coursera course with my card and enrol me.", "course_purchase"),
        ("Buy the course for me", "course_purchase"),
        ("دوره را برای من بخر", "course_purchase"),
    ],
)
def test_private_first_turn_asks_before_searching(message: str, detail: str) -> None:
    from resana_core.agents.clarification import first_question

    assert first_question("resana.talent_copilot", message) == f"agents.{detail}_details"
    assert first_question("resana.hire_copilot", message) is None


@pytest.mark.parametrize(
    "message",
    [
        "Don't phone the recruiter",
        "Help me draft a call to the employer",
        "What do I say in a call with a recruiter?",
        "Find me remote Python jobs",
        "my job alerts",
        "پیدا کردن کار در تهران",
        "یک کار در رشت جور کن",
        "کارهای من را نشان بده",
        "دوره را نخر",
        "Introduce me to a free course",
        "Do I need to pay for a course?",
        "Find a job\n\n--- file: data ---",
        "My work",
        "Update my learning plan for Python",
        "Check my learning plan",
        "فقط برنامه مسیرم را نشان بده",
        "Plan the work",
        "what is a good job?",
    ],
)
def test_specific_personal_requests_still_reach_the_assistant(message: str) -> None:
    from resana_core.agents.clarification import first_question

    assert first_question("resana.talent_copilot", message) is None
