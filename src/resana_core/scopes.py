"""Core's own OAuth scopes, the scopes every Platform API route needs and the scope of each Core
MCP tool.

This module is the one place these tables live. :func:`resana_core.deps.caller` enforces the route
table for user and service tokens alike (403 ``insufficient_scope`` with ``WWW-Authenticate``),
the MCP gateway enforces the tool table, the OpenAPI document publishes the route table as each
operation's security requirement, ``docs/contract.md`` lists both, and tests walk the app's
routes so no ``/platform/v1`` route ships without an entry.

Scopes are ``core.<resource>:<action>``; ``:write`` includes ``:read`` of the same resource. The
``core.*`` scopes a client's manifest lists (by name) are its default scopes: a token request that
names no ``core.*`` scope, or asks for ``platform``, gets all of them except staff-only ones, which
a request must name.
"""

import re
from collections.abc import Iterable
from typing import Any, Final

PREFIX: Final = "/platform/v1"
PUBLIC: Final[tuple[str, ...]] = ()
PLATFORM: Final = "platform"  # asks for every core scope the client's manifest lists

# name -> (English, Persian) consent text; staff-only scopes are issued to Resana staff alone
CORE_SCOPES: Final[dict[str, tuple[str, str]]] = {
    "core.realtime:read": ("Read interview rooms and transcripts", "خواندن جلسات و متن مصاحبه‌ها"),
    "core.realtime:write": ("Manage interview rooms", "مدیریت جلسات مصاحبه"),
    "core.me:read": ("Read your Resana account", "خواندن حساب رسانای شما"),
    "core.me:write": ("Change your Resana account", "تغییر حساب رسانای شما"),
    "core.network_profile:write": (
        "Edit, publish or remove your talent network profile",
        "ویرایش، انتشار یا حذف نمایهٔ شما در شبکهٔ استعدادها",
    ),
    "core.people:read": ("Read people's account details", "خواندن مشخصات حساب افراد"),
    "core.orgs:read": ("Read your organizations and their members", "خواندن سازمان‌ها و اعضای آن‌ها"),
    "core.orgs:write": ("Create and manage your organizations", "ساختن و مدیریت سازمان‌های شما"),
    "core.admin": ("Resana staff administration", "مدیریت کارکنان رسانا"),
    "core.authz:read": ("Check permissions", "بررسی دسترسی‌ها"),
    "core.authz:write": (
        "Record permission relations",
        "تعیین اینکه چه کسی به چه چیزی دسترسی دارد",
    ),
    "core.otp:write": ("Send and check one-time codes", "ارسال و بررسی کدهای یک‌بارمصرف"),
    "core.grants:read": ("Check consent grants", "بررسی رضایت‌نامه‌ها"),
    "core.grants:write": ("Record and revoke consent grants", "ثبت و لغو رضایت‌نامه‌ها"),
    "core.dsr:write": (
        "Report the results of data requests",
        "خبر دادن نتیجهٔ درخواست دریافت یا حذف داده",
    ),
    "core.billing:read": ("Read plans and their limits", "خواندن پلن‌ها و سقف مصرف"),
    "core.billing:write": ("Report usage and start payments", "ثبت مصرف و شروع پرداخت"),
    "core.products:read": ("Read the product catalog", "خواندن فهرست محصولات"),
    "core.products:write": ("Register a product", "ثبت محصول"),
    "core.notifications:read": ("Read your notifications", "خواندن اعلان‌های شما"),
    "core.notifications:write": ("Send notifications", "ارسال اعلان"),
    "core.messages:read": ("Read message status and replies", "خواندن وضعیت و پاسخ پیام‌ها"),
    "core.messages:write": ("Send email and SMS", "ارسال ایمیل و پیامک"),
    "core.files:read": ("Read files", "خواندن فایل‌ها"),
    "core.files:write": ("Upload and delete files", "آپلود و حذف فایل‌ها"),
    "core.documents:use": ("Read and render documents", "خواندن و ساختن سندها"),
    "core.ai:use": ("Use Resana's AI", "استفاده از هوش مصنوعی رسانا"),
    "core.ai:read": ("Read saved prompts", "خواندن دستورهای آماده"),
    "core.ai:write": ("Save prompts", "ثبت دستور آماده"),
    "core.approvals:read": ("Read approval requests", "خواندن درخواست‌های تأیید"),
    "core.approvals:write": (
        "Ask for and decide approvals",
        "فرستادن درخواست تأیید و تصمیم دربارهٔ آن",
    ),
    "core.workspace:read": (
        "Read your work list, saved prompts, automations and the AI guide",
        "خواندن کارها، دستورهای آماده، خودکارسازی‌ها و راهنمای هوش مصنوعی",
    ),
    "core.workspace:write": (
        "Set up automations, assistants and saved prompts",
        "تنظیم خودکارسازی‌ها، دستیارها و دستورهای آماده",
    ),
    "core.agents:read": ("See what assistants did", "دیدن کارهای دستیارها"),
    "core.agents:write": (
        "Give assistants work and guide them",
        "سپردن کار به دستیارها و هدایت آن‌ها",
    ),
    "core.sandboxes:read": ("See safe places for running code", "دیدن محیط‌های امن اجرای کد"),
    "core.sandboxes:write": ("Run code in a safe place", "اجرای کد در محیط امن"),
    "core.connections:read": ("Read connected accounts", "خواندن حساب‌های متصل"),
    "core.connections:write": ("Connect and disconnect accounts", "اتصال و قطع حساب‌ها"),
    "core.connectors:use": ("Act through connected accounts", "انجام کار با حساب‌های متصل"),
    "core.webhooks:read": ("Read webhooks", "خواندن وب‌هوک‌ها"),
    "core.webhooks:write": ("Manage webhooks", "مدیریت وب‌هوک‌ها"),
    "core.pipeline:read": ("Read hiring numbers of the team", "خواندن آمار استخدام تیم"),
    "core.jobs:read": ("Search and read marketplace jobs", "جست‌وجو و خواندن آگهی‌های بازار کار"),
    "core.jobs:write": ("Publish and close marketplace jobs", "انتشار و بستن آگهی‌های بازار کار"),
    "core.apply:write": (
        "Send your reviewed job application",
        "ارسال درخواست شغلی پس از بازبینی شما",
    ),
    "core.applications:read": ("Read job applications", "خواندن درخواست‌های شغلی"),
    "core.applications:write": (
        "Send and update job applications",
        "ارسال و به‌روزرسانی درخواست‌های شغلی",
    ),
    "core.hires:read": ("Read hires another product recorded", "خواندن استخدام‌های ثبت‌شده"),
    "core.hires:write": ("Record hires", "ثبت استخدام"),
    "core.handoffs:read": (
        "Receive what another product sends",
        "دریافت چیزهایی که محصول دیگر می‌فرستد",
    ),
    "core.handoffs:write": ("Hand files to another product", "انتقال فایل به محصول دیگر"),
    "core.outreach:read": ("Read step-by-step messages", "خواندن پیام‌های مرحله‌به‌مرحله"),
    "core.outreach:write": ("Send step-by-step messages", "فرستادن پیام‌های مرحله‌به‌مرحله"),
    "core.talent:read": ("Search the talent network", "جست‌وجوی شبکهٔ استعدادها"),
    "core.calendar:read": ("Read your availability", "خواندن زمان‌های آزاد شما"),
    "core.calendar:write": ("Change your availability", "تغییر زمان‌های آزاد شما"),
    "core.reference:read": (
        "Read lists of cities, skills and the like",
        "خواندن فهرست شهرها، مهارت‌ها و مانند آن",
    ),
    "core.audit:read": ("Read the change history", "دیدن سابقهٔ تغییرها"),
    "core.audit:write": ("Add to the change history", "ثبت در سابقهٔ تغییرها"),
}
STAFF_ONLY: Final = frozenset({"core.admin"})

