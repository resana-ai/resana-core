"""Exercise scheduled agent times and messaging windows with real calendar transitions."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from resana_core.errors import ProblemError
from resana_core.services import notify, outreach, schedule, sendwindow

TEHRAN = "Asia/Tehran"
NEW_YORK = "America/New_York"


@pytest.mark.parametrize("value", ["۰۸:۳۰", "٠٨:٣٠", "0۸:3۰", "08:30"])
def test_agent_and_digest_times_use_one_clock(value: str) -> None:
    plan = schedule.clean({"days": ["sat"], "at": value})
    assert plan == {"days": ["sat"], "at": "08:30"}
    now = datetime(2027, 1, 1, 23, 50, tzinfo=UTC)
    assert schedule.next_after(plan, now, TEHRAN) == datetime(2027, 1, 2, 5, tzinfo=UTC)


def test_a_trailing_line_break_cannot_be_stored_as_a_clock() -> None:
    with pytest.raises(ProblemError):
        schedule.clean({"days": ["wed"], "at": "09:00\n"})


def test_localized_quiet_hours_do_not_send_an_overnight_notice_early() -> None:
    current = datetime(2027, 1, 1, 20, 5, tzinfo=UTC)
    end = notify.quiet_until(current, "۲۲:۰۰-٠٨:٣٠", TEHRAN)
    assert end == datetime(2027, 1, 2, 5, tzinfo=UTC)
    assert notify.quiet_until(end, "۲۲:۰۰-٠٨:٣٠", TEHRAN) is None


@pytest.mark.parametrize("hour", [5, 6])
def test_clock_repetition_never_moves_an_upcoming_notice_into_the_past(hour: int) -> None:
    # Both instants show 01:15 on the New York clock.
    current = datetime(2026, 11, 1, hour, 15, tzinfo=UTC)
    expected = current.replace(minute=30)
    assert notify.quiet_until(current, "21:00-01:30", NEW_YORK) == expected
    window = sendwindow.from_payload({"hours": "01:30-11:00"}, NEW_YORK, frozenset())
    opens = window.next_open(current)
    assert opens.astimezone(UTC) == expected
    assert window.is_open(opens)
    assert opens.tzinfo == ZoneInfo(NEW_YORK)


@pytest.mark.parametrize("closed", [True, 6, [True], [4, 7], list(range(7)), ""])
def test_a_delivery_window_has_a_real_open_day(closed: object) -> None:
    with pytest.raises(ProblemError):
        sendwindow.validate({"closed_weekdays": closed}, TEHRAN)


def test_explicit_weekend_overrides_the_default_friday_closure() -> None:
    rules = sendwindow.validate({"closed_weekdays": [5, 6]}, TEHRAN)
    window = sendwindow.from_payload(rules, TEHRAN, frozenset())
    assert window.is_open(datetime(2027, 1, 1, 12, tzinfo=UTC))
    assert not window.is_open(datetime(2027, 1, 2, 12, tzinfo=UTC))


def test_delays_follow_the_selected_order_after_reordering_steps() -> None:
    steps = [
        {"channel": "email", "body": "Reminder", "order": 7},
        {"channel": "email", "body": "Invitation", "order": 1},
        {"channel": "email", "body": "Correction", "order": "8", "delay_days": 0},
    ]
    result = outreach._steps({"steps": steps}, default_delay=3)
    assert [(s["order"], s["delay_days"]) for s in result] == [(1, 0), (7, 3), (8, 0)]
    assert "delay_days" not in steps[1]


@pytest.mark.parametrize(
    "changes",
    [
        {"order": 1},
        {"order": "1"},
        {"order": True},
        {"order": 2.1},
        {"order": -1},
        {"order": 2**32},
        {"delay_days": "tomorrow"},
        {"delay_days": -1},
        {"delay_days": False},
        {"delay_days": 2**32},
        {"channel": ["email"]},
        {"body": {"unexpected": "shape"}},
    ],
)
def test_invalid_steps_are_rejected_before_any_message_is_queued(
    changes: dict[str, object],
) -> None:
    first = {"channel": "email", "body": "Hello", "order": 1}
    second = {"channel": "email", "body": "Follow-up", "order": 2, **changes}
    with pytest.raises(ProblemError):
        outreach._steps({"steps": [first, second]}, default_delay=3)
