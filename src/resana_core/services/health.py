"""How the connections of an organization did lately, from Core's own records of real traffic.
Something nobody used shows as unused, never as healthy."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.models import (
    AgentToolCall,
    AiCall,
    Connection,
    Message,
    WebhookDelivery,
    WebhookSubscription,
)
from resana_core.models.integrations import AlertDelivery
from resana_core.services import installs

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

WINDOW = timedelta(days=7)
BAD_CALLS = ("error", "failed", "timeout")


def _state(total: int, bad: int) -> str:
    if not total:
        return "unused"
    return "ok" if not bad else "failing" if bad * 2 >= total else "partial"


async def report(session: AsyncSession, rt: Runtime, org_id: str) -> dict[str, Any]:
    since = datetime.now(UTC) - WINDOW
    items: list[dict[str, Any]] = []

    def add(kind: str, name: str, total: int, bad: int, link: str, **more: Any) -> None:
        items.append(
            {"kind": kind, "name": name, "total": total, "failed": bad, "link": link,
             "state": more.pop("state", None) or _state(total, bad), "last_error": None,
             "last_at": None, **more}
        )  # fmt: skip

    base = f"/orgs/{org_id}"
    for c in await session.scalars(
        select(Connection).where(Connection.org_id == org_id, Connection.revoked_at.is_(None))
    ):
        broken = c.status != "active"
        add(
            "connection",
            c.display_name,
            1,
            int(broken),
            f"{base}/integrations",
            state="failing" if broken else "ok",
            last_error=(c.last_error or None) if broken else None,
            last_at=c.verified_at,
            provider=c.provider,
        )
    hooks = await session.execute(
        select(
            WebhookSubscription,
            func.count(WebhookDelivery.id),
            func.count(WebhookDelivery.id).filter(
                WebhookDelivery.status.in_(("failed", "retrying"))
            ),
            func.max(WebhookDelivery.created_at),
        )
        .outerjoin(
            WebhookDelivery,
            (WebhookDelivery.subscription_id == WebhookSubscription.id)
            & (WebhookDelivery.created_at >= since),
        )
        .where(WebhookSubscription.org_id == org_id, WebhookSubscription.status != "deleted")
        .group_by(WebhookSubscription.id)
    )
    for sub, total, bad, last in hooks:
        off = sub.status == "disabled"
        add(
            "webhook",
            sub.description or sub.url.split("?", 1)[0],
            total,
            bad,
            f"{base}/webhooks/{sub.id}",
            state="failing" if off else "paused" if sub.status == "paused" else None,
            last_error=sub.disabled_reason,
            last_at=last,
        )
    alerts = await session.execute(
        select(
            AlertDelivery.target,
            func.count(),
            func.count().filter(AlertDelivery.status == "failed"),
            func.max(AlertDelivery.created_at),
        )
        .where(AlertDelivery.org_id == org_id, AlertDelivery.created_at >= since)
        .group_by(AlertDelivery.target)
    )
    for target, total, bad, last in alerts:
        add("destination", target, total, bad, f"{base}/destinations", last_at=last)
    sent = await session.execute(
        select(
            Message.channel,
            func.count(),
            func.count().filter(Message.status.in_(("failed", "bounced"))),
            func.max(Message.created_at),
        )
        .where(
            Message.org_id == org_id,
            Message.direction == "outbound",
            Message.created_at >= since,
        )
        .group_by(Message.channel)
    )
    for channel, total, bad, last in sent:
        add("channel", channel, total, bad, f"{base}/integrations", last_at=last)
    calls = {
        product: (total, bad, last)
        for product, total, bad, last in await session.execute(
            select(
                func.split_part(AgentToolCall.tool, ".", 1).label("tool_product"),
                func.count(),
                func.count().filter(AgentToolCall.status.in_(BAD_CALLS)),
                func.max(AgentToolCall.created_at),
            )
            .where(AgentToolCall.org_id == org_id, AgentToolCall.created_at >= since)
            .group_by("tool_product")
        )
    }
    registry = await rt.registry()
    for product in sorted(await installs.products_of(session, org_id)):
        entry = registry.products.get(product)
        if entry is None or not entry.mcp.get("url"):
            continue
        total, bad, last = calls.get(product, (0, 0, None))
        add("tools", product, total, bad, f"{base}/products#{product}", last_at=last)
    model = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(AiCall.status != "ok"),
                func.max(AiCall.created_at),
            ).where(AiCall.org_id == org_id, AiCall.created_at >= since)
        )
    ).one()
    add(
        "ai",
        "ai",
        int(model[0]),
        int(model[1]),
        f"{base}/ai/usage",
        last_at=model[2],
        state=None if rt.llm.configured else "missing",
    )
    order = {"failing": 0, "missing": 1, "partial": 2, "paused": 3, "ok": 4, "unused": 5}
    items.sort(key=lambda i: order[i["state"]])
    return {
        "since": since,
        "items": items,
        "attention": sum(1 for i in items if i["state"] in ("failing", "missing", "partial")),
    }