# Core MCP tool -> the scope its caller (the /mcp token, or the token that started an agent run)
# must hold
TOOL_SCOPES: Final[dict[str, str]] = {
    "core.whoami": "core.me:read",
    "core.list_products": "core.products:read",
    "core.find_tools": "core.products:read",
    "core.open_page": "core.me:read",
    "core.hiring_overview": "core.pipeline:read",
    "core.market_research": "core.jobs:read",
    "core.search_jobs": "core.jobs:read",
    "core.find_jobs": "core.jobs:read",
    "core.search_talent": "core.talent:read",
    "core.get_profile": "core.talent:read",
    "core.match_score": "core.ai:use",
    "core.request_approval": "core.approvals:write",
    "core.list_approvals": "core.approvals:read",
    "core.start_agent_run": "core.agents:write",
    "core.get_agent_run": "core.agents:read",
    "core.remember": "core.agents:write",
    "core.recall": "core.agents:read",
    "core.run_code": "core.sandboxes:write",
    "core.my_work": "core.workspace:read",
    "core.search_workspace": "core.workspace:read",
    "core.company_guide": "core.workspace:read",
    "core.propose_automation": "core.workspace:write",
}
# core scopes an agent or third-party MCP client may be granted: those of the Core tools
AGENT: Final = frozenset(TOOL_SCOPES.values())
# what Resana's own assistant needs for Core's account and company pages (docs/agent-actions.md).
# Only its client holds them, an outside app cannot ask for them, and they work through the
# assistant's tools alone: the chat page's own token opens no route with them (``deps.caller``)
ASSISTANT_PAGES: Final = (
    "core.me:write", "core.notifications:read", "core.calendar:read", "core.calendar:write",
    "core.orgs:read", "core.orgs:write", "core.connections:read",
)  # fmt: skip

