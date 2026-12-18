import re
from dataclasses import dataclass
from typing import Any

import httpx


class PaymentError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class PaymentRequest:
    authority: str
    redirect_url: str


@dataclass(frozen=True, slots=True)
class PaymentVerification:
    ok: bool
    reference_id: str | None
    card_mask: str | None
    code: int
    message: str


def _reply(res: httpx.Response) -> tuple[int, dict[str, Any]]:
    try:
        body = res.json()
    except ValueError as exc:
        raise PaymentError("invalid payment response") from exc
    if not isinstance(body, dict):
        raise PaymentError("invalid payment response")
    data = body.get("data") or body.get("errors")
    if not isinstance(data, dict):
        raise PaymentError("missing payment result")
    try:
        code = int(str(data["code"]))
    except (KeyError, ValueError) as exc:
        raise PaymentError("invalid payment result") from exc
    if not res.is_success or not body.get("data"):
        raise PaymentError(f"gateway rejected the request ({res.status_code}, {code})")
    return code, data


class Zarinpal:
    def __init__(self, http: httpx.AsyncClient, merchant_id: str, *, sandbox: bool) -> None:
        self._http = http
        self._merchant = merchant_id
        host = "sandbox.zarinpal.com" if sandbox else "payment.zarinpal.com"
        self.origin = f"https://{host}"
        self._api = f"https://{host}/pg/v4/payment"
        self._start = f"https://{host}/pg/StartPay"

    def pay_url(self, authority: str) -> str:
        return f"{self._start}/{authority}"

    async def request(
        self,
        *,
        amount_irr: int,
        description: str,
        callback_url: str,
        email: str | None,
        mobile: str | None,
    ) -> PaymentRequest:
        metadata = {k: v for k, v in (("email", email), ("mobile", mobile)) if v}
        try:
            res = await self._http.post(
                f"{self._api}/request.json",
                json={
                    "merchant_id": self._merchant,
                    "amount": amount_irr,
                    "currency": "IRR",
                    "description": description,
                    "callback_url": callback_url,
                    "metadata": metadata,
                },
                timeout=20,
            )
        except httpx.HTTPError as exc:
            raise PaymentError(f"gateway unreachable: {exc}") from exc
        code, data = _reply(res)
        authority = data.get("authority")
        if (
            code != 100
            or not isinstance(authority, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", authority)
        ):
            raise PaymentError(f"invalid payment authority ({code})")
        return PaymentRequest(authority, f"{self._start}/{authority}")

    async def verify(self, *, amount_irr: int, authority: str) -> PaymentVerification:
        try:
            res = await self._http.post(
                f"{self._api}/verify.json",
                json={"merchant_id": self._merchant, "amount": amount_irr, "authority": authority},
                timeout=20,
            )
        except httpx.HTTPError as exc:
            raise PaymentError(f"gateway unreachable: {exc}") from exc
        code, data = _reply(res)
        reference = str(data.get("ref_id") or "")
        if code in (100, 101) and not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", reference):
            raise PaymentError("successful verification is missing its reference")
        masked = data.get("card_pan")
        return PaymentVerification(
            ok=code in (100, 101),
            reference_id=reference or None,
            card_mask=masked
            if isinstance(masked, str) and "*" in masked and len(masked) <= 40
            else None,
            code=code,
            message=str(data.get("message") or "")[:200],
        )
