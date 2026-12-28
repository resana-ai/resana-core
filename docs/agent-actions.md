# What the agent can do on Core's pages

Every page and button of Core, and the tool that does the same for a person in the chat. The code
is `src/resana_core/mcp/actions.py` and `core_tools.py`; `tests/unit/test_agent_actions.py` compares
this list with the pages and the tools, so neither can change alone.

- **read** changes nothing. **write** changes something of the person or the company, and the answer
  says how to undo it. **outward** reaches someone else and waits for the person's approval.
- **link** is for what a person must press: money, rights, consent, keys, instructions for AI and
  messages to candidates. `core.open_page` answers with the page; it changes nothing.
- A tool runs the route of the Platform API behind the page, as the same person, with only that
  route's scopes. The person's role decides, as on the page.
- The scopes for the account and company pages belong to Resana's own chat client only, and work
  through these tools alone: the chat page's own token opens no such route directly.
- Staff pages (`/admin`), sign-up, sign-in and sign-out have no tools.
- A run that brings nothing new (the same search result, the same answer to the same call, the same
  error again) is reminded after two such turns and ends after four, with a message to the person;
  they can go on in the same conversation.
- Some models put the arguments of a call inside one extra `parameters` or `arguments` field. Core
  takes them out before the call is recorded, so the policy, the approval card, the audit entry and
  the tool all see the same values.
- A yes covers what really happens. Before a person is asked, the defaults of the tool's schema are
  written into the call and marked on the card as not given; optional fields without a known default
  are named as left to the product. "?" and the like count as not given. A call that lacks a
  required field is not put before a person: the model is told what to ask for. `Action.needs` names
  fields for which the route has a default that the person must decide (the role of an invitation).


