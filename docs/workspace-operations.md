# Workspace approvals, search and audit exports

## Invite a teammate from Copilot

Open **Hiring workflows → Review a team invitation** as an owner or admin. Select the company, provide the teammate's email, choose their role and press **Start**. Check the organization and your own role on the approval card. Choose **Review invitation** to see the summary. After an edit, choose **Review changes** to see the new email and role. Review the email subject and text, the recipient, role and delivery charge. The link in the message is a placeholder. Core generates the private link only after approval. The optional decision note stays with the approval. Choose **Approve and invite** only after checking the summary. Selecting **Reject** leaves the invitation unsent.

This task can run without a model. When a response is lost, retry from the same form without editing it. If you closed the tab after approval, reopen the run in Copilot history. **Refresh email status** reads the queue without sending another message. Automatic retries need no action. A server acceptance confirms handoff to the mail service only. Check **Members** before starting a new invitation if the send failed or the status is unavailable.

## Schedule a report for yourself

Create an agent under **Organization → Agents**. Choose the tools it needs, select **Only looks** for a read-only report and clear **Everyone in the organization may use it**. Enter the task, choose days and a time, and save. The schedule follows the agent owner’s account time zone.

New conversations and scheduled runs for an unshared agent are visible only to the person they run for. Changing the sharing setting keeps each earlier run’s visibility as it was. Private completions go to the owner’s notification preferences and stay out of team alerts, webhooks and automation history. A notification link opens the report after sign-in. Pausing stops future slots.

## Check your next meetings

Open **Agent tasks → My next meetings**, choose the company and start the report. It reads your Core calendar for the next seven days. The count includes meetings already in progress. The report shows the first five and links to the calendar for the rest. Use the time zone buttons to compare your account clock with UTC. You can switch clocks without running the report again.

This view uses calendar records directly. The report omits meeting locations, sends no invitations and requires no model. Only you can open the report in your company's Copilot history. Run it again after a schedule change. If the list is unexpectedly empty, check the selected company and your attendance in the Core calendar.

## Check your reading progress

Choose **Agent tasks → My reading progress** in a workspace with Masir, then start the report. The three totals cover your whole library. Use **Reading**, **To start** and **Finished** to narrow the latest 20 items. The filters work on the displayed list, so an empty result can still have older matches in Masir. Choose **Open my library in Masir** to find those items or change a percentage.

Only you can open the report. The conversation keeps a snapshot of the titles, authors, formats and percentages. Notes, certificates and personal links stay in Masir. No model is used. Open another report to see later changes.

## Read a file with Copilot

Start a chat or open an existing conversation. Write a question and attach up to three files. Choose PDF, DOCX, or plain text. Core extracts the text from PDF and DOCX files. For scans without a text layer, add a readable copy. Keep documents under 5 MB and plain text files under 1 MB. The composer uses the first 12,000 characters per file and accepts up to 20,000 characters for the whole message, including file names and separators.

Leave **Answer without tools for this message** selected to review the file without product searches or changes. Ask a self-contained question, such as “Which interview times are missing a time zone?” The current review leaves out prior chat history and personal memories. The model receives the submitted text. Remove confidential material the model should not see before sending. The conversation keeps the submitted text for review. Owners and administrators can read shared hiring conversations. Only the person the agent is acting for can send a follow-up.

For a follow-up that needs the file, attach it again. To work in the connected products, send a separate request and review any proposed action before confirming. An earlier action or approval stays in its own state. If the model stops while reviewing the file, check the activity log before deciding which request to repeat.

## Review a request

Each review names the company and your role. Changing the company in another Copilot tab disables earlier approval cards in this browser. The note remains visible in its original tab. Copy it before leaving the page, switch to the intended company and reopen the request. A decision sent with an organization header that conflicts with the request returns 404. A fresh role and membership check still applies when a decision is made.

Named conversation filters are private to this account and company in this browser. After upgrading, recreate any filters from the older browser-wide list. Those entries have no recorded owner, so Copilot leaves them in browser storage and does not display them.

Select the organization and open **Waiting for me** in Copilot. The badge counts unexpired decisions you can make across conversations and products. Use **All products** to pick a product. The count beside the filter applies to that product, while the badge still covers the whole organization. The home page shows the five nearest deadlines. Copilot lists the newest requests first. Choose **Show more requests** for the next twelve. A direct notification link opens the individual request even when it is on a later page.

