from typing import Protocol

import httpx

from resana_core.providers.mail import MailError, OutgoingMail, SmtpMailer
from resana_core.settings import Settings


class SmsError(Exception):
    def __init__(self, message: str, *, permanent: bool) -> None:
        super().__init__(message)
        self.permanent = permanent


class Receipt(str):
    """The provider's id of a text message, with what it says the message cost: Kavenegar in rials
    (https://kavenegar.com/rest.html), SMS.ir in units of the account's credit
    (https://sms.ir/rest-api)."""

    __slots__ = ("cost",)
    cost: float | None

    @classmethod
    def of(cls, ref: object, cost: object) -> Receipt:
        receipt = cls(ref or "")
        receipt.cost = float(cost) if isinstance(cost, int | float) and cost >= 0 else None
        return receipt


class SmsSender(Protocol):
    name: str

    async def send(self, to: str, text: str) -> str: ...

    async def send_code(self, to: str, code: str) -> str: ...


def _local(phone: str) -> str:
    digits = phone.removeprefix("+")
    return "0" + digits[2:] if digits.startswith("98") else digits


class KavenegarSender:
    name = "kavenegar"

    def __init__(
        self, http: httpx.AsyncClient, api_key: str, sender: str | None, template: str | None
    ) -> None:
        self._http = http
        self._base = f"https://api.kavenegar.com/v1/{api_key}"
        self._sender = sender
        self._template = template

    async def _call(self, path: str, data: dict[str, str]) -> str:
        try:
            res = await self._http.post(f"{self._base}/{path}", data=data, timeout=15)
        except httpx.HTTPError as exc:
            raise SmsError(str(exc), permanent=False) from exc
        body = (
            res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
        )
        status = int(body.get("return", {}).get("status", res.status_code))
        if status != 200:
            message = str(body.get("return", {}).get("message", res.text[:200]))
            raise SmsError(message, permanent=status in (400, 411, 412, 414, 417, 418, 424))
        entries = body.get("entries") or [{}]
        return Receipt.of(entries[0].get("messageid"), entries[0].get("cost"))

    async def send(self, to: str, text: str) -> str:
        data = {"receptor": _local(to), "message": text}
        if self._sender:
            data["sender"] = self._sender
        return await self._call("sms/send.json", data)

    async def send_code(self, to: str, code: str) -> str:
        if self._template:
            return await self._call(
                "verify/lookup.json",
                {"receptor": _local(to), "token": code, "template": self._template},
            )
        return await self.send(to, code)

    async def credit(self) -> str:
        """What is left in the account, in rials."""
        try:
            res = await self._http.get(f"{self._base}/account/info.json", timeout=15)
            entries = res.json().get("entries")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise SmsError("Kavenegar did not answer", permanent=False) from exc
        if res.status_code != 200 or not isinstance(entries, dict):
            raise SmsError(f"Kavenegar answered {res.status_code}", permanent=True)
        return f"{entries.get('remaincredit')} rial"


class SmsIrSender:
    name = "smsir"

    def __init__(
        self, http: httpx.AsyncClient, api_key: str, sender: str | None, template: str | None
    ) -> None:
        self._http = http
        self._headers = {"x-api-key": api_key, "Accept": "application/json"}
        self._sender = sender
        self._template = template

    async def _post(self, path: str, payload: dict[str, object]) -> str:
        try:
            res = await self._http.post(
                f"https://api.sms.ir/v1/{path}", json=payload, headers=self._headers, timeout=15
            )
        except httpx.HTTPError as exc:
            raise SmsError(str(exc), permanent=False) from exc
        body = res.json() if res.content else {}
        if res.status_code != 200 or int(body.get("status", 0)) != 1:
            raise SmsError(
                str(body.get("message", res.text[:200])),
                permanent=res.status_code in (400, 401, 403),
            )
        data = body.get("data") or {}
        ids = data.get("messageIds")
        if isinstance(ids, list) and ids and not ids[0]:  # accepted, but nothing is sent
            why = (
                "the number is on SMS.ir's block list" if ids[0] == 0 else "the number is not valid"
            )
            raise SmsError(why, permanent=True)
        return Receipt.of(data.get("messageId") or data.get("packId"), data.get("cost"))

    async def send(self, to: str, text: str) -> str:
        return await self._post(
            "send/bulk",
            {"lineNumber": self._sender, "messageText": text, "mobiles": [_local(to)]},
        )

    async def send_code(self, to: str, code: str) -> str:
        if self._template:
            return await self._post(
                "send/verify",
                {
                    "mobile": _local(to),
                    "templateId": int(self._template),
                    "parameters": [{"name": "CODE", "value": code}],
                },
            )
        return await self.send(to, code)

    async def credit(self) -> str:
        """What is left in the account, in SMS.ir's own units."""
        try:
            res = await self._http.get(
                "https://api.sms.ir/v1/credit", headers=self._headers, timeout=15
            )
            body = res.json()
            left = body.get("data") if body.get("status") == 1 else None
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            raise SmsError("SMS.ir did not answer", permanent=False) from exc
        if left is None:
            raise SmsError(f"SMS.ir answered {res.status_code}", permanent=True)
        return f"{left} credit"


class SmtpGatewaySender:
    """An email-to-SMS gateway: each SMS is a plain-text mail to ``<E.164 digits>@<domain>``.

    Operators whose SMS provider accepts mail use it in production; on a developer machine the
    configured SMTP is Mailpit and tests read the text through Mailpit's API.
    """

    name = "smtp"

    def __init__(self, mailer: SmtpMailer, domain: str, subject: str) -> None:
        self._mailer = mailer
        self._domain = domain
        self._subject = subject

    def address(self, phone: str) -> str:
        digits = "".join(ch for ch in phone if ch.isdigit())
        return f"{digits}@{self._domain}"

    async def send(self, to: str, text: str) -> str:
        if not self._mailer.configured:
            raise SmsError("the SMS gateway needs CORE_SMTP_HOST", permanent=False)
        try:
            return await self._mailer.send(
                OutgoingMail(to=self.address(to), subject=self._subject, text=text)
            )
        except MailError as exc:
            raise SmsError(str(exc), permanent=exc.permanent) from exc

    async def send_code(self, to: str, code: str) -> str:
        return await self.send(to, code)


def build_sms(
    settings: Settings, http: httpx.AsyncClient, mailer: SmtpMailer | None = None
) -> SmsSender | None:
    if settings.sms_provider == "smtp":
        if not settings.sms_smtp_domain:
            return None
        return SmtpGatewaySender(
            mailer or SmtpMailer(settings), settings.sms_smtp_domain, settings.sms_smtp_subject
        )
    if not settings.sms_provider or not settings.sms_api_key:
        return None
    key = settings.sms_api_key.get_secret_value()
    if settings.sms_provider == "kavenegar":
        return KavenegarSender(http, key, settings.sms_sender, settings.sms_template)
    return SmsIrSender(http, key, settings.sms_sender, settings.sms_template)
