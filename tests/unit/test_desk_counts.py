"""Localized counts on the organization overview and Hiring page."""

from types import SimpleNamespace

import pytest

from resana_core.i18n import Translator
from resana_core.templating import web_env


@pytest.mark.parametrize(
    ("key", "number", "english", "persian"),
    [
        ("members", 1, "1 member", "۱ عضو"),
        ("members", 2011, "2,011 members", "۲٬۰۱۱ عضو"),
        ("applications", 0, "0 applications", "۰ درخواست"),
        ("applications", 1, "1 application", "۱ درخواست"),
        ("applications", 2, "2 applications", "۲ درخواست"),
        ("open_roles", 0, "0 open roles", "۰ موقعیت باز"),
        ("open_roles", 1, "1 open role", "۱ موقعیت باز"),
        ("help", 1, "1 person is waiting for help", "۱ نفر منتظر راهنمایی است"),
        ("help", 3, "3 people are waiting for help", "۳ نفر منتظر راهنمایی هستند"),
    ],
)
def test_overview_count_labels(key: str, number: int, english: str, persian: str) -> None:
    for lang, expected in (("en", english), ("fa", persian)):
        t = Translator(lang)
        assert t.count(f"desk.counts.{key}", number) == expected


@pytest.mark.parametrize(
    ("lang", "count", "days", "jobs_label", "age_label"),
    [
        ("en", 0, 0, "0 jobs", ""),
        ("en", 1, 1, "1 job", "1 day at this stage"),
        ("en", 2, 0, "2 jobs", "0 days at this stage"),
        ("en", 1, 2, "1 job", "2 days at this stage"),
        ("fa", 0, 0, "۰ فرصت شغلی", ""),
        ("fa", 1, 1, "۱ فرصت شغلی", "۱ روز در این مرحله"),
        ("fa", 2, 3, "۲ فرصت شغلی", "۳ روز در این مرحله"),
    ],
)
def test_hiring_counts(
    lang: str,
    count: int,
    days: int,
    jobs_label: str,
    age_label: str,
) -> None:
    t = Translator(lang)
    jobs = [
        {"id": str(i), "title": "Designer", "status": "published", "review_plan": {}}
        for i in range(count)
    ]
    person = {"name": "Alex", "emails": [], "phones": []}
    application = {"id": "a", "applicant": person, "status": "submitted"}
    html = web_env.get_template("orgs/jobs.html").render(
        t=t,
        lang=lang,
        dir=t.dir,
        path="/orgs/studio/jobs",
        org=SimpleNamespace(id="studio", name="Studio", verified_at=True, settings={}),
        user={"id": "owner", "name": "Sam"},
        role="owner",
        form={},
        jobs=jobs,
        current=jobs[0] if jobs else None,
        applicants=[(application, None)] if jobs else [],
        invitations={},
        age={"a": days},
    )
    assert f"Studio · {jobs_label}</div>" in html
    if jobs:
        assert f"{age_label}</small>" in html
