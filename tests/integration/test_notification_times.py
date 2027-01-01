"""A person's notification schedule can be corrected without losing their other choices."""

from zoneinfo import ZoneInfo

import pytest
from harness import Core, _csrf, sign_up

from resana_core.models import NotificationPreference, User
from resana_core.services import notices

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
PAGE = "/account/notifications"


def _choices(html: str) -> dict[str, str]:
    return {
        "csrf": _csrf(html),
        "mode_automation": "digest",
        "mode_mention": "now",
        "digest": "weekly",
        "digest_at": "۰۹:١٥",
        "quiet_from": "۲۲:۰۰",
        "quiet_to": "٠٧:۱۵",
        "quiet_channel": "sms",
        "quiet_always": "approval_requested",
    }


def _check_draft(html: str) -> None:
    assert html.count('id="settings-error"') == 1
    assert 'role="alert"' in html
    for name, chosen in (
        ("mode_automation", "digest"),
        ("mode_mention", "now"),
        ("digest", "weekly"),
    ):
        options = html.split(f'name="{name}"', 1)[1].split("</select>", 1)[0]
        assert f'value="{chosen}" selected' in options
    assert 'name="quiet_channel" value="sms" checked' in html
    assert 'name="quiet_channel" value="email" checked' not in html
    assert 'name="quiet_always" value="approval_requested" checked' in html


@pytest.mark.parametrize("locale", ["en", "fa"])
async def test_blank_digest_clock_keeps_saved_schedule_until_retry(core: Core, locale: str) -> None:
    owner = await sign_up(core, "Summary Reader")
    path = f"{PAGE}?lang={locale}"
    form = _choices((await owner.browser.get(path)).text)
    original = form | {"digest": "daily", "digest_at": "12:45", "quiet_from": "", "quiet_to": ""}
    saved = await owner.browser.post(path, data=original)
    assert saved.status_code == 303
    bad = await owner.browser.post(path, data=form | {"digest_at": ""})
    assert bad.status_code == 422
    _check_draft(bad.text)
    assert 'name="quiet_from" value="22:00"' in bad.text
    assert 'name="quiet_to" value="07:15"' in bad.text
    assert 'name="digest_at" value="" aria-invalid="true"' in bad.text
    assert 'aria-describedby="settings-error" autofocus' in bad.text
    if locale == "fa":
        assert "برای خلاصهٔ ایمیلی یک ساعت انتخاب کنید." in bad.text
    else:
        assert "Choose a time for the email summary." in bad.text
    async with core.rt.sessionmaker() as session:
        before = await session.get_one(NotificationPreference, owner.user_id)
        assert (before.digest, before.digest_at) == ("daily", "12:45")
        assert not before.quiet_hours

    corrected = await owner.browser.post(path, data=_choices(bad.text))
    assert corrected.status_code == 303
    assert corrected.headers["location"] == f"{PAGE}?saved=1#email-settings"
    async with core.rt.sessionmaker() as session:
        after = await session.get_one(NotificationPreference, owner.user_id)
        assert (after.digest, after.digest_at) == ("weekly", "09:15")
        assert after.next_digest_at is not None
        user = await session.get_one(User, owner.user_id)
        local = after.next_digest_at.astimezone(ZoneInfo(user.timezone))
        assert (local.weekday(), local.hour, local.minute) == (5, 9, 15)
        assert notices.view(after)["quiet_hours"] == {
            "from": "22:00",
            "to": "07:15",
            "channels": ["sms"],
            "always": ["approval_requested"],
        }


@pytest.mark.parametrize(
    ("locale", "start", "end", "focus"),
    [
        ("en", "22:00", "", "quiet_to"),
        ("fa", "", "07:15", "quiet_from"),
        ("fa", "۲۲:۰۰", "22:00", "quiet_to"),
    ],
)
async def test_quiet_hours_require_distinct_complete_times(
    core: Core, locale: str, start: str, end: str, focus: str
) -> None:
    owner = await sign_up(core, "Quiet Reader")
    path = f"{PAGE}?lang={locale}"
    form = _choices((await owner.browser.get(path)).text)
    bad = await owner.browser.post(path, data=form | {"quiet_from": start, "quiet_to": end})
    assert bad.status_code == 422
    _check_draft(bad.text)
    assert 'name="digest_at" value="09:15"' in bad.text
    expected_start = "22:00" if start else ""
    assert f'name="quiet_from" value="{expected_start}"' in bad.text
    assert f'name="quiet_to" value="{end}"' in bad.text
    field = bad.text.split(f'name="{focus}"', 1)[1].split(">", 1)[0]
    assert 'aria-invalid="true" aria-describedby="settings-error" autofocus' in field
    if locale == "fa":
        assert "شروع و پایان ساعت سکوت را مشخص کنید؛ باید متفاوت باشند." in bad.text
    else:
        assert "Quiet hours need a start and a different end." in bad.text
    saved = await owner.browser.post(path, data=_choices(bad.text))
    assert saved.status_code == 303
    again = await owner.browser.get(path)
    assert 'id="settings-error"' not in again.text
    assert 'name="quiet_from" value="22:00"' in again.text
    assert 'name="quiet_to" value="07:15"' in again.text


@pytest.mark.usefixtures("bots")
async def test_unlinked_chat_explains_the_error_outside_the_schedule(core: Core) -> None:
    owner = await sign_up(core, "Chat Reader")
    csrf = _csrf((await owner.browser.get(PAGE)).text)
    result = await owner.browser.post("/account/chats/telegram/test?lang=en", data={"csrf": csrf})
    assert result.status_code == 409
    assert "Link this chat first." in result.text
    assert 'id="settings-error"' not in result.text