_G, _P, _U, _D, _X = "GET", "POST", "PUT", "DELETE", "PATCH"

# (method, path under /platform/v1) -> the scopes the token must hold (all of them)
_TABLE: Final[dict[tuple[str, str], tuple[str, ...]]] = {
    (_P, "/realtime/sessions"): ("core.realtime:write",),
    (_G, "/realtime/sessions"): ("core.realtime:read",),
    (_G, "/realtime/sessions/{session_id}"): ("core.realtime:read",),
    (_P, "/realtime/sessions/{session_id}/tokens"): ("core.realtime:write",),
    (_P, "/realtime/sessions/{session_id}/end"): ("core.realtime:write",),
    (_G, "/realtime/sessions/{session_id}/transcript"): ("core.realtime:read",),
    # Agent reports and webhooks authenticate separately with session-bound tokens/signatures.
    (_P, "/realtime/sessions/{session_id}/agent-report"): PUBLIC,
    (_P, "/realtime/join/preview"): PUBLIC,
    (_P, "/realtime/join"): PUBLIC,
    (_P, "/realtime/livekit/webhook"): PUBLIC,
    # identity, people and organizations
    (_G, "/me"): ("core.me:read",),
    (_G, "/me/application-resume"): ("core.me:read",),
    (_P, "/me/applications"): ("core.apply:write",),
    (_G, "/me/orgs"): ("core.me:read",),
    (_P, "/me/phone"): ("core.me:write",),
    (_P, "/me/phone/verify"): ("core.me:write",),
    (_P, "/me/dsr"): ("core.me:write",),
    (_G, "/me/dsr"): ("core.me:read",),
    (_P, "/me/dsr/{dsr_id}/cancel"): ("core.me:write",),
    (_G, "/me/network-profile"): ("core.me:read",),
    (_G, "/me/notice-settings"): ("core.me:read",),
    (_U, "/me/notice-settings"): ("core.me:write",),
    (_U, "/me/network-profile"): ("core.network_profile:write",),
    (_D, "/me/network-profile"): ("core.network_profile:write",),
    (_G, "/me/contact-requests"): ("core.me:read",),
    (_P, "/me/contact-requests/{request_id}/decision"): ("core.me:write",),
    (_P, "/orgs"): ("core.orgs:write",),
    (_G, "/users/{user_id}"): ("core.people:read",),
    (_G, "/public/orgs/{org}/appearance"): PUBLIC,
    (_G, "/orgs/{org_id}"): ("core.orgs:read",),
    (_G, "/orgs/{org_id}/members"): ("core.orgs:read",),
    (_P, "/orgs/{org_id}/invitations"): ("core.orgs:write",),
    (_D, "/orgs/{org_id}/invitations/{invitation_id}"): ("core.orgs:write",),
    (_X, "/orgs/{org_id}/members/{user_id}"): ("core.orgs:write",),
    (_D, "/orgs/{org_id}/members/{user_id}"): ("core.orgs:write",),
    (_P, "/orgs/{org_id}/close"): ("core.orgs:write",),
    (_P, "/orgs/{org_id}/verification"): ("core.orgs:write",),
    (_G, "/orgs/{org_id}/verification"): ("core.orgs:read",),
    (_G, "/orgs/{org_id}/products"): ("core.orgs:read",),
    (_U, "/orgs/{org_id}/products/{product}"): ("core.orgs:write",),
    (_D, "/orgs/{org_id}/products/{product}"): ("core.orgs:write",),
    (_U, "/orgs/{org_id}/members/{user_id}/product-roles"): ("core.orgs:write",),
    (_G, "/orgs/{org_id}/members/{user_id}/product-roles"): ("core.orgs:read",),
    (_P, "/admin/orgs/{org_id}/verification"): ("core.admin",),
    (_P, "/orgs/{org_id}/subscription"): ("core.admin",),
    # authorization and consent
    (_P, "/authz/check"): ("core.authz:read",),
    (_P, "/authz/relations"): ("core.authz:write",),
    (_D, "/authz/relations"): ("core.authz:write",),
    (_P, "/otp"): ("core.otp:write",),
    (_P, "/otp/{otp_id}/verify"): ("core.otp:write",),
    (_P, "/grants"): ("core.grants:write",),
    (_D, "/grants/{grant_id}"): ("core.grants:write",),
    (_G, "/grants/check"): ("core.grants:read",),
    (_P, "/dsr/{dsr_id}/result"): ("core.dsr:write",),
    # products, plans and billing
    (_G, "/capabilities"): ("core.products:read",),
    (_G, "/entitlements"): ("core.billing:read",),
    (_P, "/usage"): ("core.billing:write",),
    (_P, "/usage/reservations"): ("core.billing:write",),
    (_D, "/usage/reservations/{reservation_id}"): ("core.billing:write",),
    (_G, "/plans"): PUBLIC,
    (_P, "/checkout-sessions"): ("core.billing:write",),
    (_G, "/checkout-sessions/{payment_id}"): ("core.billing:read",),
    (_G, "/products"): ("core.products:read",),
    (_U, "/products/{product_id}"): ("core.products:write",),
    (_G, "/products/{product_id}"): PUBLIC,
    # notifications and messages
    (_P, "/notifications"): ("core.notifications:write",),
    (_G, "/notifications"): ("core.notifications:read",),
    (_P, "/notifications/read"): ("core.notifications:read",),
    (_P, "/messages"): ("core.messages:write",),
    (_G, "/messages/{message_id}"): ("core.messages:read",),
    (_P, "/inbound-addresses"): ("core.messages:write",),
    # files and documents
    (_P, "/files"): ("core.files:write",),
    (_P, "/files/direct"): ("core.files:write",),
    (_P, "/files/scan"): ("core.files:write",),
    (_U, "/files/{file_id}/content"): PUBLIC,  # a signed upload URL is the credential
    (_G, "/files/{file_id}/content"): ("core.files:read",),  # or a signed download URL
    (_G, "/files/{file_id}"): ("core.files:read",),
    (_G, "/files/{file_id}/url"): ("core.files:read",),
    (_G, "/files/{file_id}/text"): ("core.files:read",),
    (_D, "/files/{file_id}"): ("core.files:write",),
    (_P, "/documents/parse"): ("core.documents:use",),
    (_P, "/documents/text"): ("core.documents:use",),
    (_P, "/documents/render"): ("core.documents:use",),
    # marketplace, hires and hand-offs
    (_P, "/jobs"): ("core.jobs:write",),
    (_G, "/jobs/{job_id}"): ("core.jobs:read",),
    (_X, "/jobs/{job_id}"): ("core.jobs:write",),
    (_G, "/search/jobs"): ("core.jobs:read",),
    (_G, "/job-search"): ("core.jobs:read",),
    (_G, "/job-search/sources"): ("core.jobs:read",),
    (_P, "/job-search/filters"): ("core.ai:use",),
    (_G, "/job-search/boards"): ("core.workspace:read",),
    (_P, "/job-search/boards"): ("core.workspace:write",),
    (_D, "/job-search/boards/{board_id}"): ("core.workspace:write",),
    (_G, "/job-search/saved"): ("core.workspace:read",),
    (_P, "/job-search/saved"): ("core.workspace:write",),
    (_U, "/job-search/saved/{search_id}"): ("core.workspace:write",),
    (_D, "/job-search/saved/{search_id}"): ("core.workspace:write",),
    (_G, "/job-search/channels"): ("core.workspace:read",),
    (_P, "/job-search/channels"): ("core.workspace:write",),
    (_D, "/job-search/channels/{channel_id}"): ("core.workspace:write",),
    (_D, "/job-search/channels/{channel_id}/jobs/{message_id}"): ("core.workspace:write",),
    (_P, "/job-search/import"): ("core.workspace:write",),
    (_G, "/job-search/imported"): ("core.workspace:read",),
    (_P, "/job-search/imported"): ("core.workspace:write",),
    (_U, "/job-search/imported/{job_id}"): ("core.workspace:write",),
    (_D, "/job-search/imported/{job_id}"): ("core.workspace:write",),
    (_P, "/applications"): ("core.applications:write",),
    (_G, "/applications/{application_id}"): ("core.applications:read",),
    (_P, "/applications/{application_id}/status"): ("core.applications:write",),
    (_U, "/hires/{ref_id}"): ("core.hires:write",),
    (_G, "/products/{product}/hires/{ref_id}"): ("core.hires:read",),
    (_P, "/products/{product}/handoffs"): ("core.handoffs:write",),
    (_G, "/handoffs/{handoff_id}"): ("core.handoffs:read",),
    # outreach and the talent network
    (_P, "/sequences"): ("core.outreach:write",),
    (_G, "/sequences/{sequence_id}"): ("core.outreach:read",),
    (_X, "/sequences/{sequence_id}"): ("core.outreach:write",),
    (_P, "/sequences/{sequence_id}/enrollments/{enrollment_id}/stop"): ("core.outreach:write",),
    (_P, "/sequences/{sequence_id}/enrollments/{enrollment_id}/resume"): ("core.outreach:write",),
    (_P, "/suppressions"): ("core.outreach:write",),
    (_P, "/skills/normalize"): ("core.talent:read",),
    (_G, "/search/talent"): ("core.talent:read",),
    (_G, "/profiles/{profile_id}"): ("core.talent:read",),
    # integrations, calendar and webhooks
    (_G, "/connections"): ("core.connections:read",),
    (_P, "/connections"): ("core.connections:write",),
    (_D, "/connections/{connection_id}"): ("core.connections:write",),
    (_P, "/connectors/zoom/availability"): ("core.connectors:use",),
    (_P, "/connectors/zoom/create_meeting"): ("core.connectors:use",),
    (_P, "/connectors/zoom/cancel_meeting"): ("core.connectors:use",),
    (_P, "/connectors/calendar/free_busy"): ("core.connectors:use",),
    (_P, "/connectors/{connection_id}/messages"): ("core.connectors:use",),
    (_P, "/connectors/{connection_id}/replies"): ("core.connectors:use",),
    (_P, "/connectors/{connection_id}/callback-answers"): ("core.connectors:use",),
    (_P, "/connectors/{connection_id}/files"): ("core.connectors:use", "core.files:write"),
    (_P, "/messenger/hook/ping"): ("core.connections:write",),
    (_G, "/messenger/hook/pings/{ping_id}"): ("core.connections:read",),
    (_P, "/connectors/{provider}/{action}"): ("core.connectors:use",),
    (_G, "/calendar/availability"): ("core.calendar:read",),
    (_U, "/calendar/availability"): ("core.calendar:write",),
    **{
        (method, f"/{alias}{tail}"): scopes
        for alias in ("webhooks", "webhook-subscriptions")
        for method, tail, scopes in (
            (_G, "", ("core.webhooks:read",)),
            (_P, "", ("core.webhooks:write",)),
            (_X, "/{sub_id}", ("core.webhooks:write",)),
            (_D, "/{sub_id}", ("core.webhooks:write",)),
            (_P, "/{sub_id}/test", ("core.webhooks:write",)),
        )
    },
    (_P, "/webhook-subscriptions/{sub_id}/rotate-secret"): ("core.webhooks:write",),
    (_G, "/webhook-subscriptions/{sub_id}/deliveries"): ("core.webhooks:read",),
    # reference data and audit
    (_G, "/reference/holidays"): ("core.reference:read",),
    (_G, "/reference/labor-law/packs"): ("core.reference:read",),
    (_G, "/reference/labor-law/packs/{version}"): ("core.reference:read",),
    (_P, "/reference/labor-law/packs"): ("core.admin",),
    (_P, "/audit/events"): ("core.audit:write",),
    (_G, "/audit/events"): ("core.audit:read",),
    (_P, "/audit"): ("core.audit:write",),
    # AI layer
    (_U, "/ai/prompts/{prompt_id:path}"): ("core.ai:write",),
    (_G, "/ai/prompts/{prompt_id:path}"): ("core.ai:read",),
    (_P, "/ai/chat/completions"): ("core.ai:use",),
    (_P, "/ai/openai/free/v1/chat/completions"): ("core.ai:use",),
    (_P, "/ai/openai/v1/chat/completions"): ("core.ai:use",),
    (_G, "/ai/openai/v1/models"): ("core.ai:use",),
    (_P, "/ai/completions"): ("core.ai:use",),
    (_P, "/ai/assist"): ("core.ai:use",),
    (_P, "/ai/classify"): ("core.ai:use",),
    (_P, "/ai/refine"): ("core.ai:use",),
    (_P, "/ai/embeddings"): ("core.ai:use",),
    (_P, "/ai/rerank"): ("core.ai:use",),
    (_P, "/ai/audio/transcriptions"): ("core.ai:use",),
    (_P, "/match/score"): ("core.ai:use",),
    # approvals, policies and agents
    (_P, "/approvals"): ("core.approvals:write",),
    (_G, "/approvals"): ("core.approvals:read",),
    (_G, "/approvals/{approval_id}"): ("core.approvals:read",),
    (_P, "/approvals/{approval_id}/invitation-preview"): ("core.approvals:write",),
    (_P, "/approvals/{approval_id}/decision"): ("core.approvals:write",),
    (_P, "/approvals/{approval_id}/outcome"): ("core.approvals:write",),
    (_U, "/approvals/{approval_id}/outcome"): ("core.approvals:write",),
    (_P, "/policies/check"): ("core.approvals:read",),
    (_G, "/agents/definitions"): ("core.agents:read",),
    (_P, "/agents/runs"): ("core.agents:write",),
    (_P, "/copilot/runs"): ("core.agents:write",),
    (_G, "/copilot/runs/{run_id}"): ("core.agents:read",),
    (_P, "/copilot/runs/{run_id}/decisions"): ("core.agents:write", "core.approvals:write"),
    (_G, "/agents/runs"): ("core.agents:read",),
    (_G, "/agents/runs/{run_id}"): ("core.agents:read",),
    (_X, "/agents/runs/{run_id}"): ("core.agents:write",),
    (_U, "/agents/runs/{run_id}/title"): ("core.agents:write",),
    (_P, "/agents/runs/{run_id}/cancel"): ("core.agents:write",),
    (_P, "/agents/runs/{run_id}/messages"): ("core.agents:write",),
    (_G, "/agents/runs/{run_id}/steps"): ("core.agents:read",),
    (_G, "/agents/runs/{run_id}/stream"): ("core.agents:read",),
    (_G, "/agents/ledger"): ("core.agents:read",),
    (_P, "/agents/ledger"): ("core.agents:write",),
    (_G, "/agents/memory"): ("core.agents:read",),
    (_P, "/agents/memory"): ("core.agents:write",),
    (_U, "/agents/memory"): ("core.agents:write",),
    (_D, "/agents/memory/{item_id}"): ("core.agents:write",),
    (_G, "/agents/autonomy-profiles"): ("core.agents:read",),
    (_U, "/agents/autonomy-profiles/{agent}"): ("core.agents:write",),
    # the workspace an organization sets up for itself
    (_G, "/workspace/ai-guide"): ("core.workspace:read",),
    (_U, "/workspace/ai-guide"): ("core.workspace:write",),
    (_G, "/workspace/deliveries"): ("core.workspace:read",),
    (_P, "/workspace/deliveries/{delivery_id}/retry"): ("core.workspace:write",),
    (_G, "/workspace/automations"): ("core.workspace:read",),
    (_P, "/workspace/automations"): ("core.workspace:write",),
    (_G, "/workspace/automations/triggers"): ("core.workspace:read",),
    (_P, "/workspace/automations/trial"): ("core.workspace:read",),
    (_U, "/workspace/automations/{automation_id}"): ("core.workspace:write",),
    (_P, "/workspace/automations/{automation_id}/status"): ("core.workspace:write",),
    (_D, "/workspace/automations/{automation_id}"): ("core.workspace:write",),
    (_G, "/workspace/automations/{automation_id}/runs"): ("core.workspace:read",),
    (_G, "/workspace/agents"): ("core.workspace:read",),
    (_P, "/workspace/agents"): ("core.workspace:write",),
    (_U, "/workspace/agents/{agent_id}"): ("core.workspace:write",),
    (_P, "/workspace/agents/{agent_id}/status"): ("core.workspace:write",),
    (_D, "/workspace/agents/{agent_id}"): ("core.workspace:write",),
    (_G, "/workspace/home"): ("core.workspace:read",),
    (_U, "/workspace/home/layout"): ("core.workspace:write",),
    (_G, "/workspace/briefs"): ("core.workspace:read",),
    (_G, "/workspace/search"): ("core.workspace:read",),
    (_G, "/workspace/prompts"): ("core.workspace:read",),
    (_P, "/workspace/prompts"): ("core.workspace:write",),
    (_U, "/workspace/prompts/{prompt_id}"): ("core.workspace:write",),
    (_G, "/workspace/ai-usage"): ("core.workspace:read",),
    (_G, "/workspace/health"): ("core.workspace:read",),
    (_G, "/workspace/access"): ("core.workspace:read",),
    (_U, "/workspace/access"): ("core.workspace:write",),
    (_G, "/workspace/export"): ("core.workspace:write",),
    # sandboxes
    (_P, "/sandboxes"): ("core.sandboxes:write",),
    (_G, "/sandboxes"): ("core.sandboxes:read",),
    (_G, "/sandboxes/{sandbox_id}"): ("core.sandboxes:read",),
    (_P, "/sandboxes/run"): ("core.sandboxes:write",),
    (_P, "/sandboxes/{sandbox_id}/exec"): ("core.sandboxes:write",),
    (_U, "/sandboxes/{sandbox_id}/files"): ("core.sandboxes:write",),
    (_G, "/sandboxes/{sandbox_id}/files"): ("core.sandboxes:read",),
    (_D, "/sandboxes/{sandbox_id}"): ("core.sandboxes:write",),
}

