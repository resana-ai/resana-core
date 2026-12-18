"""What each role may do in an organization's workspace, where the org may choose.

Owners and admins may always do everything here. An org can open an area to more roles, never
beyond ``BOUNDS``: nobody can hand AI rules, spending or exports to a role that only watches, and
these rules grant nothing outside this list.
"""

from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.errors import ProblemError, forbidden, invalid
from resana_core.models import Org
from resana_core.services import orgs

ALWAYS: Final = orgs.MANAGERS
TEAM: Final = ("recruiter", "hiring_manager")
# area -> (roles an org may add, roles that have it until the org says otherwise)
BOUNDS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "automations": (TEAM, ()),
    "agents": (TEAM, ("recruiter",)),
    "prompts": ((*TEAM, "interviewer"), TEAM),
    "ai_guide": (("recruiter",), ()),
    "usage": (("recruiter",), ()),
    "api_keys": (TEAM, ()),
    "export": (("recruiter",), ()),
}


def roles_for(org: Org, area: str) -> tuple[str, ...]:
    choices, default = BOUNDS[area]
    stored = (org.settings or {}).get("access")
    given = stored.get(area) if isinstance(stored, dict) else None
    extra = default if not isinstance(given, list) else tuple(r for r in choices if r in given)
    return (*ALWAYS, *extra)


def allowed(org: Org, role: str | None, area: str) -> bool:
    return role is not None and role in roles_for(org, area)


async def require(session: AsyncSession, org_id: str, user_id: str, area: str) -> tuple[Org, str]:
    role = await orgs.role_of(session, org_id, user_id)
    if role is None:
        raise ProblemError(404, "not_found", "organization not found")
    org = await orgs.get_org(session, org_id)
    if not allowed(org, role, area):
        raise forbidden("your role in this organization does not include this")
    return org, role


def view(org: Org) -> dict[str, Any]:
    return {
        area: {"roles": list(roles_for(org, area)), "choices": list(choices)}
        for area, (choices, _) in BOUNDS.items()
    }


async def save(
    session: AsyncSession, *, org_id: str, actor_id: str, rules: dict[str, Any]
) -> dict[str, Any]:
    """Owners decide; a role outside an area's bounds is refused, not dropped."""
    await orgs.require_role(session, org_id, actor_id, ("owner",))
    org = await session.get(Org, org_id, with_for_update=True, populate_existing=True)
    if org is None:
        raise ProblemError(404, "not_found", "organization not found")
    before = view(org)
    chosen: dict[str, list[str]] = {}
    for area, roles in rules.items():
        if area not in BOUNDS or not isinstance(roles, list):
            raise invalid("unknown area", field=area)
        asked = {str(r) for r in roles} - set(ALWAYS)
        if asked - set(BOUNDS[area][0]):
            raise invalid("this role cannot be given this area", field=area)
        chosen[area] = [r for r in BOUNDS[area][0] if r in asked]
    stored = (org.settings or {}).get("access")
    org.settings = {
        **(org.settings or {}),
        "access": {**(stored if isinstance(stored, dict) else {}), **chosen},
    }
    after = view(org)
    changed = sorted(a for a in after if after[a]["roles"] != before[a]["roles"])
    if changed:
        await audit.record(
            session,
            org_id=org_id,
            product="core",
            actor={"type": "user", "id": actor_id},
            action="access.changed",
            subject=org_id,
            meta={a: after[a]["roles"] for a in changed},
        )
    return after
