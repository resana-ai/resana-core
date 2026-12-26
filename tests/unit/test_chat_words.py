"""What may stand in a messenger: a short line without numbers that belong to a person."""

import pytest

from resana_core.i18n import Translator
from resana_core.services import person_chats


@pytest.mark.parametrize(
    ("said", "hidden"),
    [
        ("Call 0912 345 6789 about the role", "345"),
        ("تماس با ۰۹۱۲۳۴۵۶۷۸۹ برای مصاحبه", "۰۹۱۲"),
        ("Offer of 80,000,000 for Sara", "80"),
        ("پیشنهاد ۸۰ میلیون تومان برای سارا", "۸۰"),
        ("Offer: $4500 a month", "4500"),
        ("Offer: 4500 USD a month", "4500"),
        ("Write to sara.ahmadi@example.com today", "sara.ahmadi"),
        ("شبا ۱۲۳۴ ۵۶۷۸ ۹۰۱۲ ۳۴۵۶", "۵۶۷۸"),
    ],
)
def test_numbers_and_addresses_are_left_out(said: str, hidden: str) -> None:
    assert hidden not in person_chats.safe(said)


@pytest.mark.parametrize(
    "said",
    [
        "Interview on 2026-12-24 at 14:30",
        "۳ آگهی تازه برای «طراح محصول»",
        "مصاحبه ۱۴۰۵/۱۰/۰۳ ساعت ۱۴:۳۰",
    ],
)
def test_dates_and_counts_stay(said: str) -> None:
    assert person_chats.safe(said) == said


def test_a_line_is_short_and_a_private_notice_says_only_its_kind() -> None:
    t = Translator("en")
    assert len(person_chats.safe("word " * 200)) <= person_chats.LINE
    assert (
        person_chats.words(t, "mention", "Leila mentioned you") == "Mentions: Leila mentioned you"
    )
    assert (
        person_chats.words(t, "approval_requested", "Health note", private=True)
        == "Approval requests"
    )
    assert "secret" not in person_chats.words(t, "made_up", "secret")
