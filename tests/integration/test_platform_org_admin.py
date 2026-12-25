"""The org pages and the staff console, ported from Kadr's platform tests: the org profile,
members and roles, invitations, billing without a payment provider, integrations, the audit log,
and staff finding orgs and people, disabling an account, holidays and plan prices."""

import re

from stack import Stack


async def test_mixed_invite_retains_only_undeliverable_addresses(stack: Stack) -> None:
    owner = stack.people["negar"]
    page = f"/orgs/{stack.org}/members"
    good = "mailbox-qa@resana.test"
    bad = "سارا@resana.test"
    reply = await stack.form(
        owner.browser,
        page,
        f"{page}/invite",
        {"email": f"{bad}، {good}", "role": "viewer"},
    )
    assert reply.status_code == 422
    assert bad in reply.text
    after = await owner.browser.get(page)
    assert good in after.text
    assert bad not in after.text
    row = next(block for block in after.text.split("</tr>") if good in block)
    revoke = re.search(rf"{page.removesuffix('/members')}/invitations/inv_[0-9A-Z]+/revoke", row)
    assert revoke
    assert (await stack.form(owner.browser, page, revoke[0], {})).status_code == 303


async def test_org_profile_members_and_integrations(stack: Stack) -> None:
    owner = stack.people["negar"]
    org = stack.org
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}",
        f"/orgs/{org}",
        {"name": "دیجی‌نو", "name_en": "DigiNow", "brand_color": "blue"},
    )
    assert res.status_code == 422
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}",
        f"/orgs/{org}",
        {
            "name": "دیجی‌نو",
            "name_en": "DigiNow",
            "brand_color": "#6D28D9",
            "about_en": "We build payment tools for small shops.",
            "website": "diginow.example",
            "city": "Tehran",
        },
    )
    assert res.status_code == 303
    page = f"/orgs/{org}"
    for bad in ("javascript:alert(1)", "//diginow.example"):
        res = await stack.form(
            owner.browser, page, page, {"name": "دیجی‌نو", "name_en": "DigiNow", "website": bad}
        )
        assert res.status_code == 422
        assert "https://example.com" in res.text  # says what to write instead
        res = await stack.form(
            owner.browser, "/orgs/new", "/orgs/new", {"name": "کارگاه نو", "website": bad}
        )
        assert res.status_code == 422
    api = await stack.as_platform_user("negar")
    refused = await api.post(
        f"/platform/v1/orgs/{org}/verification",
        json={
            "legal_name": "DigiNow",
            "national_id": "10103865438",
            "website": "data:text/html,x",
        },
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["field"] == "website"
    shown = (await owner.browser.get(page)).text
    assert 'value="https://diginow.example"' in shown
    assert "payment tools for small shops" in (await owner.browser.get(f"/orgs/{org}")).text
    sara = stack.people["sara"]
    res = await stack.form(
        sara.browser, f"/orgs/{org}", f"/orgs/{org}", {"name": "Taken over", "name_en": "X"}
    )
    assert res.status_code == 303
    assert "Taken over" not in (await owner.browser.get(f"/orgs/{org}")).text

    temp = await stack.invite(owner, org, "zohre", "Zohre Kamali", "viewer")
    res = await stack.form(
        owner.browser, f"/orgs/{org}/members", f"/orgs/{org}/members/{temp.id}/role", {"role": "x"}
    )
    assert res.status_code == 422
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}/members",
        f"/orgs/{org}/members/{temp.id}/role",
        {"role": "interviewer"},
    )
    assert res.status_code == 303
    negar = await stack.as_platform_user("negar")
    members = (await negar.get(f"/platform/v1/orgs/{org}/members")).json()
    assert next(m for m in members["items"] if m["user_id"] == temp.id)["role"] == "interviewer"
    res = await stack.form(
        owner.browser, f"/orgs/{org}/members", f"/orgs/{org}/members/{temp.id}/remove", {}
    )
    assert res.status_code == 303
    assert temp.id not in (await owner.browser.get(f"/orgs/{org}/members")).text

    pending = stack.address("pending")
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}/members",
        f"/orgs/{org}/members/invite",
        {"email": pending, "role": "viewer", "name": "Pending Person"},
    )
    assert res.status_code == 303
    page = (await owner.browser.get(f"/orgs/{org}/members")).text
    invitation = re.search(rf"/orgs/{org}/invitations/(inv_[0-9A-Z]+)/revoke", page)
    assert invitation
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}/members",
        f"/orgs/{org}/invitations/{invitation.group(1)}/revoke",
        {},
    )
    assert res.status_code == 303
    assert pending not in (await owner.browser.get(f"/orgs/{org}/members")).text

    assert (await owner.browser.get(f"/orgs/{org}/billing")).status_code == 200
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}/billing",
        f"/orgs/{org}/billing/checkout",
        {"plan_id": "kadr-team", "period": "month", "product": "kadr"},
    )
    assert res.status_code == 303
    assert "failed=payments_unavailable" in res.headers["location"]
    res = await owner.browser.get("/billing/callback/pay_missing?Authority=A1&Status=OK")
    assert res.status_code == 400

    assert (await owner.browser.get(f"/orgs/{org}/integrations")).status_code == 200
    res = await stack.form(
        owner.browser,
        f"/orgs/{org}/integrations",
        f"/orgs/{org}/integrations",
        {"provider": "carrier-pigeon", "bot_token": "123:abc", "channel": "@diginow_jobs"},
    )
    assert res.status_code == 422
    assert (await owner.browser.get(f"/orgs/{org}/verification")).status_code == 200
    audit = await owner.browser.get(f"/orgs/{org}/audit", params={"product": "core"})
    assert audit.status_code == 200
    assert "member.role_changed" in audit.text
    assert "member.removed" in audit.text


