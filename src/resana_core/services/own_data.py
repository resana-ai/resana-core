"""What Core itself keeps about a person, for the copy of their data they may ask for.

Each part names its columns, so that a new column is never given out unseen: no secret, no hash,
no file key, and nothing a company wrote about the person for itself (notes, review plans, who
handles an application).
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.models import (
    AgentRun,
    AgentStep,
    ApiKey,
    Automation,
    AutonomyProfile,
    Availability,
    Brief,
    BriefPlan,
    BrowserSession,
    Connection,
    ContactGrant,
    ContactRequest,
    FederatedIdentity,
    Grant,
    HomeLayout,
    ImportedJob,
    JobBoard,
    JobChannel,
    MarketApplication,
    MarketJob,
    Membership,
    MemoryItem,
    NetworkBlock,
    NetworkProfile,
    Notification,
    NotificationPreference,
    OAuthConsent,
    Org,
    OrgAgent,
    PersonChat,
    SavedPrompt,
    SavedPromptVersion,
    SavedSearch,
    StoredFile,
    User,
)


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime | date) else value


def _parts(user_id: str) -> dict[str, Select[Any]]:
    """One query for each part; the names are the keys of the export."""

    def of(model: Any, names: str, owner: Any) -> Select[Any]:
        return select(*(getattr(model, n) for n in names.split())).where(owner == user_id)

    with_org = Org.name.label("organization")
    profile = select(NetworkProfile.id).where(NetworkProfile.user_id == user_id)
    return {
        "organizations": select(with_org, Membership.role, Membership.title, Membership.created_at)
        .join(Org, Org.id == Membership.org_id)
        .where(Membership.user_id == user_id),
        "sign_in_accounts": of(
            FederatedIdentity, "provider email created_at last_login_at", FederatedIdentity.user_id
        ),
        "devices": of(
            BrowserSession,
            "created_at last_seen_at expires_at revoked_at ip user_agent auth_method",
            BrowserSession.user_id,
        ),
        "connected_apps": of(OAuthConsent, "client_id scopes granted_at", OAuthConsent.user_id),
        "consents": of(
            Grant, "product purpose resource scope created_at revoked_at", Grant.user_id
        ),
        "applications": select(
            MarketJob.title.label("job"),
            with_org,
            MarketApplication.applicant,
            MarketApplication.cover_letter,
            MarketApplication.answers,
            MarketApplication.status,
            MarketApplication.timeline,
            MarketApplication.source,
            MarketApplication.created_at,
            MarketApplication.withdrawn_at,
        )
        .join(MarketJob, MarketJob.id == MarketApplication.job_id)
        .join(Org, Org.id == MarketApplication.org_id)
        .where(MarketApplication.user_id == user_id),
        "talent_network_profile": of(
            NetworkProfile,
            "headline city remote_ok experience_years skills industries summary visible_fields"
            " discoverable created_at updated_at",
            NetworkProfile.user_id,
        ),
        "talent_network_requests": select(
            with_org,
            ContactRequest.product,
            ContactRequest.body,
            ContactRequest.status,
            ContactRequest.created_at,
            ContactRequest.expires_at,
            ContactRequest.decided_at,
        )
        .join(Org, Org.id == ContactRequest.org_id)
        .where(ContactRequest.profile_id.in_(profile)),
        "talent_network_access": select(with_org, ContactGrant.granted_at, ContactGrant.revoked_at)
        .join(Org, Org.id == ContactGrant.org_id)
        .where(ContactGrant.profile_id.in_(profile)),
        "talent_network_blocked": select(with_org, NetworkBlock.created_at)
        .join(Org, Org.id == NetworkBlock.org_id)
        .where(NetworkBlock.user_id == user_id),
        "files": of(
            StoredFile,
            "name content_type size product purpose uploaded_at retain_until",
            StoredFile.owner_user_id,
        ).where(StoredFile.deleted_at.is_(None)),
        "saved_searches": of(
            SavedSearch,
            "name query channels schedule enabled last_at created_at",
            SavedSearch.user_id,
        ),
        "imported_jobs": of(ImportedJob, "draft origin created_at", ImportedJob.user_id),
        "job_channels": of(
            JobChannel, "provider title username state connected_at created_at", JobChannel.user_id
        ),
        "job_boards": of(JobBoard, "source address created_at", JobBoard.user_id),
        "working_hours": of(
            Availability, "timezone weekly time_off note updated_at", Availability.user_id
        ),
        "calendars_and_accounts": of(
            Connection,
            "provider kind display_name status created_at revoked_at",
            Connection.user_id,
        ),
        "chats": of(PersonChat, "provider linked_at blocked_at last_sent_at", PersonChat.user_id),
        "notification_settings": of(
            NotificationPreference,
            "email_kinds quiet_hours digest digest_kinds chat_kinds updated_at",
            NotificationPreference.user_id,
        ),
        "notifications": of(
            Notification, "product kind title body link created_at read_at", Notification.user_id
        ),
        "start_page": of(HomeLayout, "org_id cards updated_at", HomeLayout.user_id),
        "brief_settings": of(
            BriefPlan, "org_id enabled schedule sections email use_ai", BriefPlan.user_id
        ),
        "briefs": of(Brief, "org_id facts summary model created_at", Brief.user_id),
        "assistant_memory": of(
            MemoryItem, "org_id agent key value source created_at updated_at", MemoryItem.user_id
        ),
        "assistant_autonomy": of(
            AutonomyProfile, "org_id agent mode caps updated_at", AutonomyProfile.user_id
        ),
        "assistants": of(
            OrgAgent, "org_id name purpose instructions tools shared created_at", OrgAgent.owner_id
        ),
        "saved_prompts": select(
            SavedPrompt.org_id,
            SavedPrompt.title,
            SavedPrompt.shared,
            SavedPromptVersion.version,
            SavedPromptVersion.text,
            SavedPromptVersion.created_at,
        )
        .join(SavedPromptVersion, SavedPromptVersion.prompt_id == SavedPrompt.id)
        .where(SavedPrompt.owner_id == user_id),
        "automations": of(
            Automation, "org_id name sentence status created_at", Automation.owner_id
        ),
        "api_keys": of(
            ApiKey, "name hint scopes created_at expires_at last_used_at revoked_at", ApiKey.user_id
        ),
        "conversations": select(
            AgentRun.id.label("conversation"),
            AgentRun.title,
            AgentRun.agent,
            AgentStep.kind,
            AgentStep.payload["content"].label("text"),
            AgentStep.created_at,
        )
        .join(AgentStep, AgentStep.run_id == AgentRun.id)
        .where(
            AgentRun.on_behalf_of == user_id,
            AgentStep.kind.in_(("user_message", "assistant")),
        )
        .order_by(AgentRun.created_at, AgentStep.seq),
    }


async def collect(session: AsyncSession, user: User) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for name, query in _parts(user.id).items():
        rows = (await session.execute(query)).mappings().all()
        out[name] = [{k: _plain(v) for k, v in row.items()} for row in rows]
    return out
