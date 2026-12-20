"""Keep an agent's job report bound to the person's explicit privacy choice."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from resana_core.agents.policy import content_hash

if TYPE_CHECKING:
    from resana_core.mcp.gateway import Principal
    from resana_core.models import AgentToolCall, Approval

ACTION = "jaryan.report_job"
CHANGED = "The job report changed. Review the report and its anonymity setting again."


def missing_choice(locale: str) -> str:
    if locale == "fa":
        return "گزارش با برچسب ناشناس ثبت شود؟ مقدار anonymous باید صریحاً true یا false باشد."
    return "Should this report be marked anonymous? Specify anonymous as true or false."


@dataclass(frozen=True, slots=True)
class Review:
    anonymous: bool

    def summary(self) -> dict[str, str]:
        en = "on" if self.anonymous else "off"
        fa = "روشن" if self.anonymous else "خاموش"
        return {
            "en": (
                f"Send this job report to Jaryan staff with the anonymous option {en}? "
                "Jaryan retains an account link to prevent duplicate reports. "
                "Check the description for personal details."
            ),
            "fa": (
                f"این گزارش آگهی با گزینهٔ ناشناس {fa} برای تیم جریان فرستاده شود؟ "
                "جریان برای جلوگیری از گزارش تکراری، ارتباط با حساب شما را نگه می‌دارد. "
                "اطلاعات شخصی را در توضیحات بررسی کنید."
            ),
        }

    def fingerprint(self, payload: dict[str, Any]) -> str:
        return content_hash({"anonymous": self.anonymous, "payload": payload})

    def matches(
        self,
        approved: Approval | None,
        call: AgentToolCall,
        principal: Principal,
        submitted: dict[str, Any],
        payload: dict[str, Any],
    ) -> bool:
        """A legacy default, an edited payload or a different account requires a new review."""
        return bool(
            approved
            and approved.status == "approved"
            and approved.product == "core"
            and approved.edited_payload is None
            and approved.tool_call_id == call.id
            and approved.id == call.approval_id
            and approved.action == call.tool == ACTION
            and approved.agent == principal.agent
            and approved.org_id == call.org_id == principal.org_id
            and approved.on_behalf_of == principal.user_id
            and approved.run_id == principal.run_id
            and approved.subject_only
            and approved.summary_i18n == self.summary()
            and approved.payload == payload == submitted == call.arguments
            and payload.get("anonymous") is self.anonymous
            and call.arguments.get("anonymous") is self.anonymous
            and (call.result or {}).get("review") == self.fingerprint(payload)
        )
