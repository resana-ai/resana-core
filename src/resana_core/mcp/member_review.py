"""A manager approves one exact change to a colleague's current role."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents.policy import content_hash
from resana_core.models import Membership, User
from resana_core.services import orgs

if TYPE_CHECKING:
    from resana_core.mcp.gateway import Principal
    from resana_core.models import AgentToolCall, Approval

ACTION = "core.change_member_role"
CHANGED = "Review the current member and manager roles and request a fresh approval."
_NAMES = {
    "owner": "مالک",
    "admin": "مدیر",
    "recruiter": "کارشناس جذب",
    "hiring_manager": "مدیر استخدام",
    "interviewer": "مصاحبه‌گر",
    "viewer": "مشاهده‌گر",
    "employee": "کارمند",
}


@dataclass(frozen=True, slots=True)
class Review:
    org: str
    manager_id: str
    manager: str
    manager_role: str
    colleague_id: str
    colleague: str
    before: str
    after: str
    membership_since: str

    def summary(self) -> dict[str, str]:
        return {
            "en": (
                f"Change {self.colleague} ({self.colleague_id}) from {self.before} to {self.after}? "
                f"Only {self.manager} ({self.manager_id}), {self.manager_role}, can approve this request."
            ),
            "fa": (
                f"نقش {self.colleague} ({self.colleague_id}) از «{_NAMES[self.before]}» به «{_NAMES[self.after]}» تغییر کند؟ "
                f"تأیید این درخواست فقط با {self.manager} ({self.manager_id}) با نقش «{_NAMES[self.manager_role]}» است."
            ),
        }

    def fingerprint(self, payload: dict[str, Any]) -> str:
        return content_hash(
            {
                "org": self.org,
                "requester": self.manager_id,
                "summary": self.summary(),
                "joined": self.membership_since,
                "input": payload,
            }
        )

    def matches(
        self,
        approved: Approval | None,
        call: AgentToolCall,
        principal: Principal,
        submitted: dict[str, Any],
        payload: dict[str, Any],
    ) -> bool:
        return bool(
            approved
            and approved.status == "approved"
            and approved.product == "core"
            and approved.edited_payload is None
            and approved.tool_call_id == call.id
            and approved.id == call.approval_id
            and approved.action == call.tool == ACTION
            and approved.agent == principal.agent
            and approved.org_id == call.org_id == principal.org_id == self.org
            and approved.subject_only
            and approved.on_behalf_of == approved.decided_by == principal.user_id == self.manager_id
            and approved.run_id == principal.run_id
            and approved.summary_i18n == self.summary()
            and approved.payload == payload == submitted == call.arguments
            and (call.result or {}).get("review") == self.fingerprint(payload)
        )


async def resolve(
    session: AsyncSession, principal: Principal, args: dict[str, Any]
) -> Review | None:
    target = args.get("user_id")
    before = args.get("expected_role")
    after = args.get("role")
    if (
        principal.agent != "resana.hire_copilot"
        or not isinstance(target, str)
        or not target
        or target == principal.user_id
        or before not in orgs.ROLES
        or after not in orgs.ROLES
        or before == after
    ):
        return None
    rows = await session.execute(
        select(Membership, User.name)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == principal.org_id,
            Membership.user_id.in_([target, principal.user_id]),
            User.disabled_at.is_(None),
        )
    )
    team = {m.user_id: (m, name) for m, name in rows}
    if principal.user_id not in team or target not in team:
        return None
    manager, who = team[principal.user_id]
    person, name = team[target]
    if person.role != before or manager.role not in orgs.MANAGERS:
        return None
    if "owner" in (before, after) and manager.role != "owner":
        return None
    return Review(
        principal.org_id,
        principal.user_id,
        who,
        manager.role,
        target,
        name,
        before,
        after,
        person.created_at.isoformat(),
    )