async def test_staff_console_users_holidays_and_plans(stack: Stack) -> None:
    staff = stack.people["admin"].browser
    assert (await stack.people["sara"].browser.get("/admin")).status_code in (303, 403, 404)
    assert (await staff.get("/admin")).status_code == 200
    orgs = await staff.get("/admin/orgs", params={"q": "DigiNow"})
    assert stack.org in orgs.text
    assert 'value="niroo-plus"' in orgs.text
    assert 'value="niroo-extension"' not in orgs.text
    assert 'value="niroo-project"' not in orgs.text
    assert (await staff.get("/admin/ai")).status_code == 200

    ghazal = await stack.signup("ghazal", "Ghazal Mirzaei")
    found = await staff.get("/admin/users", params={"q": ghazal.email})
    assert ghazal.id in found.text
    res = await stack.form(
        staff, "/admin/users", f"/admin/users/{ghazal.id}/toggle", {"field": "disabled"}
    )
    assert res.status_code == 303
    blocked = await ghazal.browser.get("/account")
    assert blocked.status_code == 303
    res = await stack.form(
        staff, "/admin/users", f"/admin/users/{ghazal.id}/toggle", {"field": "disabled"}
    )
    assert res.status_code == 303

    res = await stack.form(
        staff,
        "/admin/holidays",
        "/admin/holidays/overrides",
        {
            "day": "2026-12-30",
            "action": "add",
            "title_fa": "تعطیلی ویژه",
            "title_en": "Special day",
        },
    )
    assert res.status_code == 303
    page = (await staff.get("/admin/holidays", params={"year": 2026})).text
    assert "Special day" in page or "تعطیلی ویژه" in page
    rule = re.search(r"/admin/holidays/rules/(\d+)/toggle", page)
    assert rule
    for _ in range(2):
        res = await stack.form(
            staff, "/admin/holidays", f"/admin/holidays/rules/{rule.group(1)}/toggle", {}
        )
        assert res.status_code == 303
    res = await stack.form(
        staff,
        "/admin/holidays",
        "/admin/holidays/overrides",
        {"day": "not-a-day", "action": "add", "title_fa": "x"},
    )
    assert res.status_code == 303

    plans = (await staff.get("/admin/plans")).text
    assert "kadr-team" in plans
    res = await stack.form(
        staff,
        "/admin/plans",
        "/admin/plans/kadr-team",
        {"price_month_irr": "12000000", "price_year_irr": "120000000", "public": "on"},
    )
    assert res.status_code == 303
    priced = (await staff.get("/admin/plans")).text
    assert "12,000,000" in priced or "12000000" in priced
    team = priced.split('action="/admin/plans/kadr-team"', 1)[1].split("</form>")[0]
    assert 'name="limit_ai_screenings_month" value="1000"' in team
    assert 'name="price_once_irr" value="14900000"' in priced
    for invalid in (
        {"price_month_irr": "-1"},
        {"price_year_irr": str(2**63)},
        {"limit_ai_screenings_month": "-3"},
        {"limit_ai_screenings_month": "1.5"},
    ):
        refused = await stack.form(staff, "/admin/plans", "/admin/plans/kadr-team", invalid)
        assert refused.status_code == 422
    one_off = await stack.form(
        staff, "/admin/plans", "/admin/plans/niroo-project", {"price_month_irr": "10"}
    )
    assert one_off.status_code == 422
    # Leave the shared catalogue at its published price for the next customer.
    restored = await stack.form(
        staff,
        "/admin/plans",
        "/admin/plans/kadr-team",
        {"price_month_irr": "39000000", "price_year_irr": "374400000", "public": "on"},
    )
    assert restored.status_code == 303