Read the recipient, amount, unit, proposed text and any default values before approving. Edit only the fields the sender has made editable. Ask for changes if context is missing. A requester cannot approve their own request. A personal request stays with its named recipient, even when another team member is an administrator.

Use `GET /platform/v1/approvals?actionable=true&limit=12` with a user token. Preserve the filters and supply `before` with the previous response's `next` until it is null. The server orders equal timestamps by ID. The permissions and status can change between pages. Reload from the first page to see new decisions. The read-only MCP tool `core.list_approvals` returns requests on the caller's behalf, scoped to the current run by default. It also returns a count and a continuation ID. An agent cannot approve a request.

## Find a record

Sign in and open **Search**. Pick an organization, enter two to 80 characters, then use **Search in** to select a record type, all connected products, or one product. When sharing a link, remember that the address contains your search terms. Avoid sensitive candidate information. The recipient must sign in with their own permissions.

For example, `/search?q=designer&org=<org_id>&kind=product:kadr` limits a lookup to Kadr. A disconnected product does not cause a wider search. **Search everywhere** removes the scope. **Clear search** keeps the organization. Core matches variants of Persian letters, spacing and digits. A summary group shows up to six hits. **See all** opens the paged Core results. A product returns its own count and a preview. Add words to narrow a large product result. Failure to reach a provider is shown separately from a search with no results.

The read tool `core.search_workspace` asks products using the caller's identity. The REST endpoint `GET /platform/v1/workspace/search` returns Core groups, totals and pages. A product must declare `search_records: read` in both registries. A matching tool name alone grants no authority. The [integration contract](contract.md#workspace-search) describes the response. Sohbat interview and kit lookup stays disabled by default.

Use **Created from** and **Through** to narrow results to local calendar days. The web form, REST endpoint and `core.search_workspace` accept `since` and `until` in `YYYY-MM-DD` format. For example, `/search?q=engineer&kind=jobs&since=2026-03-01&until=2026-03-31` covers all of March in the signed-in person's time zone. Either boundary can be omitted. A colleague's date is their membership start. Other records use their creation date. Filters apply before counting or paging. The API rejects invalid or reversed dates with 422.

Connected products have no shared date filter. A date limits an unscoped query to Core, and the assistant receives `scope=core` and the time zone in its response. For product searches, choose **Remove dates**. Opening a result and using the browser's Back command keeps the filters, language and page. With scripts enabled, keyboard focus returns to the record if it is still available.

## Review activity

Organization managers can open **Change history** at `/orgs/<org_id>/audit`. Search by a member's name, address, action or identifier. Combine this with product, actor and date filters. Today and the last 7, 30 or 90 days use the signed-in person's time zone and include the selected end date. A period shortcut retains the applied product, actor and search term. Use **Clear all** to reset the view.

Choose **Export results as CSV** for all matching events, including other pages. For more than 10,000 matches, narrow the dates first. For example, `?export=csv&product=kadr&by=agent` requests agent activity in Kadr. Invalid date ranges and unknown actor filters are rejected. The server checks manager access on each download. The UTF-8 file contains UTC timestamps, actor and subject identifiers, action, product and event hash. Raw provider payloads and metadata are excluded. Spreadsheets may interpret a leading operator as a formula, so the exporter prefixes those fields with an apostrophe. The download is marked private and an export is itself recorded in the audit log.

## Upgrade checks

The bundled registry includes 16 product search tools. Results still require product installation, a matching read grant and record access. A removed organization returns 404. A query containing only invisible spacing never reaches product search.

Take and verify a database backup before migrating. Revision 0038 rebuilds the folded-text GIN index to avoid an unrepresentative histogram on long job descriptions. Reserve time for the build and space for both indexes. Revision 0039 creates missing channel tables on installations that already ran an early 0037. Installations with existing channel data keep it. Verify the import, channel and audit pages on the upgraded database as well as a clean one.

Rollback across 0039 refuses to drop either table if it contains records. Stop writers and verify a restore in isolation before planning a database rollback. Prefer a forward fix when channel data exists.

