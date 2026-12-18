"""What an organization's AI used, and the limits it sets for itself.

The numbers are Core's own record of every model call. An org may stop its AI or cap its tokens a
month; :meth:`AiGateway.ensure_budget` refuses the next call, whichever product makes it. A cap
only tightens what the plan allows.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.errors import invalid
from resana_core.kit.ids import new_id
from resana_core.kit.text import to_fa_digits
from resana_core.models import AiCall, Membership, Notification, Org, User
from resana_core.services.schedule import zone

PERIODS = (7, 30, 90)
WARNINGS = (50, 70, 80, 90, 95)
FLOOR, CEILING = 1_000, 1_000_000_000


def limits_of(org: Org | None) -> dict[str, Any]:
    stored = (org.settings or {}).get("ai") if org else None
    stored = stored if isinstance(stored, dict) else {}
    most = stored.get("monthly_tokens")
    return {
        "paused": stored.get("paused") is True,
        "monthly_tokens": most if isinstance(most, int) and most > 0 else None,
    }


def warning_settings(org: Org) -> dict[str, Any]:
    stored = (org.settings or {}).get("ai")
    if not isinstance(stored, dict):
        return {}
    return {k: stored[k] for k in ("warning_percent", "recipients", "warned_month") if k in stored}


async def managers(session: AsyncSession, org_id: str) -> list[User]:
    from resana_core.services.orgs import MANAGERS

    return list(
        await session.scalars(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.org_id == org_id,
                Membership.role.in_(MANAGERS),
                User.disabled_at.is_(None),
            )
            .order_by(User.name, User.id)
        )
    )


async def save_limits(
    session: AsyncSession,
    *,
    org_id: str,
    actor_id: str,
    paused: bool,
    monthly_tokens: int | None,
    warning_percent: int | None = None,
    recipients: list[str] | None = None,
) -> dict[str, Any]:
    if monthly_tokens is not None and not FLOOR <= monthly_tokens <= CEILING:
        raise invalid(f"between {FLOOR} and {CEILING} tokens", field="monthly_tokens")
    org = await session.get_one(Org, org_id, with_for_update=True, populate_existing=True)
    people = {u.id for u in await managers(session, org_id)}
    if actor_id not in people:
        raise invalid("only current managers can change limits")
    previous = warning_settings(org)
    before = {**limits_of(org), **previous}
    after: dict[str, Any] = {"paused": paused, "monthly_tokens": monthly_tokens}
    if "warned_month" in previous:
        after["warned_month"] = previous["warned_month"]
    if warning_percent is not None:
        if warning_percent not in WARNINGS or not monthly_tokens:
            raise invalid("choose a monthly cap and a warning threshold")
        chosen = sorted(set(recipients or []))
        if not chosen or not set(chosen) <= people:
            raise invalid("choose at least one current owner or admin")
        after.update(warning_percent=warning_percent, recipients=chosen)
    if after != before:
        org.settings = {**(org.settings or {}), "ai": after}
        await audit.record(
            session,
            org_id=org_id,
            product="core",
            actor={"type": "user", "id": actor_id},
            action="ai.limits_changed",
            subject=org_id,
            meta={
                **limits_of(org),
                "warning_percent": warning_percent,
                "recipient_count": len(after.get("recipients", [])),
            },
        )
    return limits_of(org)


async def warn_if_due(session: AsyncSession, org_id: str) -> None:
    """Billable calls only. Serialize enabled alerts across products until the month is marked."""
    now = datetime.now(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    period = start.strftime("%Y-%m")
    config = Org.settings["ai"]
    org = await session.scalar(
        select(Org)
        .where(
            Org.id == org_id,
            Org.deleted_at.is_(None),
            config["warning_percent"].as_string().is_not(None),
            config["warned_month"].as_string().is_distinct_from(period),
        )
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if org is None:
        return
    threshold = warning_settings(org)
    cap = limits_of(org)["monthly_tokens"]
    percent = threshold.get("warning_percent")
    if not cap or not isinstance(percent, int) or percent not in WARNINGS:
        return
    await session.flush()
    total = func.sum(AiCall.input_tokens + AiCall.output_tokens)
    usage = (
        await session.execute(
            select(AiCall.product, total)
            .where(
                AiCall.org_id == org.id,
                AiCall.status == "ok",
                AiCall.cached.is_(False),
                AiCall.created_at >= start,
                AiCall.created_at < end,
            )
            .group_by(AiCall.product)
            .order_by(total.desc(), AiCall.product)
        )
    ).all()
    used = sum(row[1] for row in usage)
    if used * 100 < cap * percent:
        return
    selected = set(threshold.get("recipients", []))
    recipients = [u for u in await managers(session, org.id) if u.id in selected]
    if not recipients:
        return
    top = ", ".join(f"{product} ({tokens:,})" for product, tokens in usage[:3])
    left = max(0, cap - used)
    for user in recipients:
        fa = user.locale == "fa"
        title = f"AI usage reached {percent}% of the monthly cap"
        body = f"{left:,} tokens left. Resets {end.date()} UTC. Highest usage by product: {top}."
        if fa:
            title = to_fa_digits(f"مصرف هوش مصنوعی به {percent}٪ از سقف ماهانه رسید")
            body = to_fa_digits(
                f"{left:,} توکن باقی است. آغاز دورهٔ بعد {end.date()} به وقت جهانی. پرمصرف‌ترین محصولات: {top}."
            )
        session.add(
            Notification(
                id=new_id("ntf"),
                org_id=org.id,
                user_id=user.id,
                product="core",
                kind="ai_allowance",
                title=title,
                body=body,
                link=f"/orgs/{org.id}/ai/usage",
                created_at=now,
            )
        )
    org.settings = {**org.settings, "ai": {**limits_of(org), **threshold, "warned_month": period}}


async def month_tokens(session: AsyncSession, org_id: str) -> int:
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await session.scalar(
        select(func.coalesce(func.sum(AiCall.input_tokens + AiCall.output_tokens), 0)).where(
            AiCall.org_id == org_id,
            AiCall.created_at >= start,
            AiCall.cached.is_(False),
            AiCall.status == "ok",
        )
    )
    return int(total or 0)


async def report(
    session: AsyncSession, org_id: str, *, days: int = 30, tz: str | None = None
) -> dict[str, Any]:
    if days not in PERIODS:
        raise invalid("choose 7, 30 or 90 days", field="days")
    since = datetime.now(UTC) - timedelta(days=days)
    mine = (AiCall.org_id == org_id, AiCall.created_at >= since)
    # a failed call holds the estimated size of its request, which nobody pays for
    answered = AiCall.status == "ok"
    tokens = func.coalesce(func.sum(AiCall.input_tokens + AiCall.output_tokens).filter(answered), 0)
    failed = func.count().filter(AiCall.status != "ok")

    async def by(column: Any, limit: int = 12) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(
                column, func.count(), tokens, failed, func.avg(AiCall.latency_ms).filter(answered)
            )
            .where(*mine)
            .group_by(column)
            .order_by(tokens.desc(), func.count().desc())
            .limit(limit)
        )
        return [
            {
                "name": name or "—",
                "calls": int(calls),
                "tokens": int(used),
                "failed": int(bad),
                "latency_ms": int(slow or 0),
            }
            for name, calls, used, bad, slow in rows
        ]

    day = func.date(func.timezone(str(zone(tz)), AiCall.created_at))
    daily = await session.execute(
        select(day, func.count(), tokens).where(*mine).group_by(day).order_by(day)
    )
    row = (
        await session.execute(
            select(
                func.count(),
                tokens,
                failed,
                func.coalesce(func.sum(AiCall.cost_usd), 0.0),
                func.coalesce(func.sum(AiCall.masked_entities), 0),
            ).where(*mine)
        )
    ).one()
    org = await session.get(Org, org_id)
    return {
        "days": days,
        "since": since.isoformat(),
        "calls": int(row[0]),
        "tokens": int(row[1]),
        "failed": int(row[2]),
        "cost_usd": round(float(row[3]), 4),
        "masked": int(row[4]),
        "products": await by(AiCall.product),
        "tasks": await by(AiCall.prompt_id),
        "models": await by(AiCall.model),
        "daily": [{"day": str(d), "calls": int(c), "tokens": int(t)} for d, c, t in daily],
        "limits": limits_of(org),
        "month_tokens": await month_tokens(session, org_id),
    }


async def failures(session: AsyncSession, org_id: str, limit: int = 10) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(AiCall)
        .where(AiCall.org_id == org_id, AiCall.status != "ok")
        .order_by(AiCall.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "at": c.created_at,
            "product": c.product,
            "task": c.prompt_id,
            "model": c.model,
            "error": " ".join((c.error or c.status).split())[:200],
        }
        for c in rows
    ]
