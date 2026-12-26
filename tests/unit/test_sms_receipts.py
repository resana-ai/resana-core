"""What an SMS provider says a text cost, and what is left, with the shapes of their own docs."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from resana_core.providers.sms import KavenegarSender, SmsError, SmsIrSender

pytestmark = pytest.mark.anyio


def _client(answer: Any, seen: list[httpx.Request] | None = None) -> httpx.AsyncClient:
    def reply(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json=answer)

    return httpx.AsyncClient(transport=httpx.MockTransport(reply))


async def test_kavenegar_tells_cost_and_credit_in_rials() -> None:
    sent = {"return": {"status": 200}, "entries": [{"messageid": 8792343, "cost": 120}]}
    receipt = await KavenegarSender(_client(sent), "k", None, None).send("+989120000000", "hi")
    assert receipt == "8792343"
    assert getattr(receipt, "cost", None) == 120
    left = {"return": {"status": 200}, "entries": {"remaincredit": 1500000}}
    seen: list[httpx.Request] = []
    assert await KavenegarSender(_client(left, seen), "k", None, None).credit() == "1500000 rial"
    assert seen[0].url.path.endswith("/account/info.json")


async def test_smsir_tells_cost_and_a_refused_number() -> None:
    def sender(answer: Any) -> SmsIrSender:
        return SmsIrSender(_client(answer), "k", "3000", None)

    body = {"status": 1, "data": {"packId": "p-1", "messageIds": [86522023], "cost": 1.0}}
    receipt = await sender(body).send("+989120000000", "hi")
    assert receipt == "p-1"
    assert getattr(receipt, "cost", None) == 1.0
    for refused in (0, None):
        answer = {"status": 1, "data": {"packId": "p-1", "messageIds": [refused], "cost": 0}}
        with pytest.raises(SmsError) as caught:
            await sender(answer).send("+989120000000", "hi")
        assert caught.value.permanent
    assert await sender({"status": 1, "data": 165.3}).credit() == "165.3 credit"
    with pytest.raises(SmsError):
        await sender({"status": 0, "message": "no"}).credit()


@pytest.mark.parametrize("make", [KavenegarSender, SmsIrSender])
async def test_no_cost_is_invented(make: Callable[..., Any]) -> None:
    plain = {
        "return": {"status": 200},
        "entries": [{"messageid": 1}],
        "status": 1,
        "data": {"packId": "p"},
    }
    receipt = await make(_client(json.loads(json.dumps(plain))), "k", None, None).send(
        "+98912", "hi"
    )
    assert getattr(receipt, "cost", 0) is None
