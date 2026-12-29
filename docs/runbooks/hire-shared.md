# Resana Hire and Shared

## Start in the browser

Visit `/products` for the overview and `/guide` for the illustrated manual. Press slash to search guides. In the product illustration use the arrow keys to move between stages, Enter to select one and Escape to unpin it. The plus labels open the relevant product guide. Dark is the first-visit theme. The sun or moon control stores a light or dark preference for this browser. Persian and English are available in the header.

Sign in and open Account. Choose a workspace or create one. An owner or admin can open **Products**, expand a product and enable it. Staff should verify the organisation before anyone posts a job. Disabling a product closes that company's jobs from it and removes access to that company's data on the next scoped request. Check the product’s data retention terms first.

Open **Hiring pipeline** to manage roles published from Core. Enter the responsibilities in the language you use to write the posting. Enter monthly pay in rials. The AI draft action sends a brief for review and never publishes automatically. The employer can revise the public listing, pause applications, resume or permanently close it. If another editor has already saved a change, copy the local edits and reopen the current version. The editor refuses to overwrite the newer listing.

Candidates can search `/jobs`, open a company or role, upload a résumé, answer questions and apply after consent. In the employer pipeline select a stage or search by name or email. Expand an application for the submitted résumé and timeline. A final decision is visible to the applicant. When a Core applicant is hired and Pazira is enabled, **My applications** offers a separate consent form for onboarding. Confirming it creates an encrypted hire record and emits `core.hire.recorded`. The record ID is the Core application ID. The grant is valid for that exact hire and Pazira only. Revoke access on the same page to prevent further reads. A record is not a completed onboarding. HR still reviews the draft in Pazira.

In `/copilot`, choose the organisation and a task. A suggestion fills an editable prompt. Check the proposed operation, recipient and scope before approving anything. A running agent worker, model access and the relevant product MCP endpoint are needed to complete a request.

## Deploy one product or a group

Use one Core issuer, one unique HTTPS origin per web or portal client, a reachable internal origin for each API, a separate database and restricted runtime roles per product. Register only products that should appear in the directory. The development defaults share several localhost ports and must be replaced when running multiple products. The product manifest controls callback URLs, service client identities and accepted delegated scopes. Keep each file in `deploy/products` aligned with the corresponding product's `deploy/resana/product.yaml`.

| Product | Public origin variables | Service identity | Product compose file |
| --- | --- | --- | --- |
| Kadr | KADR_WEB_URL | kadr | compose.production.yaml |
| Niroo | NIROO_PUBLIC_URL | niroo-api | compose.production.yaml |
| Fori | FORI_WEB_URL | fori-api | compose.production.yaml |
| Ahanroba | AHANROBA_WEB_URL | ahanroba-api | compose.production.yaml |
| Moaref | MOAREF_WEB_URL | moaref-api | compose.production.yaml |
| Pazira | PAZIRA_WEB_URL | pazira-api | compose.production.yaml |
| Vaght | VAGHT_WEB_URL | vaght-api | compose.external.yaml |
| Tavan | TAVAN_WEB_URL | tavan-api | compose.external.yaml |
| Sohbat | SOHBAT_WEB_URL | sohbat-api | compose.external.yaml |
| Tik | TIK_WEB_URL | tik | compose.external.yaml |
| Shafaf | SHAFAF_WEB_URL | shafaf | compose.external.yaml |
| Jaryan | JARYAN_WEB_URL | jaryan-api | compose.external.yaml |
| Vitrin | VITRIN_WEB_URL | vitrin-api | compose.external.yaml |
| Separ | SEPAR_WEB_URL | separ-api | compose.external.yaml |
| Jooya | JOOYA_WEB_URL | jooya-api | compose.external.yaml |
| Masir | MASIR_WEB_URL | masir-api | compose.external.yaml |
| Tajrobe | TAJROBE_WEB_URL | tajrobe-api | compose.external.yaml |

Read the manifest for extra portals and callbacks. Set each product's internal API origin via its uppercase product ID followed by `_API_URL`. Set a different secret for each confidential client using its manifest's secret variable. The default name is `CORE_CLIENT_SECRET_` followed by its uppercase client ID with hyphens converted to underscores. Use the same value on the corresponding product. In staging and production, missing secrets disable confidential clients. Never deploy the development client secrets. Ahanroba retains a primary issuer and a shared issuer for delegated requests. Follow its deployment guide for account and workspace linking.

Validate one product before enabling a second. Sign in through its own callback with PKCE, check organisation selection, exercise the primary operation and verify it cannot read a second company’s data. For a handoff, enable both sides in the same organisation and allow the exact target scope. Retry the same transfer and confirm only one effect. Revoke consent and check a further read is denied. Service credentials are never passed through browser links.

## Market research