## Home and search

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /home` | `core.my_work` | read | What waits for the person |
| `POST /home/layout` | `core.arrange_home` | write |  |
| `GET /home/brief` | `core.list_briefs` | read |  |
| `POST /home/brief` | `core.open_page brief` | link | A standing order for daily AI work and e-mail: the person sets it |
| `GET /search` | `core.search_workspace` | read |  |
| `GET /workspace/access-changed` | none | - | The signed-in user can switch workspace after access changes. |

## Jobs and job search

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /discover` | `core.list_job_sources` | read |  |
| `GET /discover/results` | `core.find_jobs` | read | Choose specific sources and request counts without titles or descriptions. [Examples](contract.md#job-search) |
| `POST /discover/sentence` | `core.find_jobs` | read | The agent turns the sentence into filters itself |
| `GET /discover/saved` | `core.list_job_alerts` | read |  |
| `POST /discover/saved` | `core.create_job_alert` | write |  |
| `POST /discover/saved/{search_id}/{what}` | `core.update_job_alert`, `core.delete_job_alert` | write |  |
| `POST /discover/boards` | `core.add_job_board` | write |  |
| `POST /discover/boards/{board_id}/remove` | `core.remove_job_board` | write |  |
| `POST /discover/import` | `core.read_job_link` | outward | It opens an address on another site, so the person says yes first |
| `GET /discover/imported` | `core.list_imported_jobs` | read |  |
| `POST /discover/imported` | `core.save_imported_job` | outward | Saved only after the person's yes to the draft |
| `GET /discover/channels` | `core.list_job_channels` | read |  |
| `POST /discover/channels` | `core.connect_job_channel` | critical | Always asks: the channel's job posts become public in the search |
| `POST /discover/channels/{channel_id}` | `core.stop_job_channel` | critical | Always asks. Ending one single post is done on the page |
| `POST /discover/imported/{job_id}` | `core.remove_imported_job` | write | Corrections are made on the page |
| `POST /discover/chats/{provider}` | `core.open_page notice_settings` | link | The person proves the chat is theirs in the chat itself |
| `GET /jobs` | `core.search_jobs` | read |  |
| `GET /jobs/{job_id}` | `core.search_jobs` | read |  |
| `GET /jobs/{job_id}/preview.wav` | none | - | Raw audio bytes |
| `POST /jobs/{job_id}/apply` | `core.open_page public_job` | link | Applying shares the person's data and needs their consent on the form. Jooya prepares applications with its own tools |
| `GET /companies/{slug}` | `core.search_jobs` | read | The company's open jobs; the rest is the public page |

## The person's account

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /account` | `core.whoami` | read |  |
| `POST /account` | `core.open_page profile` | link | Name, language and photo are the person's identity |
| `GET /account/applications` | `core.open_page applications` | link | The page holds employers' answers; no platform route lists them for a person yet |
| `POST /account/applications/{application_id}/invitations/{step}` | `core.open_page applications` | link | An answer binds the person |
| `POST /account/applications/{application_id}/withdraw` | `core.open_page applications` | link | It cannot be undone |
| `POST /account/applications/{application_id}/onboard` | `core.open_page applications` | link | Consent to share data with the employer |
| `POST /account/applications/{application_id}/onboard/revoke` | `core.open_page applications` | link | Consent is the person's |
| `GET /account/apps` | `core.open_page connected_apps` | link | Access of other apps |
| `POST /account/apps/{client_id}/revoke` | `core.open_page connected_apps` | link | Access of other apps |
| `GET /account/calendar` | `core.show_free_hours` | read |  |
| `POST /account/calendar` | `core.set_free_hours` | write |  |
| `POST /account/calendar/time-off` | `core.set_free_hours` | write |  |
| `POST /account/calendar/time-off/{index}/delete` | `core.set_free_hours` | write |  |
| `POST /account/calendar/feed` | `core.open_page calendar` | link | The address of the feed is a secret |
| `GET /calendar/feeds/{token}.ics` | none | - | A secret address for calendar programs |
| `GET /calendar/google/connect/{connection_id}` | `core.open_page calendar` | link | Sign-in at Google |
| `POST /calendar/google/connect/{connection_id}` | `core.open_page calendar` | link | Sign-in at Google |
| `GET /calendar/google/callback` | none | - | Where Google returns |
| `GET /account/notifications` | `core.list_notifications`, `core.show_notice_settings` | read |  |
| `POST /account/notifications` | `core.change_notice_settings` | write |  |
| `POST /account/notifications/read` | `core.mark_notifications_read` | write |  |
| `GET /account/notifications/{note_id}/open` | none | - | Follows a link in the page |
| `POST /account/chats/{provider}/{what}` | `core.open_page notice_settings` | link | The person proves the chat is theirs in the chat itself |
| `GET /account/privacy` | `core.list_data_requests` | read |  |
| `POST /account/privacy` | `core.open_page privacy` | link | A legal request about the person's own data |
| `POST /account/privacy/{dsr_id}/cancel` | `core.open_page privacy` | link | A legal request about the person's own data |
| `GET /account/resume` | none | - | The stored file's name and date |
| `GET /account/resume/import/{handoff_id}` | none | - | Only the recipient can inspect a private résumé handoff. |
| `POST /account/resume/import/{handoff_id}` | none | - | The recipient confirms the import and replacement of their saved file. |
| `POST /account/resume` | none | - | A file upload; the chat reads attached files itself |
| `GET /account/assistant` | `core.list_memories` | read |  |
| `POST /account/assistant/notes` | `core.remember` | write |  |
| `POST /account/assistant/notes/{item_id}/forget` | `core.forget` | write |  |
| `POST /account/assistant/limits` | `core.open_page assistant_limits` | link | An agent does not change how freely agents act |
| `GET /account/network` | `core.show_talent_profile`, `core.list_contact_requests` | read |  |
| `POST /account/network` | `core.open_page talent_profile` | link | Consent to be found by employers |
| `POST /account/network/delete` | `core.open_page talent_profile` | link | Ends every access to the person's contact details |
| `POST /account/network/requests/{request_id}` | `core.open_page talent_profile` | link | Consent to give a company the person's contact details |
| `POST /account/network/blocks` | `core.open_page talent_profile` | link | Which company may find the person is theirs to say |
| `POST /account/network/blocks/{org_id}/remove` | `core.open_page talent_profile` | link | Which company may find the person is theirs to say |
| `GET /account/security` | `core.open_page security` | link | Sign-in and devices |
| `POST /account/password` | `core.open_page security` | link | Sign-in |
| `POST /account/phone` | `core.open_page security` | link | Sign-in |
| `POST /account/phone/verify` | `core.open_page security` | link | Sign-in |
| `POST /account/linked/{identity_id}/unlink` | `core.open_page security` | link | Sign-in |
| `POST /account/sessions/revoke-others` | `core.open_page security` | link | Sign-in |
| `POST /account/sessions/{session_id}/revoke` | `core.open_page security` | link | Sign-in |
| `GET /account/keys` | none | - | Keys are never given to an agent |
| `POST /account/keys` | none | - | Keys are never given to an agent |
| `POST /account/keys/{key_id}/revoke` | none | - | Keys are never given to an agent |

## Agents

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /copilot` | `core.list_agent_runs`, `core.list_memories` | read |  |
| `GET /copilot/callback` | none | - | Part of sign-in |
| `GET /orgs/{org_id}/copilot/{run_id}/invitation-status` | none | - | Private receipt for the manager who confirmed the invitation. Agents cannot refresh it or trigger a resend. |
| `GET /orgs/{org_id}/workflows` | `core.list_agent_runs` | read |  |
| `POST /orgs/{org_id}/workflows` | `core.start_agent_run` | write |  |
| `GET /orgs/{org_id}/focus/{run_id}` | `core.get_agent_run` | read |  |
| `POST /orgs/{org_id}/focus/{run_id}` | `core.stop_agent_run`, `core.open_page approvals` | write | Stopping is a tool; approving is the person's |

## The company's workspace

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /orgs/{org_id}` | `core.hiring_overview` | read |  |
| `POST /orgs/{org_id}` | `core.open_page company_settings` | link | The company's public identity |
| `POST /orgs/{org_id}/close` | `core.open_page company_settings` | link | Closes the company |
| `GET /orgs/{org_id}/access` | `core.show_access_rules` | read |  |
| `POST /orgs/{org_id}/access` | `core.open_page access_rules` | link | Rights are changed by a person |
| `GET /orgs/{org_id}/agents` | `core.list_company_agents` | read |  |
| `GET /orgs/{org_id}/agents/{agent_id}` | `core.list_company_agents` | read |  |
| `POST /orgs/{org_id}/agents/{agent_id}` | `core.open_page company_agent` | link | An agent does not change what agents may do |
| `GET /orgs/{org_id}/ai` | `core.company_guide` | read |  |
| `POST /orgs/{org_id}/ai` | `core.open_page ai_guide` | link | An agent does not change its own instructions |
| `GET /orgs/{org_id}/ai/usage` | `core.show_ai_usage` | read |  |
| `POST /orgs/{org_id}/ai/usage` | `core.open_page ai_guide` | link | Limits on AI are a person's |
| `GET /orgs/{org_id}/audit` | `core.list_agent_actions` | read | What agents did; the whole audit log is on the page |
| `GET /orgs/{org_id}/audit/{event_id}/delivery` | none | - | Delivery evidence for an individual event requires the audit viewer. |
| `GET /orgs/{org_id}/automations` | `core.list_automations`, `core.list_automation_triggers` | read |  |
| `GET /orgs/{org_id}/automations/{automation_id}` | `core.list_automation_runs` | read |  |
| `POST /orgs/{org_id}/automations/{automation_id}` | `core.propose_automation`, `core.try_automation`, `core.open_page automation` | write | An agent saves a paused proposal and tries it; a person changes, switches on and deletes |
| `GET /orgs/{org_id}/deliveries` | `core.list_deliveries` | read |  |
| `POST /orgs/{org_id}/deliveries/{delivery_id}/retry` | `core.open_page failed_delivery` | link | Sends a message to another person again |
| `GET /orgs/{org_id}/destinations` | `core.open_page publishing_places` | link | Addresses and keys of job sites |
| `POST /orgs/{org_id}/destinations/{key}` | `core.open_page publishing_places` | link | Addresses and keys of job sites |
| `GET /orgs/{org_id}/health` | `core.show_connection_health` | read |  |
| `POST /orgs/{org_id}/health/test` | `core.open_page connections` | link | Sends a test message |
| `GET /orgs/{org_id}/integrations` | `core.list_connections` | read |  |
| `POST /orgs/{org_id}/integrations` | `core.open_page connections` | link | Needs a key or sign-in at the service |
| `POST /orgs/{org_id}/integrations/check-bot` | `core.open_page connections` | link | Needs the bot's token |
| `POST /orgs/{org_id}/integrations/{connection_id}/remove` | `core.open_page connections` | link | Stops what uses the connection |
| `GET /orgs/{org_id}/prompts` | `core.list_saved_prompts` | read |  |
| `GET /orgs/{org_id}/prompts/{prompt_id}` | `core.list_saved_prompts` | read |  |
| `POST /orgs/{org_id}/prompts/{prompt_id}` | `core.open_page saved_prompt` | link | Instructions for AI are written by a person |
| `GET /orgs/{org_id}/transfer` | `core.open_page copy_settings` | link |  |
| `POST /orgs/{org_id}/transfer/export` | `core.open_page copy_settings` | link | Gives a file with the company's settings |
| `POST /orgs/{org_id}/transfer/import` | `core.open_page copy_settings` | link | Replaces the company's settings |
| `GET /orgs/{org_id}/webhooks` | none | - | A developer page |
| `GET /orgs/{org_id}/webhooks/{sub_id}` | none | - | A developer page |
| `POST /orgs/{org_id}/webhooks/{sub_id}` | none | - | A developer page |

## People, plan and products

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /orgs/{org_id}/members` | `core.list_members` | read |  |
| `POST /orgs/{org_id}/members/invite` | `core.invite_member` | outward |  |
| `GET /orgs/{org_id}/members.csv` | `core.list_members` | read | The file itself is taken on the page |
| `POST /orgs/{org_id}/members/several` | `core.open_page members` | link | Rights are changed by a person |
| `POST /orgs/{org_id}/invitations/{invitation_id}/again` | `core.invite_member` | outward | The same invitation once more |
| `POST /orgs/{org_id}/members/{user_id}/role` | `core.change_member_role` | critical | Only the initiating manager can confirm one named colleague, current role and new role. A stale role requires fresh approval. |
| `POST /orgs/{org_id}/members/{user_id}/role-review` | `core.open_page members` | link | The administrator reviews the effects before changing access. |
| `POST /orgs/{org_id}/members/{user_id}/remove` | `core.open_page members` | link | Rights are changed by a person |
| `POST /orgs/{org_id}/invitations/{invitation_id}/revoke` | `core.open_page members` | link | Rights are changed by a person |
| `GET /orgs/{org_id}/billing` | `core.open_page billing` | link | Money |
| `GET /orgs/{org_id}/billing/operations` | `core.open_page billing` | link | Billing history is available to authorized people on the billing page. |
| `GET /orgs/{org_id}/billing/operations/{entry_id}` | `core.open_page billing` | link | The billing page opens the receipt for a single entry. |
| `POST /orgs/{org_id}/billing/checkout` | `core.open_page billing` | link | Money |
| `GET /billing/callback/{payment_id}` | none | - | Where the bank returns |
| `GET /orgs/{org_id}/verification` | `core.open_page verification` | link | Identity documents |
| `POST /orgs/{org_id}/verification` | `core.open_page verification` | link | Identity documents |
| `GET /orgs/{org_id}/products` | `core.list_products` | read |  |
| `POST /orgs/{org_id}/products/{product}` | `core.open_page products` | link | Gives a product access to the company's data |
| `GET /products` | `core.list_products` | read |  |
| `GET /products/{product}` | `core.list_products` | read |  |
| `GET /guide` | none | - | Text for reading |
| `GET /files/{file_id}/logo` | none | - | Raw picture bytes |

## Hiring on Core's pages

| Page action | Tool | Class | Why |
|---|---|---|---|
| `GET /orgs/{org_id}/jobs` | `core.hiring_overview`, `core.search_workspace` | read |  |
| `POST /orgs/{org_id}/jobs` | `core.open_page jobs` | link | Publishing here is a person's; Kadr, Niroo and Fori make jobs with their own tools |
| `POST /orgs/{org_id}/jobs/{job_id}` | `core.open_page job` | link | Publishes or closes a public job |
| `POST /orgs/{org_id}/draft` | none | - | The agent writes drafts itself |
| `GET /orgs/{org_id}/jobs/{job_id}/pipeline` | `core.hiring_overview` | read |  |
| `POST /orgs/{org_id}/jobs/{job_id}/pipeline` | `core.open_page job` | link | The steps candidates go through |
| `POST /orgs/{org_id}/jobs/{job_id}/pipeline/proposal` | `core.open_page job` | link | The page asks AI and a person accepts |
| `POST /orgs/{org_id}/jobs/{job_id}/checks` | `core.open_page job` | link | Checks on candidates |
| `POST /orgs/{org_id}/jobs/{job_id}/broadcast` | `core.open_page job` | link | A public post in the company's name |
| `POST /orgs/{org_id}/applications/{application_id}/invitations` | `core.open_page follow_ups` | link | A message to a candidate |
| `GET /orgs/{org_id}/follow-ups` | `core.my_work` | read |  |
| `POST /orgs/{org_id}/follow-ups/cover` | `core.open_page follow_ups` | link | A person chooses which follow-ups to delegate, who takes them and for how long. |
| `POST /orgs/{org_id}/follow-ups/{step_id}` | `core.open_page follow_ups` | link | A message to a candidate |
