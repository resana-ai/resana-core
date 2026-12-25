"""Private receipt reads with installed clients over real Core auth and PostgreSQL."""

import secrets
from datetime import UTC, datetime

import pytest
from harness import Core, new_org, service, sign_up

from resana_core.kit.ids import new_id
from resana_core.models import Payment

pytestmark = pytest.mark.integration


async def test_only_originating_installed_service_can_reconcile_a_checkout(core: Core) -> None:
    owner = await sign_up(core, "Receipt holder")
    org = await new_org(core, owner, f"Receipts {secrets.token_hex(3)}")
    elsewhere = await new_org(core, owner, f"Elsewhere {secrets.token_hex(3)}")
    client = "tajrobe-api"
    headers = await service(core, client, org)
    subject = (await core.rt.keys.verify(await core.service_token(client), audience="resana"))[
        "sub"
    ]
    pid, subscription, foreign = new_id("pay"), new_id("pay"), new_id("pay")
    async with core.rt.sessionmaker() as session, session.begin():
        for key in (pid, subscription, foreign):
            session.add(
                Payment(
                    id=key,
                    org_id=org,
                    product="tajrobe",
                    period="month" if key == subscription else "once",
                    item="tajrobe.booking",
                    amount_irr=650000,
                    gateway="test",
                    status="pending",
                    created_by="another-client" if key == foreign else subject,
                    authority=secrets.token_hex(12),
                    card_mask="must never leave",
                )
            )
    path = "/platform/v1/checkout-sessions/"
    url = path + pid
    assert (await core.http.get(url)).status_code == 401
    assert (await core.http.get(url, headers=owner.auth(org))).status_code == 403
    assert (await core.http.get(url, headers=await service(core, client))).status_code == 400
    for outside in (await service(core, client, elsewhere), await service(core, "fori-api", org)):
        assert (await core.http.get(url, headers=outside)).status_code == 404
    for wrong in (new_id("pay"), subscription, foreign):
        assert (await core.http.get(path + wrong, headers=headers)).status_code == 404
    pending = await core.http.get(url, headers=headers)
    assert pending.status_code == 200
    assert "no-store" in pending.headers["cache-control"]
    assert pending.json() == {
        "payment_id": pid,
        "org_id": org,
        "product": "tajrobe",
        "item": "tajrobe.booking",
        "amount_irr": 650000,
        "status": "pending",
        "verified_at": None,
    }
    async with core.rt.sessionmaker() as session, session.begin():
        payment = await session.get_one(Payment, pid)
        payment.status = "paid"
        payment.verified_at = datetime.now(UTC)
    receipt = (await core.http.get(url, headers=headers)).json()
    assert receipt["status"] == "paid"
    assert receipt["verified_at"]
    assert set(receipt) == set(pending.json())
    removed = await core.http.delete(
        f"/platform/v1/orgs/{org}/products/tajrobe", headers=owner.auth(org)
    )
    assert removed.is_success
    assert (await core.http.get(url, headers=headers)).status_code == 403
