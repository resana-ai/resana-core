"""Member totals exclude invitations, and the overview has its own count labels."""

import pytest

from resana_core.i18n import Translator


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