`/discover` and the approval-gated `core.market_research` tool use the same provider implementation. Configure HTTPS MCP endpoints in the server-only JSON map `CORE_MARKET_MCP_URLS`, keyed by `iran-jobs`, `jobvision`, `jobinja`, `irantalent` or `ponisha`. Use a second server-only map `CORE_MARKET_MCP_TOKENS` for per-source bearer tokens. Use a scoped server for each source. The catalog pages are human documentation, not MCP endpoints. A separate executable per approved source is also supported through `CORE_MARKET_STDIO`, a JSON list of provider IDs. The executable must be named after the provider with the suffix `-mcp`. The released image does not bundle third-party MCP servers. Check the [MCP Farsi catalog](https://mcpfarsi.ir/) and [Iran Jobs source and license](https://github.com/sepehr071/iran-jobs-mcp) before commercial use. Jobinja needs an authorised Iran-based connection.

Use public terms such as a job title. Do not transmit candidate contact details or résumé text to a job search provider. Search results link to the original listing. LinkedIn uses the official job search page. To configure sign-in provide `CORE_LINKEDIN_CLIENT_ID` and `CORE_LINKEDIN_CLIENT_SECRET`. [Posting through LinkedIn](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview) needs separate access and is not part of this connector. Set `CORE_X_BEARER_TOKEN` for the [X Recent Search API](https://docs.x.com/x-api/posts/search/introduction). Otherwise X opens its search page. No automatic applications, direct messages or social posting are performed.

For AI set a rotated `OPENROUTER_API_KEY` on the server and keep `CORE_AI_FREE_MODELS_ONLY=true`. Free models are rate-limited. Do not expose secrets through client build arguments, manifests, URLs or screenshot artifacts.

## Private Coolify checks

Deploy `compose.coolify.yaml` as a Docker Compose application with no domain or port mapping. [Coolify Compose](https://coolify.io/docs/applications/builds/docker-compose) resolves the three generated password variables. PostgreSQL and storage use persistent volumes. A Valkey instance and a private Mailpit inbox are local to this project. All email stays in the test inbox. The Core container migrates before serving and runs `deploy/staging/probe.py` against its loopback listener. Check application health and the nineteen HTTP responses. This file is limited to checking Core startup, the public pages, registry and static assets. No product APIs, Kafka, voice service, MCP servers or AI credentials are provisioned by it. The internal origin is HTTP and the cookies are secure. Public sign-in requires a separately configured TLS origin and matching issuer.

For a public installation configure TLS, the public URL and issuer, restricted network routes, email delivery, client secrets, file scanning, storage, backups, database migrations, product origins, worker and scheduler processes, Kafka topics and real provider credentials. Review each product's release checklist. Never reuse the isolated test database for customer data.

## Reproduce verification in OpenSandbox

Use a disposable PostgreSQL database, a fresh Redis or Valkey instance per run, and Mailpit with SMTP chaos enabled. Configure `CORE_TEST_POSTGRES` as an asyncpg SQLAlchemy URL and set `CORE_TEST_REDIS`, `CORE_TEST_SMTP_PORT` and `CORE_TEST_MAILPIT` (the HTTP base URL). The test runner can launch native Dex and LiveKit via `CORE_TEST_DEX_BINARY`, `CORE_TEST_DEX_HOME` (containing Dex's web directory) and `CORE_TEST_LIVEKIT_BINARY`. Point `CORE_TEST_KAFKA`, `CORE_TEST_MINIO`, `CORE_TEST_MINIO_ACCESS`, `CORE_TEST_MINIO_SECRET`, `CORE_TEST_TEMPO` and `CORE_TEST_OTLP` at isolated Kafka, MinIO with KMS, Tempo and OTLP services for the relevant suites. Without test overrides the original suites use Testcontainers.

Run the following only inside OpenSandbox. Use a fresh test environment for the browser pass. `RESANA_CAPTURE` enables Playwright in the journey test. With `CORE_MARKET_STDIO` configured it checks that a live search returns cards. `RESANA_LIVE_DRAFT=1` opts into a real model call with synthetic vacancy data.

```sh
uv sync --frozen
uv run playwright install chromium --only-shell
uv run ruff check
uv run mypy
uv run pytest -q tests/unit
uv run pytest -q tests/integration/test_independent_products.py tests/integration/test_cross_product_tokens.py
RESANA_CAPTURE=/tmp uv run pytest -q tests/integration/test_hire_journey.py
```

## Artwork

The Resana and product marks are from the supplied brand directory. The inline illustrations use original SVG geometry. Discovery uses provider artwork from [Jobvision](https://jobvision.ir/), [IranTalent](https://www.irantalent.com/), [Ponisha](https://ponisha.ir/) and [MCP Farsi](https://mcpfarsi.ir/), including the Jobinja raster mark. Social marks come from [Simple Icons](https://simpleicons.org/). The logos identify sources. No affiliation is implied.

## Review the team's hiring activity

Open the organisation overview. Choose the last 7, 30 or 90 days. The chart shows the current stage of each application submitted in that period for vacancies listed on Core. Each role is shown with its originating product. It excludes withdrawn applications, revoked grants and products the organisation has removed. Current open positions include those posted before the period. The chart does not include applicants that exist only in an external recruiting system.

**Review pipeline** opens the guided analysis in Copilot with that organisation and time period. The new `core.hiring_overview` tool checks both the permission `core.pipeline:read` and the caller's current role. It supplies counts across all roles and a breakdown of up to 25 roles with the largest review queues. It omits applicant records and contact details. Select an individual Core role to sort applications, filter by stage, hide completed decisions or view a candidate's timeline. The organisation overview is the place to check totals after an agent suggests actions.

## Set up a role and review each application

Run `resana-core migrate` to the current head before restarting the API and workers. The relevant migrations add candidate steps (`0021`), managed Zoom bookings (`0022`), invitation review (`0023`), per-role hiring plans (`0024`), notification routes (`0025`) and linked agent checks (`0026`). Keep the API and worker on the same release and product manifests.

1. Open a Core vacancy in **Hiring pipeline** and open its pipeline editor. An owner or administrator can save a new plan, start from another Core vacancy in the same organisation or clear the plan. A recruiter can inspect the plan and verify individual checks.
2. Add up to 24 checks. Choose a product, stage, short title and required or optional rule for each. Order the checks within review, interview, offer and hired. Core sorts the stages. Install the relevant products first. Pazira belongs in the hired stage.
3. Save the plan. A changed plan starts a new version. Confirmations on older versions no longer count. If someone else edited the plan, reload it before applying your changes.
4. Open an eligible application and use the product link to inspect the evidence. Return to the checklist and verify or reopen a check. This records a human decision. Opening a product, running Copilot or receiving a candidate reply leaves the check unverified.
5. Complete the earlier required checks before moving forward. A missing required product also blocks progression. Restore it or have a manager revise the plan. Returning to an earlier stage and declining an application remain available. After hiring, review only the hired-stage checks. The applicant must separately consent to Pazira before its check can be verified.

## Publish a vacancy to a messenger channel

An owner or administrator of a verified organisation can share a published, unexpired Core vacancy. In **Integrations**, connect a Telegram, Bale or Eitaa channel with a bot that can publish there. Confirm the channel identity. Use a channel connection for a vacancy announcement and a conversational bot for chat updates.

Open the vacancy, review the exact preview and select one channel. The text includes the public title, company, city when supplied, and Core job link. Confirming the action asks the channel provider to publish immediately. Check the receipt before repeating the action. Core rejects a stale preview and reuses a recorded publication for identical text on the same channel. A different channel or changed text can create a new post. If the provider times out, inspect the channel first because a lost acknowledgment can hide a successful post. Closing a vacancy does not remove an earlier post.

## Work through applicant replies

Open **Follow-ups** in the organisation. Filter by due, help, unassigned, mine or reviewed. Due items include a new reply without a scheduled reminder, a reminder whose time has arrived and invitations expiring within 24 hours or already expired. Claim an item to take responsibility. Release it to put it back in the shared queue. A manager can take over a colleague's item.

Check the source product before marking the item reviewed. Postpone by 24 hours only when the invitation remains valid beyond that window. Reopen a reviewed item to return it to your due queue. A new reply reopens the item automatically. Refresh if another reviewer or the applicant changed the record. Reviewing an item changes neither the applicant's stage nor the issuing product's invitation.

## Deliver organisation alerts

1. In a secret manager, provide `CORE_ALERT_DESTINATIONS` to the Core API and `resana-core worker`. The JSON shape is `{"<org_id>":{"operations":"<single secure Apprise URL>"}}`. Use the actual organisation ID and a short, non-sensitive destination name. Configure each target separately. Use 1–48 lowercase letters, digits, hyphens or underscores, starting with a letter. The URL can contain credentials. Never copy it into a browser field, screenshot, support ticket or repository.
2. Start the worker with access to the database, outbox and event transport. Restart it and the API after changing configuration or product manifests. Open **Integrations → Notification destinations**. The Apprise directory links to setup instructions. A listed adapter alone has no authorised receiver.
3. As an owner or administrator, inspect a configured target. **Send test** queues a real synthetic ping after confirmation, including for an inactive target. Use a dedicated isolated receiver for verification. Refresh delivery history to see whether the service accepted it. The worker must run for both tests and subscribed events.
4. Search events by label, product or event code. Select the required events and save to activate the target. Selections hidden by a filter remain selected. Only events from Core and installed products are offered. Subscriptions apply to new events. A job publication or booking alert contains an event description and a prompt to open Resana. Core omits the original event payload and applicant details.
5. Review up to 30 recent deliveries. **Sent** indicates acceptance by the service. **Retrying** means the worker is waiting to try again. After three unsuccessful attempts inspect credentials and receiver availability before a new test. Pausing, changing the selection or rotating the URL invalidates outstanding work for the old route. Re-save the selection after rotation. Items older than 12 hours expire.

### Verification report and manual checks

The OpenSandbox run validated 182 distinct Apprise adapter names offline with synthetic configurations. The available directory also depends on the installed plugins. The Core integration run routed 82 distinct synthetic event types across Core and the installed products to a real sandbox Gotify receiver. Core recorded successful delivery for each type. The receiver checks also verified `core.job.published` and `vaght.booking.created` at Gotify, ntfy and an SMTP inbox in Mailpit. The test injected CloudEvents into Core's event handler and invoked dispatch. It did not exercise each product's business action or the deployed message broker. No production delivery or external recipient was involved.

The [broker test](../../tests/integration/test_alert_broker.py) additionally published a vacancy through the Fori service client to the Core jobs endpoint, relayed the outbox to Kafka and consumed the job publication alongside two copies each of 64 synthetic product events. A dedicated ntfy receiver recorded exactly 65 messages. Its isolated loopback service allowed this burst with `ntfy serve --listen-http 127.0.0.1:18186 --visitor-request-limit-burst 300`. Run `RESANA_TEST_BROKER_ALERTS=1 uv run pytest -q -s tests/integration/test_alert_broker.py` with that receiver, Kafka, private test storage and the Core harness. The default run checks the records queued by the broker. The synthetic messages verify transport and deduplication. Each product still needs a test of its own publishing code.

For a repeatable sandbox check, use the isolated services in [Reproduce verification](#reproduce-verification-in-opensandbox) with ntfy on loopback port 18185 and an isolated Gotify application. Provide its disposable `GOTIFY_URL`, `GOTIFY_BASE`, `GOTIFY_USER` and `GOTIFY_PASSWORD` inside OpenSandbox. Run `RESANA_TEST_ALERTS=1 RESANA_TEST_EVENT_MATRIX=1 uv run pytest -q -s tests/integration/test_alerts.py` there. The default test without those flags checks routing and pause behaviour without sending to the three receivers.

For manual acceptance, record the release, installed products, actor role, expected result and observed outcome in a private test log. Keep the evidence free of access tokens, meeting links and applicant details.

| Check | What to verify in a disposable workspace |
| --- | --- |
| Hiring pipeline | A required review blocks an early move. Verifying it allows progression. A stale tab cannot overwrite a newer revision. |
| Applicant inbox | A new invitation opens **My applications** after sign-in. Opting out leaves the inbox item and prevents the next email. Check [step delivery](step-delivery.md) using Mailpit. |
| Channel publication | On an isolated test transport, compare the preview to the recorded body, then submit it twice. Confirm one receipt. Check stale text and a second organisation. |
| Organisation alerts | Check a test ping, then a selected and an unselected event. Pause before dispatch and verify cancellation. Check the receiver and delivery status separately. |
| Google and Zoom | In isolated tests, simulate only the provider HTTP boundary. Check host eligibility, booking, retry, cancellation and lack of a guest link before the meeting is ready. Live provider authorisation remains a separate deployment check. |

## Optional room service accounts

Run `python -m resana_core.realtime.clients deploy/products /tmp/room-products --manager fori --reader kadr` in a trusted build environment to generate a fresh manifest directory with dedicated room clients. Replace those example products with those you operate. Configure `CORE_PRODUCT_MANIFESTS` to point to this directory, set a distinct long random secret per client such as `CORE_CLIENT_SECRET_FORI_REALTIME`, and install the product for its organisation. Keep the credentials out of both browsers and source control. The service requests a client credentials token for the generated client ID, such as `fori-realtime`. Requests require the organisation header and a unique idempotency key for each logical creation. Keep the same key on retries.

Use the LiveKit API URL and credentials under `CORE_REALTIME__`, a secure public WebSocket origin, an approved join URL template, signed webhooks and the Core worker. The session agent can use chat only while its room is live and only for its organisation. A signed report can arrive after the room closes. The LiveKit suite validates actual transport, permissions, room lifecycle and report ingestion with a synthetic report. It does not perform speech recognition, phone delivery or an AI screening call to a person. A voice worker and provider setup are separate requirements.

In OpenSandbox, `CORE_TEST_CHROMIUM=1` uses the installed Playwright Chromium distribution instead of requiring a separate Chrome installation. Tesseract with language packs is needed for OCR. Older virtual CPUs without x86-64-v2 may require an isolated NumPy 2.3.5 test environment for LiveKit. The production lock was retained.

The refreshed Persian interface uses the [Estedad variable typeface](https://github.com/aminabedi68/Estedad) under the OFL. Sora remains the Latin face. Product logos stay as supplied SVG outlines.

## Use a guided workflow

Open **Hiring workflows** as an owner, admin or recruiter. Each workflow shows the required products and ordered tools. Recruiters see 21 workflows. Owners and admins also see **Review a team invitation**, which requires an explicit role and a separate approval. Install the products in the current workspace, configure their API URLs and delegated clients, and start the product servers. Select **Check tool connections** to list available tools without running them. The gateway can briefly cache discovery. The result does not guarantee that a particular record is accessible. Starting a workflow still requires an authenticated session, an active Core agent worker and the appropriate permissions. External research waits for approval.

**Pipeline and connected products** reads aggregate counts and installed products without calling a model. **Explain this period’s hiring activity** runs one scoped read, then sends only the aggregate report for explanation. The model cannot make additional calls in this workflow. If the read fails the run ends before inference. Role titles are included. Avoid personal data in role titles.

Use the role editor to request an interview guide. Only the title, work arrangement, skills and brief go to the prompt. Review all wording before adding any question. Up to five distinct questions can be saved with the posting. Selecting the required option makes the server check every answer. The public form limits each answer to 1,500 characters. Interview follow-ups and evidence prompts are available in the downloaded guide. They stay outside the application form.

The public job preview uses eSpeak NG installed in the Core image. The audio is produced on request for published jobs using up to 500 characters of the visible job summary. No candidate files, recordings or private salary fields are sent. Speech synthesis is independent of the transcription provider and LiveKit calls. OCR on scanned files needs Tesseract with Persian and English language packs. Use synthetic résumés for provider testing. Embedded contact details are masked by Core's configured rules, which cannot guarantee anonymisation of arbitrary text.

## Billing and connectivity

An organisation's billing page compares monthly and annual prices where the registry supplies them. Plan amounts are stored and verified in rials. The UI also displays toman. Checkout is limited to managers and disabled without merchant configuration. A gateway success must include a valid reference. Test with sandbox credentials and a matching callback origin before enabling purchases. The HTTP transport in `tests/integration/test_checkout_review.py` is a test double. It checks callback replay, rejection of missing references and invoice emission without moving money.

## Reference builds

The Core reference at `/static/reference/index.html` covers all products. Each standalone app serves `/reference/index.html` from its own public directory. Use `?lang=fa` for the Persian interface and `&section=workflows` for runnable request examples. Only Core's reference accepts `product` to switch products. Use a fresh, isolated checkout when rebuilding. Export each running app’s public OpenAPI contract to a file named for its product ID, including `core.json`. Supply `coretools.json` keyed by the Core tool name with class, description and parameter schema. Run `python scripts/build_reference.py /path/to/contracts /tmp/generated` inside OpenSandbox. Copy the generated paths into the matching checkouts. Review current permissions and rerun the browser tests before publishing any updates.

## From a product dashboard to a hiring brief

Open Copilot on a signed-in product page. The link asks Core to select a workspace and workflow. Verify both before starting. A matching workspace is required to prefill a public job title or an opaque project, branch or onboarding template reference. These optional values travel in a URL fragment and are removed when the form opens. Do not paste candidate details into a link. If the two accounts or organisations are unrelated, open the correct workspace in Core first.

**Plan my next 30 minutes** on the Core dashboard opens the same workflow using the selected period. Choose a 30-minute plan, risk review or team handover. With no configured model, the tool results option remains available. After starting, inspect the evidence under the response. Each data source has its own permissions. A subscription can restrict access even if the product is installed.

Nineteen workflows support this optional analysis. On the run API, set `input.guidance` to `actions`, `risks` or `handover` alongside the top-level `playbook` and `inputs`. Omitting it leaves those workflows in tool-only mode. See the corresponding **Workflows** tab in the API reference for copyable request bodies. The worker sends only selected counts, timing ranges and pay statistics for these modes. It excludes tool arguments and free text, including user labels and titles. The authorised service and the internal audit trail can still contain identifiers. A failed read stops the analysis. Results describe the records returned and can represent a single page.

A successful report can be saved as a text file. Choose **Review and reserve time** to edit the agenda and select a 30-minute opening in Core. The choices sample up to three working days over the next fortnight, considering Core calendar conflicts, availability and time off. Check schedules in outside calendar services separately. Saving creates one event for this run and this organiser without inviting anyone. Reopening the report lets the organiser download an iCalendar file or cancel. Calendar subscribers can read the note. A downloaded copy must be managed independently.

On private Coolify staging a single embedded worker can execute connected read tasks. A live model is not configured there. For dedicated production workers disable embedded execution, run `resana-core agents`, and configure the same issuer, database, model policy, manifest set, client credentials and storage as the API.

### Compare a second period or product

For the full applicant comparison in OpenSandbox, set `CAPTURE_RECRUITING` to an existing empty screenshot directory when running `tests/integration/test_hire_journey.py`. It starts an isolated agent worker and runs checks after moving a real test application to interview.

Open an existing Hire Copilot run in the same workspace. On the execution canvas, expand **Parallel checks** and choose **Delegate a read-only check**. For example, start **Pipeline and connected products** for 7 days and assign a separate `pipeline_snapshot` check for 30 days. Open the result, inspect the tool evidence and return to the main conversation. The original report stays unchanged. A colleague cannot use your conversation to run a check under your identity.

In **Findings**, compare the numbers for each period side by side. The periods overlap. Do not add the columns together. **Export JSON** saves the available metrics and run identifiers, so treat the file as internal. In free chat, **Add to draft** puts selected findings into the editor. Review the draft before sending it. Cancel an active check separately from its parent conversation.

A check runs the selected workflow's fixed reads under the original user's permissions. Each conversation allows up to six different workflow and input combinations. Repeating a combination returns that same check, including its previous result. Start a fresh parent run to repeat the work against changed data. Checks do not call a model or accept a chat message. Use the main conversation for discussion and a new guided report for an AI interpretation. The [run contract](../contract.md#hire-copilot-and-related-checks) lists the eligible playbooks, inputs and `parent_run_id` rules.

## Route invitations to the right applicant

Apply the current Core migrations, including `0021` and `0023`. Set the exact HTTPS origins in Core and in their issuing products. These routes accept a single opaque invitation token and an optional `/fa` or `/en` prefix. No query parameters, fragments, external redirect targets, public tests or management links are accepted.

| Product | Origin variable | Issuing product route | Applicant action |
| --- | --- | --- | --- |
| Vaght | `VAGHT_WEB_URL` | `/l/{token}` | Pick an interview slot |
| Sohbat | `SOHBAT_ROOM_URL` | `/r/iv_{token}` | Enter a specific interview |
| Tavan | `TAVAN_PLAYER_URL` | `/t/{token}` | Start an invited assessment |
| Tik | `TIK_PORTAL_URL` | `/c/{token}` | Review a verification request |

1. Sign in as an owner, admin or recruiter for a verified organisation. Install the issuing product. Select a Core job and move the application to review, interview or offer.
2. In the relevant product, create an invitation for this applicant and confirm its recipient. Paste its URL in **Next steps for the applicant**. Select how long it appears in Core. The issuing product can expire it earlier. Check the application again to verify delivery.
3. As the applicant, sign in to Core and open **My applications**. Open the invitation in a new tab. Complete any identity, consent and task requirements there. Return to Core to tell the team you finished, need help or decline this step.
4. Reopen the application as recruiter to read the response. Check the result in the issuing product before deciding. A reply is self-reported. A link opening records a redirect attempt. Neither confirms a booking, attendance, verification, assessment score or hire.
5. Remove a link in Core to withdraw it from the account. Revoke the source invitation separately to disable a previously copied link. On hire, use the applicant’s separate Pazira consent form before sharing onboarding details.

The share form posts to `/orgs/{org}/applications/{application}/invitations` with CSRF, product, link and days (1, 3, 7 or 14). Use the opaque step ID in `remove` to remove the current step. The applicant form posts to `/account/applications/{application}/invitations/{step}` with CSRF and `action` set to `open`, `help`, `done` or `decline`. These are authenticated browser routes. The only external redirect comes from opening a validated invitation as its applicant. Each link is encrypted, never included in rendered markup and excluded from audit metadata. Uninstalling the product deletes its invitations. Withdrawal, final disposition, erasure and application consent revocation end access. Expiry alone blocks use and hides the step. A successful share creates a private inbox notice. Core also queues mail to an eligible verified account when preferences and quiet hours permit. Both notices link to **My applications** and omit the invitation URL. See [Candidate step notifications](step-delivery.md) for recipient rules, removal and delivery diagnostics.

## Connect a host's Google Calendar

Create a dedicated web client, enable the Calendar API and register the exact redirect URI `<CORE_PUBLIC_URL>/calendar/google/callback` following [Google's server OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server). Configure `CORE_GOOGLE_CALENDAR_CLIENT_ID` and `CORE_GOOGLE_CALENDAR_CLIENT_SECRET` on the Core server. The Google sign-in client is independent. Set the public `VAGHT_WEB_URL`, install Vaght, set `VAGHT_PLATFORM_MODE=http` and `VAGHT_GOOGLE_CALENDAR=true` on Vaght's API and sync worker and refresh the manifests and client sessions. The `vaght-web` user client requests `core.connections:write`, which includes read access. The `vaght-api` service client uses `core.connectors:use`. Keep tokens out of browser configuration, logs and environment exports.

From Vaght's Calendars page, select availability or enable event writing as well. Review the organisation and permissions in Core. Complete consent in the same browser within ten minutes. On return to Vaght, check the pending calendar has synced. If needed, choose **Sync** and verify the host's availability again. The [free/busy query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query) checks the primary calendar. The optional [owned event scope](https://developers.google.com/workspace/calendar/api/auth) also permits writes to calendars owned by the user. Resana restricts its use to the primary calendar and its own booking events. Select the event destination before offering Meet. Test a conflict, new booking, retry, reschedule and cancellation with a non-customer account. Confirm the host account can create Meet conferences. The [event insertion API](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert) can return a pending conference. The worker retries before showing a link. Google invitations are suppressed.

Vaght web uses `GET /platform/v1/connections?kind=google_calendar`, `POST /platform/v1/connections` and `DELETE /platform/v1/connections/{id}` with the signed-in host. Creation requests include `provider=google`, `kind=google_calendar`, the full Google scopes for `calendar.freebusy` and optionally `calendar.events.owned`, and an optional Vaght calendar return path. Vaght's backend calls `POST /platform/v1/connectors/google/{action}` with service credentials and a matching organisation header. Available actions are `free_busy`, `create_event` and `cancel_event`. Writes require stable idempotency keys. Core checks ownership and uses [conditional modification](https://developers.google.com/workspace/calendar/api/guides/version-resources) on cancellation. Cancel existing meetings before disconnecting if the Google copies also need removal. Disconnecting erases this workspace grant. Account holders can also revoke access in Google.

If Vaght lost the response to a Google event insertion, `cancel_event` also accepts the original `request_id`. Core derives the same connection-specific ID, verifies the event ownership proof and checks its version before deletion.

## Provision automatic Zoom meetings

**Automatic Zoom** creates a meeting when a booking is confirmed. A supplied Zoom link is a separate location option and never needs these credentials.

1. Have the Zoom account administrator create and activate a [Server-to-Server OAuth app](https://developers.zoom.us/docs/internal-apps/s2s-oauth/) for the account that owns the hosts. Use the [Zoom Meetings API](https://developers.zoom.us/docs/api/meetings/) to check permissions for creating, listing, reading and deleting meetings. The corresponding granular account scopes are `meeting:write:meeting:admin`, `meeting:read:list_meetings:admin`, `meeting:read:meeting:admin` and `meeting:delete:meeting:admin`. The read scopes let Core find a meeting after an interrupted create request.
2. Set `CORE_ZOOM_ACCOUNTS` in Core's secret manager. Use the account ID, client ID and client secret from that app. Map each active Core organisation member to their explicit Zoom user ID. Email addresses and the shortcut `me` are invalid host values. The shape below contains placeholders only.

   ```json
   {
     "<core-org-id>": {
       "account_id": "<zoom-account-id>",
       "client_id": "<zoom-client-id>",
       "client_secret": "<secret>",
       "hosts": {"<core-user-id>": "<zoom-user-id>"}
     }
   }
   ```

3. Install Vaght, configure its `vaght-api` service client with `core.connectors:use` and run its API and sync worker with `VAGHT_PLATFORM_MODE=http` and `VAGHT_ZOOM_MANAGED_ENABLED=true`. Check the organisation's allowed locations include `zoom_managed`. Complete the host's onboarding. Choose **Automatic Zoom** on a personal event type. Team event types and unenrolled hosts cannot use managed provisioning.
4. An eligible host means that Core found the host mapping and active membership. This check does not contact Zoom. Confirm a synthetic booking in a controlled environment and inspect the worker status. The guest sees no link until the private booking has a validated join URL. A meeting uses the waiting room with recording and join-before-host disabled. Zoom receives no list of invitees.
5. If provisioning is interrupted, preserve the request ID, schedule and idempotency key. Core looks for the meeting under the original host before attempting recovery. For unresolved or ambiguous results, reconcile the meeting in the host account before any new booking attempt. Cancel managed bookings before removing or changing a host mapping. The cancellation checks that the original host and booking still match.

The OpenSandbox booking flow exercised the actual Core and Vaght services, worker and browser with synthetic host enrollment. The provider OAuth and meeting HTTP responses were simulated. Google Calendar tests also used controlled provider responses. Live Google consent, Meet generation, Zoom host entitlements and real provider credentials remain unverified.

## Share a reference entry

Choose a product and a tab, open an entry and choose **Copy link**. These links include the public section and entry identifier. Free text from the search box stays in the browser. The Features tab links to each exact method and path. Changing language retains a linked entry. Reset filters is available when a search returns no results.

Google, Microsoft, LinkedIn, GitHub and Telegram artwork is from the [SVG Logos collection](https://github.com/gilbarbara/logos). The channel selector also uses [Bale's mark](https://bale.ai/logo/bale_logo.svg) and [Eitaa's mark](https://eitaa.com/favicon.svg). The sign-in page only displays configured providers. The Copilot workflow preview uses the original product symbols. The reference remains usable with artwork disabled.

The multicolour [Google Calendar](https://commons.wikimedia.org/wiki/File:Google_Calendar_icon_%282020%29.svg) and [Google Meet](https://commons.wikimedia.org/wiki/File:Google_Meet_icon_%282020%29.svg) marks are the 2020 variants from Wikimedia Commons.

## Plan the day from the workspace

Select 7, 30 or 90 days. The counts refer to applications submitted during that period and their current stages. The help queue counts unresolved requests across all dates. A recruiter with a configured model can choose a work plan, a risk review or a handover. **My last brief** shows an excerpt from the signed-in recruiter's last successful guided pipeline review for that workspace and window. Its timestamp matters because the underlying workload may have changed. Follow the evidence link to see the original run or open the personal calendar review.

To prepare a review from a connected product, open `/copilot?org=ORG&lang=en&playbook=pipeline_snapshot&days=7&guidance=risks`. Supported modes are `actions`, `risks` and `handover`. Core applies the mode to an eligible playbook in the requested workspace when a model is configured. The recruiter reviews and starts the run. The link cannot execute a tool or approve a request. Do not include credentials, applicant names or contact data in the URL.

## Draft a pipeline with the assistant

1. Open a Core job as an owner or admin. Choose **Hiring pipeline** and review enabled products. Describe the process in 3 to 500 characters or choose a suggested starting point. Omit personal details. The model receives the role title, up to 15 skills, the requested goal and valid product and stage combinations. Applicant records and private notes stay out of this request.
2. Read the rationale and two to eight proposed tasks. A required human review comes first. Compare the trade-offs, confirm the product for each task and choose **Replace draft** or **Append steps**. An unavailable model leaves the editor available. The starter plan uses installed tools and requires no model.
3. Use the four illustrations to jump to a phase. The counters show required and total checks. Search for a product by name or limit results to enabled tools. The Copilot link on a step opens a separate evidence workflow. It cannot mark the check complete.
4. Use **Undo** and **Redo** for up to 40 changes on the current page. A refresh discards unsaved changes. **Export template** downloads JSON containing the format version, steps, product IDs, stages, rules and titles. Review titles for sensitive information before sharing. **Import template** reads a local version 1 JSON file up to 64 KiB and previews it without uploading the file. A plan is limited to 24 steps and each title to 100 characters.
5. Publishing uses the separate version-checked form. Changing a published plan resets prior confirmations. Review the effect on open applications before submitting.

The session-authenticated form posts `csrf` and `goal` to `/orgs/{org_id}/jobs/{job_id}/pipeline/proposal`. It has a limit of eight attempts per organisation per ten minutes. A successful response returns `model`, `rationale` and `steps` with no saved changes. Invalid input, provider rejection, timeout, an unsupported tool and missing model configuration leave the saved plan untouched. The prompt lives in [hiring_plan.yaml](../../prompts/hiring_plan.yaml). Configure the scheduler to refresh the model catalogue. Restrict live tests to approved synthetic inputs and free routes. Set `CAPTURE_AI_PLAN=1` and `CAPTURE_PLAN` to a writable directory for the live browser case.

## Find work across the pipeline

The public board, `GET /platform/v1/search/jobs` and the `core.search_jobs` tool support employer, employment, posting age, verified companies, public salary and a monthly minimum in toman. Salary ordering excludes undisclosed pay. Core stores rial amounts and converts a requested toman floor once.

Inside a role, combine stages with a review flag, days since last change, résumé, answers, cover letter, required checks and invitations. A saved view is scoped to the browser tab, workspace, job and user. It excludes search text. Follow-ups are filtered in the database before pagination by product, owner, expiry, applicant response and stage. Order by urgency, expiry or recent activity. Use **Reset** before comparing queue totals. The workflows catalogue filters by installed products, readiness and number of products. Copilot history filters loaded conversations by status, kind, age and text.

## Refresh public API and tool guides

Use the exact candidate versions of the APIs and their product manifests in an isolated checkout. Export each product’s public OpenAPI JSON to `$contracts/<product>.json` and the registered public tool definitions to `$contracts/<product>tools.json`. Strip server origins, private examples, authorization material and local paths. Keep public property names, constraints and descriptions intact. An unavailable schema should cause the build to fail unless the product explicitly gates that tool.

From the Core repository in the verification environment, run the following commands. Set `$workspace` to the folder containing Core and all product repositories. Generate each Talent product’s own public catalogue first.

```sh
python scripts/export_core_reference.py "$contracts"
python scripts/build_reference.py "$contracts" "$workspace"
python scripts/build_reference.py "$contracts" --talent "$workspace"
pytest -q tests/unit/test_reference_guides.py
python scripts/offline_guides.py "$output"
```

For an isolated update, add `--only niroo ahanroba` to the second command. Verify that the standalone and Core copies of each affected service have identical catalogue and tool bytes. Check search by parameter, authorization scope, keyboard focus, copied snippets, inactive tools and deep links in both languages. Viewing a guide must never invoke the operation. Registering a new client, enabling a paid service and approving production access remain independent deployment decisions.