ROUTE_SCOPES: Final[dict[tuple[str, str], tuple[str, ...]]] = {
    (method, PREFIX + path): scopes for (method, path), scopes in _TABLE.items()
}
# the same keyed by OpenAPI's path (``{prompt_id}`` for ``{prompt_id:path}``)
_DOCUMENTED: Final = {
    (method, re.sub(r"\{(\w+):\w+\}", r"{\1}", path)): scopes
    for (method, path), scopes in ROUTE_SCOPES.items()
}
# routes where a signed link (exp/sig) takes the place of a token
SIGNED: Final = frozenset({("GET", f"{PREFIX}/files/{{file_id}}/content")})


def required(method: str, path: str) -> tuple[str, ...] | None:
    """The scopes a route needs (``()`` for a public route), or None for a route the table does
    not know, which callers refuse."""
    return ROUTE_SCOPES.get(("GET" if method == "HEAD" else method, path))


def implied(scope: str) -> set[str]:
    """``scope`` and what it includes (``core.jobs:write`` includes ``core.jobs:read``)."""
    out = {scope}
    head, _, action = scope.rpartition(":")
    if head and action == "write":
        out.add(f"{head}:read")
    return out


def held(scopes: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for scope in scopes:
        out |= implied(scope)
    return out


def missing(needed: Iterable[str], scopes: Iterable[str]) -> list[str]:
    have = held(scopes)
    return [s for s in needed if s not in have]


def catalog() -> dict[str, dict[str, str]]:
    """Core's scopes in the shape :func:`resana_core.services.oauth.known_scopes` serves."""
    return {
        name: {
            "name": name,
            "description_en": en,
            "description_fa": fa,
            "product": "core",
            **({"staff_only": "true"} if name in STAFF_ONLY else {}),
        }
        for name, (en, fa) in CORE_SCOPES.items()
    }


def listed(patterns: Iterable[str]) -> list[str]:
    """The core scopes a client's manifest ``scopes`` names, in catalog order. Core scopes are
    listed by name; a pattern such as ``core.*`` lists none."""
    names = set(patterns)
    return [s for s in CORE_SCOPES if s in names]


def may_hold(scope: str, patterns: Iterable[str]) -> bool:
    """Whether a client listing ``patterns`` may be granted the core ``scope`` (a listed scope,
    or the ``:read`` a listed ``:write`` includes)."""
    return scope in CORE_SCOPES and scope in held(listed(patterns))


def defaults(patterns: Iterable[str]) -> list[str]:
    """The core scopes a client gets without naming any: those it lists, but never a staff-only
    one, which a request must name."""
    return [s for s in listed(patterns) if s not in STAFF_ONLY]


def named(scopes: Iterable[str]) -> bool:
    """Whether a token request names a core scope itself (it then gets those, not the defaults)."""
    return any(s in CORE_SCOPES for s in scopes)


def with_defaults(scopes: list[str], patterns: Iterable[str]) -> list[str]:
    """``scopes`` plus the client's default core scopes when ``scopes`` names none."""
    if named(scopes):
        return scopes
    return list(dict.fromkeys([*scopes, *defaults(patterns)]))


def security(method: str, path: str) -> list[dict[str, list[str]]] | None:
    """The OpenAPI security requirement of a Platform API operation (None outside the table)."""
    needed = _DOCUMENTED.get((method, path))
    if needed is None:
        return None
    if not needed:
        return []
    requirement = {"oauth2": list(needed)}
    return [{}, requirement] if (method, path) in SIGNED else [requirement]


def openapi(document: dict[str, Any], issuer: str) -> dict[str, Any]:
    """Adds Core's OAuth 2.0 scheme (every Core scope) and each Platform API operation's scopes
    to a generated OpenAPI document."""
    base = issuer.rstrip("/")
    names = {name: en for name, (en, _) in CORE_SCOPES.items()}
    components = document.setdefault("components", {})
    components.setdefault("securitySchemes", {})["oauth2"] = {
        "type": "oauth2",
        "description": "Core access tokens. A token needs every scope its operation lists; "
        "`:write` includes `:read` of the same resource.",
        "flows": {
            "authorizationCode": {
                "authorizationUrl": f"{base}/oauth/authorize",
                "tokenUrl": f"{base}/oauth/token",
                "refreshUrl": f"{base}/oauth/token",
                "scopes": names,
            },
            "clientCredentials": {"tokenUrl": f"{base}/oauth/token", "scopes": names},
        },
    }
    for path, item in document.get("paths", {}).items():
        for method, operation in item.items():
            if not isinstance(operation, dict):
                continue
            requirement = security(method.upper(), path)
            if requirement is not None:
                operation["security"] = requirement
    return document