Revision 0040 adds a nullable request fingerprint to `platform.usage_keys`. Migrate before starting the new API or workers. Existing receipts continue to suppress duplicate charges. Older receipts lack the original request fields, so only receipts written by the upgraded service can detect a changed amount, unit or reservation. A rollback to 0039 discards those fingerprints while preserving the usage keys. Pause writers and retain a backup before rolling back.

For a restore into an empty PostgreSQL database, provision any extensions present in the dump first. In the sandbox rehearsal an administrator installed `vector`, then the database owner restored the data without changing extension ownership or comments. Verify the migration revision, account and organization totals, installed products and existing receipts on the restored copy before routing traffic.

## Review imported listings

Go to **Job discovery** and open **Saved jobs** at `/discover/imported`. Search by title, company, location or skill. A link such as `/discover/imported?q=design&show=similar&page=2#saved` keeps the search and page when you edit or remove a listing. A different person opening the link sees only their own records.

| Filter | What appears |
| --- | --- |
| All jobs | All saved sources, newest first, in pages of 24 |
| Current | A deadline today or later, or a recent listing without a deadline |
| Check availability | No deadline and at least 30 days since publication, falling back to when it was saved |
| Past deadline | The stored calendar date is before today in your time zone |
| Possible duplicates | A repeated normalized title, named employer and location in your collection |

Open the original listing to confirm availability. A matching title and company may represent different vacancies. Compare the dates and sources before removing a copy. Saving the same source twice returns the existing entry. A second tab trying to edit or remove an older version receives the latest version and a warning. The service keeps unknown currencies unspecified and accepts decimal rates.

The REST operations under `/platform/v1/job-search` are `POST /import` to inspect a single source, `GET /imported` to list private records, `POST /imported` to save a checked draft, and `PUT` or `DELETE /imported/{job_id}` to change or remove it. Browser filters and revision warnings apply to the web form. A saved listing does not apply for a job or contact anyone.

## Check a payment

An organization owner or administrator can open **Billing**, select a product, then filter payment history by pending, paid, failed or cancelled. The newest 20 results appear first. Use the previous and next links to browse older entries. The product and status filters stay in the address. Members without financial administration rights can still view the available plans. They do not receive the history table or receipt references.

A payment is verified only after Core records the provider's verification. A browser return or a `paid` query string alone does not prove payment. If verification is pending, check the receipt before retrying the purchase. Provider outages can delay confirmation. Keep the bank reference for follow-up. Two separately verified renewals of the same plan extend the existing paid term. Replaying one receipt does not grant an extra term.

## Review active automations when someone leaves

Open **Members** and choose **Remove**. If the member owns active rules, Core shows each rule and its next scheduled run or triggering event. The default is **Pause**. A manager who is staying can choose **Transfer to me** for individual rules. A rule then uses that manager's permissions and keeps the next scheduled time. Confirm the selections together. If another person edits a rule or the scheduler advances it during review, reopen the member and review the updated list.

This review also covers bulk removals. People leaving the organization cannot transfer work to themselves. An API removal pauses all active rules of the departing person. To assign a paused rule later, have the new responsible manager review and resume it from **Automations**. The activity log records each pause or transfer.

## Retry one failed webhook

In **Webhooks**, open the subscription and find the event ID in **Delivery log**. A waiting entry already has a next attempt. A successful entry needs no action. For a failed entry, first check the receiver using the event ID. A timeout can occur after the receiver commits the event.

Choose **Retry delivery** once and confirm. The scheduler sends the same payload with the original event and delivery IDs. The receiver must verify the signature on each request and deduplicate by event ID before applying side effects. An active subscription and the original destination are required. After migration 0041, earlier attempted deliveries without a recorded destination cannot be retried. Investigate those receipts with the receiver.

## Compare AI instructions

In **AI guide**, use **Compare** beside a previous version. The preview groups changed instructions by tone, facts, wording and topics to avoid. Expand **Instructions after restoration** for the full text. **Cancel** leaves the active version unchanged. **Restore as version** adds the selected instructions to history as a new version. Approved messages retain their previous wording.

## Receive an AI usage warning

In **AI usage**, set a monthly token cap, choose a percentage and select at least one current owner or administrator. The warning goes to the selected Resana inboxes once per UTC calendar month, across all products. It lists remaining tokens, the next reset and the three products with the highest usage. Failed and cached requests do not use the allowance. Changes to recipients or the percentage do not repeat a warning that has already gone out this month. Plan limits for individual products still apply.
