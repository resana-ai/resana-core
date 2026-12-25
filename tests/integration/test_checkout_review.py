"""Real billing transaction with an isolated HTTP transport at the merchant boundary."""

import json
import secrets

import httpx
import pytest
from harness import Core, new_org, sign_up
from sqlalchemy import func, select

from resana_core.errors import ProblemError
from resana_core.models import OutboxEvent
from resana_core.providers.payments import PaymentError, Zarinpal
from resana_core.services import billing


async def test_purchase_and_callback_replay(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    account = await sign_up(core, "Finance team")
    org = await new_org(core, account, "Subscriptions")
    key = secrets.token_hex(18)
    requests = []

    def gateway(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(request.url.path)
        assert request.url.host == "sandbox.zarinpal.com"
        assert payload["amount"] == 1200000
        if request.url.path.endswith("/request.json"):
            assert payload["currency"] == "IRR"
            return httpx.Response(200, json={"data": {"code": 100, "authority": key}})
        assert payload["authority"] == key
        return httpx.Response(
            200, json={"data": {"code": 101, "ref_id": 981, "card_pan": "1234567890123456"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as client:
        monkeypatch.setattr(core.rt, "payments", Zarinpal(client, "trial", sandbox=True))
        async with core.rt.sessionmaker() as session:
            checkout = await billing.start_item_checkout(
                session,
                core.rt,
                org_id=org,
                product="tik",
                amount_irr=1200000,
                item="credential_check",
                return_url="https://example.test/receipt",
                created_by=account.user_id,
            )
            payment_id = checkout.id
            assert checkout.status == "pending"
            await session.commit()
        async with core.rt.sessionmaker() as session:
            with pytest.raises(ProblemError):
                await billing.finish_checkout(
                    session, core.rt, payment_id=payment_id, authority="unknown", status="OK"
                )
        for _ in range(2):
            async with core.rt.sessionmaker() as session:
                paid = await billing.finish_checkout(
                    session, core.rt, payment_id=payment_id, authority=key, status="OK"
                )
                assert paid.status == "paid"
                assert paid.reference_id == "981"
                assert paid.card_mask is None
                await session.commit()
        assert len(requests) == 2
        async with core.rt.sessionmaker() as session:
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(OutboxEvent.key == payment_id)
                )
                == 1
            )


async def test_unverified_receipts_are_not_valid_payments() -> None:
    for response in [
        httpx.Response(200, json={"data": {"code": 100}}),
        httpx.Response(200, json={"data": [], "errors": [{"code": -1}]}),
        httpx.Response(502, text="unavailable"),
        httpx.Response(500, json={"data": {"code": 100, "ref_id": 1}}),
    ]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req, res=response: res)
        ) as client:
            gateway = Zarinpal(client, "trial", sandbox=True)
            with pytest.raises(PaymentError):
                await gateway.verify(amount_irr=1200000, authority="abc")
