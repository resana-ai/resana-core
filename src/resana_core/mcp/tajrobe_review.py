"""Resolve Tajrobe approval details using the product's own signed-in view."""

import unicodedata
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from resana_core.agents.policy import content_hash

if TYPE_CHECKING:
    from resana_core.mcp.gateway import Principal
    from resana_core.models import AgentToolCall, Approval

ACTIONS = frozenset({"tajrobe.ask_question", "tajrobe.book_session", "tajrobe.cancel_session"})
UNAVAILABLE = (
    "Tajrobe could not verify the mentor, offering or time for this person. Nothing was "
    "submitted. Check the current record and the required read and write permissions."
)
CHANGED = (
    "The Tajrobe booking or offering changed or could not be verified. Nothing was submitted. "
    "Check the current details and request a new approval."
)


def _label(text: str) -> str:
    # Product fields may be entered by other people. Render them only as bounded
    # text, without direction overrides, line breaks or injected closing quotes.
    clean = "".join(
        ch for ch in text if not unicodedata.category(ch).startswith("C") or ch == "\u200c"
    )
    value = " ".join(clean.split()).translate(str.maketrans("«»“”·", "()()-"))
    if not value:
        raise ValueError("empty display label")
    return f"\u2068{value}\u2069"


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["ask_question", "book_session", "cancel_session"]
    target: UUID
    user_id: str
    org_id: str
    mentor_id: UUID
    mentor: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=150)
    price_toman: int = Field(ge=0)
    start: AwareDatetime | None = None
    minutes: int | None = Field(default=None, gt=0)
    code: str | None = Field(default=None, max_length=16)
    role: Literal["mentor", "mentee"] | None = None
    refund_toman: int | None = Field(default=None, ge=0)
    unpaid: bool = False

    def fingerprint(self, payload: dict[str, Any]) -> str:
        return content_hash({"details": self.model_dump(mode="json"), "payload": payload})

    def summary(self) -> dict[str, str]:
        person, title = _label(self.mentor), _label(self.title)
        price = self.price_toman
        en_cost = f"{price:,} toman" if price else "Free"
        fa_cost = f"{price:,} تومان" if price else "رایگان"
        if self.action == "ask_question":
            en = f"Send question to “{person}” · “{title}” · {en_cost}"
            fa = f"ارسال پرسش برای «{person}» · «{title}» · {fa_cost}"
        else:
            if self.start is None or self.minutes is None:
                raise ValueError("missing session time")
            when = self.start.astimezone(ZoneInfo("Asia/Tehran"))
            en = f"“{title}” · “{person}” · {when:%Y-%m-%d %H:%M} Tehran · {self.minutes} min · {en_cost}"
            fa = f"«{title}» · «{person}» · \u2066{when:%Y-%m-%d %H:%M}\u2069 تهران · {self.minutes} دقیقه · {fa_cost}"
            if self.action == "cancel_session":
                if not self.code or not self.role:
                    raise ValueError("missing booking")
                code = _label(self.code)
                en = f"Cancel {code} · {en}"
                fa = f"لغو جلسهٔ {code} · {fa}"
                if self.unpaid:
                    en += " · Awaiting payment"
                    fa += " · در انتظار پرداخت"
                elif self.refund_toman is not None:
                    en += f" · Estimated refund to mentee {self.refund_toman:,} toman"
                    fa += f" · برآورد بازگشت وجه به کارجو {self.refund_toman:,} تومان"
                if self.role == "mentor" and not self.unpaid:
                    en += " · Counts as a mentor cancellation"
                    fa += " · به‌عنوان لغو از طرف مربی ثبت می‌شود"
                return {"en": en, "fa": fa}
            en, fa = "Book session · " + en, "رزرو جلسه · " + fa
        if price:
            en += " · You complete payment separately"
            fa += " · پرداخت را جداگانه انجام می‌دهید"
        return {"en": en, "fa": fa}


def matches(
    review: Review | None,
    approved: Approval | None,
    call: AgentToolCall,
    principal: Principal,
    name: str,
    payload: dict[str, Any],
) -> bool:
    """Neither a retry nor an edit can transfer approval to different terms."""
    return bool(
        review
        and approved
        and approved.status == "approved"
        and approved.edited_payload is None
        and approved.tool_call_id == call.id
        and approved.id == call.approval_id
        and approved.action == call.tool == name
        and approved.agent == principal.agent
        and approved.org_id == call.org_id == principal.org_id == review.org_id
        and approved.on_behalf_of == principal.user_id == review.user_id
        and approved.run_id == principal.run_id
        and approved.subject_only
        and approved.summary_i18n == review.summary()
        and approved.payload == payload
        and (call.result or {}).get("review") == review.fingerprint(payload)
    )


class SlotUnavailableError(Exception):
    """The registered API confirmed that the requested slot is unavailable."""


async def resolve(
    client: httpx.AsyncClient,
    *,
    api_url: str | None,
    mcp_url: str,
    token: str,
    user_id: str,
    org_id: str,
    action: str,
    args: dict[str, Any],
) -> Review | None:
    """Use only the registered Tajrobe origin, never a URL supplied by a tool."""
    if action not in ACTIONS or not api_url or not token or not user_id or not org_id:
        return None
    base = api_url.rstrip("/")
    try:
        url = httpx.URL(base)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or mcp_url.rstrip("/") != base + "/mcp"
        ):
            return None
        key = "session_id" if action == "tajrobe.cancel_session" else "offering_id"
        target = UUID(str(args[key]))
        body = {"action": action.split(".")[1], "target": str(target)}
        if action == "tajrobe.book_session":
            start = datetime.fromisoformat(str(args["start"]))
            if start.tzinfo is None:
                return None
            body["start"] = start.isoformat()
        response = await client.post(
            f"{base}/v1/agent/review",
            headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org_id},
            json=body,
            follow_redirects=False,
            timeout=5.0,
        )
        if len(response.content) > 8192:
            return None
        if response.status_code == 409 and action == "tajrobe.book_session":
            problem = response.json()
            if isinstance(problem, dict) and problem.get("code") == "slot_unavailable":
                raise SlotUnavailableError
        if response.status_code != 200:
            return None
        record = Review.model_validate_json(response.content)
        if (
            record.user_id != user_id
            or record.org_id != org_id
            or record.action != body["action"]
            or record.target != target
            or ("start" in body and record.start != start)
        ):
            return None
        record.summary()  # Validate all fields needed to present this operation.
    except KeyError, ValueError, TypeError, httpx.HTTPError, httpx.InvalidURL:
        return None
    return record
