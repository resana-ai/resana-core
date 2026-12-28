# رسانا · رابط‌ها

[معرفی](index.md) · [امکانات](features.md) · [دستیار و عامل‌ها](agents.md) · **رابط‌ها** · [راه‌اندازی](deployment.md) · [همهٔ محصولات](products.md) · [English](../en/interfaces.md)

کادر پروندهٔ درخواست، معرف معرفی‌ها و پذیرا شروع همکاری را نگه می‌دارند. هویت، رضایت، اجرای ابزار و انتقال بین فضاها در هسته ثبت می‌شود.

<p align="center"><img src="../figures/connections.svg" alt="اتصال و تبادل رویداد" width="496"></p>

برای هر درخواست از نشانی سرویس همان محیط و توکن مختص مخاطب آن استفاده کنید. الگوی مسیر را با شناسهٔ پروندهٔ مجاز پر کنید. روش، پارامترها و پاسخ را در مرجع تعاملی بخوانید.

[مرجع تعاملی](../../../src/resana_core/web/static/reference/index.html) · [اتصال‌ها](../../explore.html?lang=fa#connections) · [فیلتر ابزارها](../../explore.html?lang=fa#tools)

## دامنه‌های دسترسی

خط تیره یعنی این ویژگی در شرح عمومی آن دامنه ثبت نشده است. مجوز مؤثر را در نشست جاری بررسی کنید.

| دامنه | کاربرد | دستیار | فقط کارکنان |
| --- | --- | --- | --- |
| `core.realtime:read` | خواندن جلسات و متن مصاحبه‌ها | — | — |
| `core.realtime:write` | مدیریت جلسات مصاحبه | — | — |
| `core.me:read` | خواندن حساب رسانای شما | — | — |
| `core.me:write` | تغییر حساب رسانای شما | — | — |
| `core.network_profile:write` | ویرایش، انتشار یا حذف نمایهٔ شما در شبکهٔ استعدادها | — | — |
| `core.people:read` | خواندن مشخصات حساب افراد | — | — |
| `core.orgs:read` | خواندن سازمان‌ها و اعضای آن‌ها | — | — |
| `core.orgs:write` | ساختن و مدیریت سازمان‌های شما | — | — |
| `core.admin` | مدیریت کارکنان رسانا | — | بله |
| `core.authz:read` | بررسی دسترسی‌ها | — | — |
| `core.authz:write` | تعیین اینکه چه کسی به چه چیزی دسترسی دارد | — | — |
| `core.otp:write` | ارسال و بررسی کدهای یک‌بارمصرف | — | — |
| `core.grants:read` | بررسی رضایت‌نامه‌ها | — | — |
| `core.grants:write` | ثبت و لغو رضایت‌نامه‌ها | — | — |
| `core.dsr:write` | خبر دادن نتیجهٔ درخواست دریافت یا حذف داده | — | — |
| `core.billing:read` | خواندن پلن‌ها و سقف مصرف | — | — |
| `core.billing:write` | ثبت مصرف و شروع پرداخت | — | — |
| `core.products:read` | خواندن فهرست محصولات | — | — |
| `core.products:write` | ثبت محصول | — | — |
| `core.notifications:read` | خواندن اعلان‌های شما | — | — |
| `core.notifications:write` | ارسال اعلان | — | — |
| `core.messages:read` | خواندن وضعیت و پاسخ پیام‌ها | — | — |
| `core.messages:write` | ارسال ایمیل و پیامک | — | — |
| `core.files:read` | خواندن فایل‌ها | — | — |
| `core.files:write` | آپلود و حذف فایل‌ها | — | — |
| `core.documents:use` | خواندن و ساختن سندها | — | — |
| `core.ai:use` | استفاده از هوش مصنوعی رسانا | — | — |
| `core.ai:read` | خواندن دستورهای آماده | — | — |
| `core.ai:write` | ثبت دستور آماده | — | — |
| `core.approvals:read` | خواندن درخواست‌های تأیید | — | — |
| `core.approvals:write` | فرستادن درخواست تأیید و تصمیم دربارهٔ آن | — | — |
| `core.workspace:read` | خواندن کارها، دستورهای آماده، خودکارسازی‌ها و راهنمای هوش مصنوعی | — | — |
| `core.workspace:write` | تنظیم خودکارسازی‌ها، دستیارها و دستورهای آماده | — | — |
| `core.agents:read` | دیدن کارهای دستیارها | — | — |
| `core.agents:write` | سپردن کار به دستیارها و هدایت آن‌ها | — | — |
| `core.sandboxes:read` | دیدن محیط‌های امن اجرای کد | — | — |
| `core.sandboxes:write` | اجرای کد در محیط امن | — | — |
| `core.connections:read` | خواندن حساب‌های متصل | — | — |
| `core.connections:write` | اتصال و قطع حساب‌ها | — | — |
| `core.connectors:use` | انجام کار با حساب‌های متصل | — | — |
| `core.webhooks:read` | خواندن وب‌هوک‌ها | — | — |
| `core.webhooks:write` | مدیریت وب‌هوک‌ها | — | — |
| `core.pipeline:read` | خواندن آمار استخدام تیم | — | — |
| `core.jobs:read` | جست‌وجو و خواندن آگهی‌های بازار کار | — | — |
| `core.jobs:write` | انتشار و بستن آگهی‌های بازار کار | — | — |
| `core.apply:write` | ارسال درخواست شغلی پس از بازبینی شما | — | — |
| `core.applications:read` | خواندن درخواست‌های شغلی | — | — |
| `core.applications:write` | ارسال و به‌روزرسانی درخواست‌های شغلی | — | — |
| `core.hires:read` | خواندن استخدام‌های ثبت‌شده | — | — |
| `core.hires:write` | ثبت استخدام | — | — |
| `core.handoffs:read` | دریافت چیزهایی که محصول دیگر می‌فرستد | — | — |
| `core.handoffs:write` | انتقال فایل به محصول دیگر | — | — |
| `core.outreach:read` | خواندن پیام‌های مرحله‌به‌مرحله | — | — |
| `core.outreach:write` | فرستادن پیام‌های مرحله‌به‌مرحله | — | — |
| `core.talent:read` | جست‌وجوی شبکهٔ استعدادها | — | — |
| `core.calendar:read` | خواندن زمان‌های آزاد شما | — | — |
| `core.calendar:write` | تغییر زمان‌های آزاد شما | — | — |
| `core.reference:read` | خواندن فهرست شهرها، مهارت‌ها و مانند آن | — | — |
| `core.audit:read` | دیدن سابقهٔ تغییرها | — | — |
| `core.audit:write` | ثبت در سابقهٔ تغییرها | — | — |

## ابزارهای MCP

<p align="center"><img src="../figures/tools.svg" alt="گردش کار و ابزارها" width="496"></p>

ردیف‌ها کلاس هر ابزار را نشان می‌دهند. برای هر تغییر ابتدا سیاست همان ابزار و مراحل تأیید را بخوانید.

| ابزار | نوع | نیاز به فعال‌سازی در مرجع |
| --- | --- | --- |
| `core.change_member_role` | `critical` | خیر |
| `core.connect_job_channel` | `critical` | خیر |
| `core.stop_job_channel` | `critical` | خیر |
| `core.invite_member` | `outward` | خیر |
| `core.market_research` | `outward` | خیر |
| `core.read_job_link` | `outward` | خیر |
| `core.save_imported_job` | `outward` | خیر |
| `core.company_guide` | `read` | خیر |
| `core.find_jobs` | `read` | خیر |
| `core.find_tools` | `read` | خیر |
| `core.get_agent_run` | `read` | خیر |
| `core.get_profile` | `read` | خیر |
| `core.hiring_overview` | `read` | خیر |
| `core.list_agent_actions` | `read` | خیر |
| `core.list_agent_runs` | `read` | خیر |
| `core.list_approvals` | `read` | خیر |
| `core.list_automation_runs` | `read` | خیر |
| `core.list_automation_triggers` | `read` | خیر |
| `core.list_automations` | `read` | خیر |
| `core.list_briefs` | `read` | خیر |
| `core.list_company_agents` | `read` | خیر |
| `core.list_connections` | `read` | خیر |
| `core.list_contact_requests` | `read` | خیر |
| `core.list_data_requests` | `read` | خیر |
| `core.list_deliveries` | `read` | خیر |
| `core.list_imported_jobs` | `read` | خیر |
| `core.list_job_alerts` | `read` | خیر |
| `core.list_job_boards` | `read` | خیر |
| `core.list_job_channels` | `read` | خیر |
| `core.list_job_sources` | `read` | خیر |
| `core.list_members` | `read` | خیر |
| `core.list_memories` | `read` | خیر |
| `core.list_notifications` | `read` | خیر |
| `core.list_products` | `read` | خیر |
| `core.list_saved_prompts` | `read` | خیر |
| `core.match_score` | `read` | خیر |
| `core.my_work` | `read` | خیر |
| `core.open_page` | `read` | خیر |
| `core.recall` | `read` | خیر |
| `core.request_approval` | `read` | خیر |
| `core.run_code` | `read` | خیر |
| `core.search_jobs` | `read` | خیر |
| `core.search_talent` | `read` | خیر |
| `core.search_workspace` | `read` | خیر |
| `core.show_access_rules` | `read` | خیر |
| `core.show_ai_usage` | `read` | خیر |
| `core.show_connection_health` | `read` | خیر |
| `core.show_free_hours` | `read` | خیر |
| `core.show_notice_settings` | `read` | خیر |
| `core.show_talent_profile` | `read` | خیر |
| `core.try_automation` | `read` | خیر |
| `core.whoami` | `read` | خیر |
| `core.add_job_board` | `write` | خیر |
| `core.arrange_home` | `write` | خیر |
| `core.change_notice_settings` | `write` | خیر |
| `core.create_job_alert` | `write` | خیر |
| `core.delete_job_alert` | `write` | خیر |
| `core.forget` | `write` | خیر |
| `core.mark_notifications_read` | `write` | خیر |
| `core.propose_automation` | `write` | خیر |
| `core.remember` | `write` | خیر |
| `core.remove_imported_job` | `write` | خیر |
| `core.remove_job_board` | `write` | خیر |
| `core.set_free_hours` | `write` | خیر |
| `core.start_agent_run` | `write` | خیر |
| `core.stop_agent_run` | `write` | خیر |
| `core.update_job_alert` | `write` | خیر |

## رویدادها

| مسیر | نام‌های ثبت‌شده |
| --- | --- |
| انتشار | `core.agent.run_completed`, `core.ai.budget_exceeded`, `core.application.created`, `core.application.status_changed`, `core.application.withdrawn`, `core.approval.decided`, `core.approval.requested`, `core.automation.fired`, `core.calendar.changed`, `core.company.updated`, `core.company.verified`, `core.connection.created`, `core.connection.failed`, `core.connection.revoked`, `core.consent.granted`, `core.consent.revoked`, `core.contact.requested`, `core.contact.unsubscribed`, `core.document.parsed`, `core.document.rendered`, `core.dsr.requested`, `core.entitlement.changed`, `core.file.scanned`, `core.handoff.created`, `core.hire.recorded`, `core.invoice.paid`, `core.job.closed`, `core.job.published`, `core.job.updated`, `core.member.added`, `core.member.removed`, `core.member.role_changed`, `core.message.delivered`, `core.message.failed`, `core.message.inbound_email`, `core.message.received`, `core.messenger.update_dead_lettered`, `core.messenger.update_received`, `core.org.closed`, `core.org.created`, `core.product.installed`, `core.product.registered`, `core.product.uninstalled`, `core.profile.deleted`, `core.profile.visibility_changed`, `core.realtime.session_ended`, `core.realtime.session_started`, `core.realtime.transcript_ready`, `core.reference.released`, `core.subscription.changed`, `core.user.created`, `core.user.deleted`, `core.user.invited`, `core.user.updated` |
| مصرف | — |
| وب‌هوک | — |

پیش از تکرار تحویل، شناسهٔ رویداد و وضعیت مقصد را با هم ببینید. مشخصات یک رویداد به معنای وجود اتصال فعال در محیط شما نیست.

## عملیات HTTP

| روش | مسیر | عنوان در قرارداد |
| --- | --- | --- |
| `GET` | `/.well-known/jwks.json` | Jwks |
| `GET` | `/.well-known/oauth-authorization-server` | Discovery |
| `GET` | `/.well-known/openid-configuration` | Discovery |
| `GET` | `/oauth/authorize` | Authorize |
| `POST` | `/oauth/consent` | Consent |
| `POST` | `/oauth/introspect` | Introspect |
| `GET` | `/oauth/jwks` | Jwks |
| `GET` | `/oauth/logout` | Logout |
| `POST` | `/oauth/register` | Register |
| `POST` | `/oauth/revoke` | Revoke |
| `POST` | `/oauth/token` | Token |
| `GET` | `/oauth/userinfo` | Userinfo |
| `POST` | `/oauth/userinfo` | Userinfo |
| `POST` | `/platform/v1/admin/orgs/{org_id}/verification` | Decide Org Verification |
| `GET` | `/platform/v1/agents/autonomy-profiles` | List Profiles |
| `PUT` | `/platform/v1/agents/autonomy-profiles/{agent}` | Set Profile |
| `GET` | `/platform/v1/agents/definitions` | List Definitions |
| `GET` | `/platform/v1/agents/ledger` | List Ledger |
| `POST` | `/platform/v1/agents/ledger` | Add Ledger |
| `GET` | `/platform/v1/agents/memory` | List Memory |
| `POST` | `/platform/v1/agents/memory` | Add Memory |
| `PUT` | `/platform/v1/agents/memory` | Add Memory |
| `DELETE` | `/platform/v1/agents/memory/{item_id}` | Delete Memory |
| `GET` | `/platform/v1/agents/runs` | List Runs |
| `POST` | `/platform/v1/agents/runs` | Start Run |
| `GET` | `/platform/v1/agents/runs/{run_id}` | Get Run |
| `PATCH` | `/platform/v1/agents/runs/{run_id}` | Update Run |
| `POST` | `/platform/v1/agents/runs/{run_id}/cancel` | Cancel Run |
| `POST` | `/platform/v1/agents/runs/{run_id}/messages` | Post Message |
| `GET` | `/platform/v1/agents/runs/{run_id}/steps` | List Steps |
| `GET` | `/platform/v1/agents/runs/{run_id}/stream` | Stream Run |
| `PUT` | `/platform/v1/agents/runs/{run_id}/title` | Rename Run |
| `POST` | `/platform/v1/ai/assist` | Assist Page |
| `POST` | `/platform/v1/ai/audio/transcriptions` | Transcriptions |
| `POST` | `/platform/v1/ai/chat/completions` | Chat Completions |
| `POST` | `/platform/v1/ai/classify` | Classify Items |
| `POST` | `/platform/v1/ai/completions` | Completions |
| `POST` | `/platform/v1/ai/embeddings` | Embeddings |
| `POST` | `/platform/v1/ai/openai/free/v1/chat/completions` | Free Text |
| `POST` | `/platform/v1/ai/openai/v1/chat/completions` | Openai Chat |
| `GET` | `/platform/v1/ai/openai/v1/models` | Openai Models |
| `GET` | `/platform/v1/ai/prompts/{prompt_id}` | Get Prompt |
| `PUT` | `/platform/v1/ai/prompts/{prompt_id}` | Register Prompt |
| `POST` | `/platform/v1/ai/refine` | Refine Text |
| `POST` | `/platform/v1/ai/rerank` | Rerank |
| `POST` | `/platform/v1/applications` | Create Application |
| `GET` | `/platform/v1/applications/{application_id}` | Get Application |
| `POST` | `/platform/v1/applications/{application_id}/status` | Application Status |
| `GET` | `/platform/v1/approvals` | List Approvals |
| `POST` | `/platform/v1/approvals` | Request Approval |
| `GET` | `/platform/v1/approvals/{approval_id}` | Get Approval |
| `POST` | `/platform/v1/approvals/{approval_id}/decision` | Decide Approval |
| `POST` | `/platform/v1/approvals/{approval_id}/invitation-preview` | Invitation Preview |
| `POST` | `/platform/v1/approvals/{approval_id}/outcome` | Approval Outcome |
| `PUT` | `/platform/v1/approvals/{approval_id}/outcome` | Approval Outcome |
| `POST` | `/platform/v1/audit` | Audit Batch |
| `GET` | `/platform/v1/audit/events` | Audit Events |
| `POST` | `/platform/v1/audit/events` | Audit Event |
| `POST` | `/platform/v1/authz/check` | Authz Check |
| `DELETE` | `/platform/v1/authz/relations` | Delete Relations |
| `POST` | `/platform/v1/authz/relations` | Write Relations |
| `GET` | `/platform/v1/calendar/availability` | My Availability |
| `PUT` | `/platform/v1/calendar/availability` | Set Availability |
| `GET` | `/platform/v1/capabilities` | Capabilities |
| `POST` | `/platform/v1/checkout-sessions` | Checkout Session |
| `GET` | `/platform/v1/checkout-sessions/{payment_id}` | Checkout Receipt |
| `GET` | `/platform/v1/connections` | List Connections |
| `POST` | `/platform/v1/connections` | Create Connection |
| `DELETE` | `/platform/v1/connections/{connection_id}` | Delete Connection |
| `POST` | `/platform/v1/connectors/calendar/free_busy` | Free Busy |
| `POST` | `/platform/v1/connectors/zoom/availability` | Zoom Availability |
| `POST` | `/platform/v1/connectors/zoom/cancel_meeting` | Zoom Cancel |
| `POST` | `/platform/v1/connectors/zoom/create_meeting` | Zoom Create |
| `POST` | `/platform/v1/connectors/{connection_id}/callback-answers` | Bot Callback Answer |
| `POST` | `/platform/v1/connectors/{connection_id}/files` | Bot File |
| `POST` | `/platform/v1/connectors/{connection_id}/messages` | Connection Message |
| `POST` | `/platform/v1/connectors/{connection_id}/replies` | Bot Reply |
| `POST` | `/platform/v1/connectors/{provider}/{action}` | Connector |
| `POST` | `/platform/v1/copilot/runs` | Start Panel Run |
| `GET` | `/platform/v1/copilot/runs/{run_id}` | Get Panel Run |
| `POST` | `/platform/v1/copilot/runs/{run_id}/decisions` | Decide Panel Run |
| `POST` | `/platform/v1/documents/parse` | Parse |
| `POST` | `/platform/v1/documents/render` | Render |
| `POST` | `/platform/v1/documents/text` | Document Text |
| `POST` | `/platform/v1/dsr/{dsr_id}/result` | Dsr Result |
| `GET` | `/platform/v1/entitlements` | Entitlements |
| `POST` | `/platform/v1/files` | Create File |
| `POST` | `/platform/v1/files/direct` | Upload Direct |
| `POST` | `/platform/v1/files/scan` | Scan File |
| `DELETE` | `/platform/v1/files/{file_id}` | Delete File |
| `GET` | `/platform/v1/files/{file_id}` | File Info |
| `GET` | `/platform/v1/files/{file_id}/content` | Download |
| `PUT` | `/platform/v1/files/{file_id}/content` | Upload |
| `GET` | `/platform/v1/files/{file_id}/text` | File Text |
| `GET` | `/platform/v1/files/{file_id}/url` | File Url |
| `POST` | `/platform/v1/grants` | Create Grant |
| `GET` | `/platform/v1/grants/check` | Check Grant |
| `DELETE` | `/platform/v1/grants/{grant_id}` | Revoke Grant |
| `GET` | `/platform/v1/handoffs/{handoff_id}` | Claim Handoff |
| `PUT` | `/platform/v1/hires/{ref_id}` | Put Hire |
| `POST` | `/platform/v1/inbound-addresses` | Inbound |
| `GET` | `/platform/v1/job-search` | Search |
| `GET` | `/platform/v1/job-search/boards` | Boards |
| `POST` | `/platform/v1/job-search/boards` | Add Board |
| `DELETE` | `/platform/v1/job-search/boards/{board_id}` | Remove Board |
| `GET` | `/platform/v1/job-search/channels` | Channels |
| `POST` | `/platform/v1/job-search/channels` | Connect Channel |
| `DELETE` | `/platform/v1/job-search/channels/{channel_id}` | Stop Channel |
| `DELETE` | `/platform/v1/job-search/channels/{channel_id}/jobs/{message_id}` | End Channel Job |
| `POST` | `/platform/v1/job-search/filters` | Filters |
| `POST` | `/platform/v1/job-search/import` | Import Job |
| `GET` | `/platform/v1/job-search/imported` | Imported |
| `POST` | `/platform/v1/job-search/imported` | Keep |
| `DELETE` | `/platform/v1/job-search/imported/{job_id}` | Drop |
| `PUT` | `/platform/v1/job-search/imported/{job_id}` | Correct |
| `GET` | `/platform/v1/job-search/saved` | Saved |
| `POST` | `/platform/v1/job-search/saved` | Save |
| `DELETE` | `/platform/v1/job-search/saved/{search_id}` | Forget |
| `PUT` | `/platform/v1/job-search/saved/{search_id}` | Change |
| `GET` | `/platform/v1/job-search/sources` | Sources |
| `POST` | `/platform/v1/jobs` | Upsert Job |
| `GET` | `/platform/v1/jobs/{job_id}` | Get Job |
| `PATCH` | `/platform/v1/jobs/{job_id}` | Patch Job |
| `POST` | `/platform/v1/match/score` | Match |
| `GET` | `/platform/v1/me` | Me |
| `GET` | `/platform/v1/me/application-resume` | Application Resume |
| `POST` | `/platform/v1/me/applications` | Submit Reviewed Application |
| `GET` | `/platform/v1/me/contact-requests` | My Contact Requests |
| `POST` | `/platform/v1/me/contact-requests/{request_id}/decision` | Decide Contact Request |
| `GET` | `/platform/v1/me/dsr` | My Dsr List |
| `POST` | `/platform/v1/me/dsr` | My Dsr |
| `POST` | `/platform/v1/me/dsr/{dsr_id}/cancel` | Cancel My Dsr |
| `DELETE` | `/platform/v1/me/network-profile` | Delete My Profile |
| `GET` | `/platform/v1/me/network-profile` | My Profile |
| `PUT` | `/platform/v1/me/network-profile` | Put My Profile |
| `GET` | `/platform/v1/me/notice-settings` | Read |
| `PUT` | `/platform/v1/me/notice-settings` | Change |
| `GET` | `/platform/v1/me/orgs` | My Orgs |
| `POST` | `/platform/v1/me/phone` | Start Phone |
| `POST` | `/platform/v1/me/phone/verify` | Verify Phone |
| `POST` | `/platform/v1/messages` | Send Message |
| `GET` | `/platform/v1/messages/{message_id}` | Message Status |
| `POST` | `/platform/v1/messenger/hook/ping` | Ping Hook |
| `GET` | `/platform/v1/messenger/hook/pings/{ping_id}` | Hook Ping |
| `GET` | `/platform/v1/notifications` | My Notifications |
| `POST` | `/platform/v1/notifications` | Notify |
| `POST` | `/platform/v1/notifications/read` | Read Notifications |
| `POST` | `/platform/v1/orgs` | Create Org |
| `GET` | `/platform/v1/orgs/{org_id}` | Get Org |
| `POST` | `/platform/v1/orgs/{org_id}/close` | Close Org |
| `POST` | `/platform/v1/orgs/{org_id}/invitations` | Invite |
| `DELETE` | `/platform/v1/orgs/{org_id}/invitations/{invitation_id}` | Revoke Invitation |
| `GET` | `/platform/v1/orgs/{org_id}/members` | Members |
| `DELETE` | `/platform/v1/orgs/{org_id}/members/{user_id}` | Remove Member |
| `PATCH` | `/platform/v1/orgs/{org_id}/members/{user_id}` | Change Role |
| `GET` | `/platform/v1/orgs/{org_id}/members/{user_id}/product-roles` | Get Product Roles |
| `PUT` | `/platform/v1/orgs/{org_id}/members/{user_id}/product-roles` | Set Product Roles |
| `GET` | `/platform/v1/orgs/{org_id}/products` | Org Products |
| `DELETE` | `/platform/v1/orgs/{org_id}/products/{product}` | Uninstall Product |
| `PUT` | `/platform/v1/orgs/{org_id}/products/{product}` | Install Product |
| `POST` | `/platform/v1/orgs/{org_id}/subscription` | Staff Change Plan |
| `GET` | `/platform/v1/orgs/{org_id}/verification` | Org Verification |
| `POST` | `/platform/v1/orgs/{org_id}/verification` | Request Org Verification |
| `POST` | `/platform/v1/otp` | Send Otp |
| `POST` | `/platform/v1/otp/{otp_id}/verify` | Verify Otp |
| `GET` | `/platform/v1/plans` | Plans |
| `POST` | `/platform/v1/policies/check` | Check Policy |
| `GET` | `/platform/v1/products` | List Products |
| `GET` | `/platform/v1/products/{product_id}` | Get Product |
| `PUT` | `/platform/v1/products/{product_id}` | Register Product |
| `POST` | `/platform/v1/products/{product}/handoffs` | Start Handoff |
| `GET` | `/platform/v1/products/{product}/hires/{ref_id}` | Read Hire |
| `GET` | `/platform/v1/profiles/{profile_id}` | Get Profile |
| `GET` | `/platform/v1/public/orgs/{org}/appearance` | Public Org Appearance |
| `POST` | `/platform/v1/realtime/join` | Join |
| `POST` | `/platform/v1/realtime/join/preview` | Preview Join |
| `POST` | `/platform/v1/realtime/livekit/webhook` | Livekit Webhook |
| `GET` | `/platform/v1/realtime/sessions` | List Sessions |
| `POST` | `/platform/v1/realtime/sessions` | Create Session |
| `GET` | `/platform/v1/realtime/sessions/{session_id}` | Get Session |
| `POST` | `/platform/v1/realtime/sessions/{session_id}/agent-report` | Agent Report |
| `POST` | `/platform/v1/realtime/sessions/{session_id}/end` | End Session |
| `POST` | `/platform/v1/realtime/sessions/{session_id}/tokens` | Issue Token |
| `GET` | `/platform/v1/realtime/sessions/{session_id}/transcript` | Get Transcript |
| `GET` | `/platform/v1/reference/holidays` | Reference Holidays |
| `GET` | `/platform/v1/reference/labor-law/packs` | Labor Law Packs |
| `POST` | `/platform/v1/reference/labor-law/packs` | Publish Labor Law Pack |
| `GET` | `/platform/v1/reference/labor-law/packs/{version}` | Labor Law Pack |
| `GET` | `/platform/v1/sandboxes` | List Sandboxes |
| `POST` | `/platform/v1/sandboxes` | Create Sandbox |
| `POST` | `/platform/v1/sandboxes/run` | Run Once |
| `DELETE` | `/platform/v1/sandboxes/{sandbox_id}` | Stop Sandbox |
| `GET` | `/platform/v1/sandboxes/{sandbox_id}` | Get Sandbox |
| `POST` | `/platform/v1/sandboxes/{sandbox_id}/exec` | Exec Command |
| `GET` | `/platform/v1/sandboxes/{sandbox_id}/files` | Get File |
| `PUT` | `/platform/v1/sandboxes/{sandbox_id}/files` | Put Files |
| `GET` | `/platform/v1/search/jobs` | Search Jobs |
| `GET` | `/platform/v1/search/talent` | Search Talent |
| `POST` | `/platform/v1/sequences` | Create Sequence |
| `GET` | `/platform/v1/sequences/{sequence_id}` | Get Sequence |
| `PATCH` | `/platform/v1/sequences/{sequence_id}` | Patch Sequence |
| `POST` | `/platform/v1/sequences/{sequence_id}/enrollments/{enrollment_id}/resume` | Resume Enrollment |
| `POST` | `/platform/v1/sequences/{sequence_id}/enrollments/{enrollment_id}/stop` | Stop Enrollment |
| `POST` | `/platform/v1/skills/normalize` | Normalize Skills |
| `POST` | `/platform/v1/suppressions` | Suppress |
| `POST` | `/platform/v1/usage` | Usage |
| `POST` | `/platform/v1/usage/reservations` | Reserve Usage |
| `DELETE` | `/platform/v1/usage/reservations/{reservation_id}` | Give Usage Back |
| `GET` | `/platform/v1/users/{user_id}` | Get User |
| `GET` | `/platform/v1/webhook-subscriptions` | List Webhooks |
| `POST` | `/platform/v1/webhook-subscriptions` | Create Webhook |
| `DELETE` | `/platform/v1/webhook-subscriptions/{sub_id}` | Delete Webhook |
| `PATCH` | `/platform/v1/webhook-subscriptions/{sub_id}` | Update Webhook |
| `GET` | `/platform/v1/webhook-subscriptions/{sub_id}/deliveries` | Webhook Deliveries |
| `POST` | `/platform/v1/webhook-subscriptions/{sub_id}/rotate-secret` | Rotate Webhook |
| `POST` | `/platform/v1/webhook-subscriptions/{sub_id}/test` | Webhook Test |
| `GET` | `/platform/v1/webhooks` | List Webhooks |
| `POST` | `/platform/v1/webhooks` | Create Webhook |
| `DELETE` | `/platform/v1/webhooks/{sub_id}` | Delete Webhook |
| `PATCH` | `/platform/v1/webhooks/{sub_id}` | Update Webhook |
| `POST` | `/platform/v1/webhooks/{sub_id}/test` | Webhook Test |
| `GET` | `/platform/v1/workspace/access` | Get Access |
| `PUT` | `/platform/v1/workspace/access` | Put Access |
| `GET` | `/platform/v1/workspace/agents` | List Agents |
| `POST` | `/platform/v1/workspace/agents` | Create Agent |
| `DELETE` | `/platform/v1/workspace/agents/{agent_id}` | Delete Agent |
| `PUT` | `/platform/v1/workspace/agents/{agent_id}` | Update Agent |
| `POST` | `/platform/v1/workspace/agents/{agent_id}/status` | Switch Agent |
| `GET` | `/platform/v1/workspace/ai-guide` | Get Guide |
| `PUT` | `/platform/v1/workspace/ai-guide` | Put Guide |
| `GET` | `/platform/v1/workspace/ai-usage` | Usage |
| `GET` | `/platform/v1/workspace/automations` | List Automations |
| `POST` | `/platform/v1/workspace/automations` | Create Automation |
| `POST` | `/platform/v1/workspace/automations/trial` | Try Automation |
| `GET` | `/platform/v1/workspace/automations/triggers` | List Triggers |
| `DELETE` | `/platform/v1/workspace/automations/{automation_id}` | Delete Automation |
| `PUT` | `/platform/v1/workspace/automations/{automation_id}` | Update Automation |
| `GET` | `/platform/v1/workspace/automations/{automation_id}/runs` | Automation Runs |
| `POST` | `/platform/v1/workspace/automations/{automation_id}/status` | Switch Automation |
| `GET` | `/platform/v1/workspace/briefs` | List Briefs |
| `GET` | `/platform/v1/workspace/deliveries` | List Deliveries |
| `POST` | `/platform/v1/workspace/deliveries/{delivery_id}/retry` | Retry Delivery |
| `GET` | `/platform/v1/workspace/export` | Export Setup |
| `GET` | `/platform/v1/workspace/health` | Connection Health |
| `GET` | `/platform/v1/workspace/home` | Home |
| `PUT` | `/platform/v1/workspace/home/layout` | Home Layout |
| `GET` | `/platform/v1/workspace/prompts` | List Prompts |
| `POST` | `/platform/v1/workspace/prompts` | Create Prompt |
| `PUT` | `/platform/v1/workspace/prompts/{prompt_id}` | Update Prompt |
| `GET` | `/platform/v1/workspace/search` | Find |
| `POST` | `/webhooks/messengers/{connection_id}` | Messenger Update |
| `POST` | `/webhooks/sms/kavenegar` | Kavenegar |

[معرفی](index.md) · [امکانات](features.md) · [دستیار و عامل‌ها](agents.md) · **رابط‌ها** · [راه‌اندازی](deployment.md) · [همهٔ محصولات](products.md)
