from datetime import UTC, datetime

import structlog
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents import policy
from resana_core.kit.events import CloudEvent, topic_for
from resana_core.models import AgentRun, Org, ProcessedEvent
from resana_core.runtime import Runtime
from resana_core.services import (
    alerts,
    automations,
    chat_approvals,
    marketplace,
    org_agents,
    webhooks,
)

log = structlog.get_logger(__name__)

CONSUMER = "core-products"


async def _next_step(session: AsyncSession, topic: str, event: CloudEvent) -> None:
    """A product's interview or offer becomes the step the applicant sees. The time and the state
    are taken; who interviews, the kind of interview and any note stay with the employer."""
    product, _, what = event.type.partition(".")
    if product == "core" or not event.tenantid:
        return
    data = event.data
    if what == "interview.scheduled" and topic == f"{product}.interview":
        if data.get("resana_application_id"):
            await marketplace.sync_status(
                session,
                product=product,
                org_id=event.tenantid,
                application_id=str(data["resana_application_id"]),
                product_ref=None,
                step={
                    "kind": "interview",
                    "state": data.get("status"),
                    "starts_at": data.get("starts_at"),
                },
            )
    elif what == "offer.sent" and topic == f"{product}.offer" and data.get("application_id"):
        await marketplace.sync_offer(
            session,
            product=product,
            org_id=event.tenantid,
            product_ref=str(data["application_id"]),
            respond_by=data.get("expires_at"),
        )


async def _private_completion(session: AsyncSession, rt: Runtime, event: CloudEvent) -> None:
    """Keep the owner's notification while withholding this event from team rules and webhooks."""
    if not event.tenantid or not event.subject or event.subject != event.data.get("run_id"):
        return
    run = await session.get(AgentRun, event.subject)
    if (
        not run
        or not run.private
        or not run.finished_at
        or run.org_id != event.tenantid
        or run.status != event.data.get("status")
        or not run.on_behalf_of
        or run.on_behalf_of != event.data.get("on_behalf_of")
    ):
        return
    org = await session.get(Org, run.org_id)
    if org and not org.deleted_at and await policy.acts_for(session, run.org_id, run.on_behalf_of):
        await org_agents.announce(session, rt, run.id)


async def handle(rt: Runtime, topic: str, event: CloudEvent) -> None:
    waiting = None
    if event.type == chat_approvals.WAITS and topic == "jooya.application":
        waiting = await chat_approvals.read(rt, event)  # asks Jooya, so before the transaction
    async with rt.sessionmaker() as session, session.begin():
        fresh = await session.execute(
            insert(ProcessedEvent)
            .values(consumer=CONSUMER, event_id=event.id, processed_at=datetime.now(UTC))
            .on_conflict_do_nothing()
            .returning(ProcessedEvent.event_id)
        )
        if fresh.first() is None:
            return
        routed = 0
        if event.data.get("subject_only") is not True:  # else nobody else in the org hears of it
            await alerts.route(session, rt, topic, event)
            routed = await webhooks.route(session, event)
            await automations.route(session, rt, event)
        elif (
            event.type == "core.agent.run_completed"
            and event.source == "resana/core"
            and topic == topic_for(event.type)
        ):
            await _private_completion(session, rt, event)
        product = event.type.split(".", 1)[0]
        if event.type == f"{product}.application.stage_changed":
            resana_id = event.data.get("resana_application_id")
            status = event.data.get("core_status")
            if (
                resana_id
                and status
                and event.tenantid
                and product != "core"
                and topic == f"{product}.application"
            ):
                await marketplace.sync_status(
                    session,
                    product=product,
                    org_id=event.tenantid,
                    application_id=str(resana_id),
                    product_status=str(status),
                    product_ref=str(event.data.get("application_id") or "") or None,
                )
        await _next_step(session, topic, event)
        if waiting is not None:
            await chat_approvals.tell(session, rt, waiting)
        if routed:
            await session.execute(
                text("SELECT pg_notify('platform_webhooks', :id)"), {"id": event.id}
            )
    log.debug("core.event_handled", topic=topic, type=event.type, webhooks=routed)
