"""A live job-team comparison from Kadr, restricted to this organization and its manager."""

import hashlib
from typing import Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError
from resana_core.mcp.tokens import delegated_token
from resana_core.runtime import Runtime
from resana_core.services import installs, orgs
from resana_core.services.oauth import OAuthError


class Access(BaseModel):
    candidates: Literal["none", "assigned", "all"]
    team: StrictBool
    export: StrictBool


class JobChange(BaseModel):
    job_id: str
    title: str
    on_team: StrictBool
    before: Access
    after: Access


class Review(BaseModel):
    org_id: str
    user_id: str
    current: str
    proposed: str
    jobs: list[JobChange] = Field(max_length=10000)

    def fingerprint(self, actor_id: str) -> str:
        return hashlib.sha256((actor_id + "|" + self.model_dump_json()).encode()).hexdigest()


async def review(
    session: AsyncSession, rt: Runtime, *, org_id: str, actor_id: str, user_id: str, role: str
) -> Review:
    actor_role = await orgs.require_role(session, org_id, actor_id, orgs.MANAGERS)
    current = await orgs.role_of(session, org_id, user_id)
    if current is None:
        raise ProblemError(404, "not_found", "Member not found")
    if role not in orgs.ROLES or role == current:
        raise ProblemError(422, "invalid_role", "Choose a different role")
    if user_id == actor_id or ("owner" in (current, role) and actor_role != "owner"):
        raise ProblemError(403, "forbidden", "Only an owner can change another owner's access")
    anticipated = Review(org_id=org_id, user_id=user_id, current=current, proposed=role, jobs=[])
    if not await installs.installed(session, org_id, "kadr"):
        return anticipated
    product = (await rt.registry()).products.get("kadr")
    unavailable = ProblemError(
        503, "job_review_unavailable", "Kadr access could not be verified. Try again."
    )
    if product is None or not product.api_url:
        raise unavailable
    try:
        token = await delegated_token(
            session,
            rt,
            subject={"sub": actor_id, "org_id": org_id},
            product="kadr",
            run_id=None,
            agent=None,
            scope="kadr.jobs:read",
        )
        path = f"{product.api_url.rstrip('/')}/v1/members/{quote(user_id, safe='')}/job-access"
        answer = await rt.http.get(
            path,
            params={"role": role},
            headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org_id},
            timeout=6,
            follow_redirects=False,
        )
        answer.raise_for_status()
        result = Review.model_validate(answer.json())
    except (httpx.HTTPError, OAuthError, ValueError) as exc:
        raise unavailable from exc
    if result.model_copy(update={"jobs": []}) != anticipated or len(
        {j.job_id for j in result.jobs}
    ) != len(result.jobs):
        raise ProblemError(409, "role_changed", "Access changed. Review the current role again.")
    return result
