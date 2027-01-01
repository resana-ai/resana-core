# Resana Core · Features

[Introduction](index.md) · **Features** · [AI agents](agents.md) · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [All products](products.md) · [فارسی](../fa/features.md)

A support team has one opening, applicants from two channels and an offer waiting for review. Open the organization, confirm which hiring products are connected and compare the channel report with the original applications before assigning the next step.

<p align="center"><img src="../figures/features.svg" alt="First task, feature index and AI assistant" width="496"></p>

| Guide | Before you start |
| --- | --- |
| [Review an assistant's request](features.md#topic-waiting) | Choose the organization in Copilot and open Waiting for me. The badge counts requests you can still decide. |
| [Check hiring across the organization](features.md#topic-hiring-overview) | As an owner, admin or recruiter, open the organization’s Overview and scroll to Hiring activity. |
| [Publish a job](features.md#topic-publish) | Your company has to be verified. A recruiter, admin or owner opens Hiring. |
| [Questions for applicants](features.md#topic-screening) | Open the job for editing and describe the actual work. |
| [Set up the hiring stages](features.md#topic-pipeline) | An owner or admin does this for an open job. Switch on the products you plan to use first. |
| [Let the assistant suggest the stages](features.md#topic-plan-assistant) | An owner or admin opens Hiring stages for an open job. The job title, skills, products you use and what you write here are sent to the AI. |
| [Confirm a check](features.md#topic-checklist) | In Hiring, open the application at that stage. |
| [Invite an applicant](features.md#topic-invitations) | Open an application in review, interview or offer. The product that makes the invitation has to be on. |
| [Follow up on replies](features.md#topic-followups) | Open Applicant follow-ups in the organisation menu. |
| [Start onboarding in Pazira](features.md#topic-handoff) | Pazira has to be on and the applicant hired. Nothing is sent without the applicant's own permission. |
| [Post a job to a channel](features.md#topic-broadcast) | You need a verified organisation, an open job and a connected channel. A manager does this. |
| [Conversations in Telegram and Bale](features.md#topic-bot) | Moaref has to be on, with a Telegram or Bale bot used only for this. An owner or admin does this. |
| [News about the next step](features.md#topic-notice) | Applicants choose their e-mails under Account → Notifications. |
| [Busy times from Google Calendar](features.md#topic-calendar) | Vaght has to be on and the Google connection ready in Resana. Each host connects their own main calendar. |
| [Interview meeting links](features.md#topic-meetings) | The host sets up the meeting type in Vaght. Automatic Zoom needs the host's account connected, and Meet needs permission to write to the calendar. |
| [Run a ready-made task](features.md#topic-copilot) | In Ready-made tasks, check that the products it needs are on and the tools answer. |
| [Hand several checks to the assistant](features.md#topic-checks) | Open one of your own conversations with the hiring assistant. It only sees what you are allowed to see. |
| [Send news to a team channel](features.md#topic-destinations) | The administrator of the Resana server has to add your channel: an Apprise address in CORE_ALERT_DESTINATIONS. Do not write passwords or keys in messages. |
| [Find jobs by pay and company](features.md#topic-vacancy-search) | In Jobs, choose a title or skill, a city and a work mode. |
| [Save an applicant filter](features.md#topic-applicant-views) | Open a job in Hiring. |
| [Sort your follow-ups](features.md#topic-queue-filter) | The top of the page counts all open invitations of the organisation. Choose open or reviewed first. |
| [Find an earlier task or conversation](features.md#topic-execution-history) | Ready-made tasks lists all tasks. The assistant page shows your last 100 conversations. |
| [Automate a routine](features.md#topic-automations) | Open Automations in the organisation menu. Owners and admins can use it, and an owner can open it to recruiters under Role access. |
| [Make an assistant for your organisation](features.md#topic-own-agents) | Open Our assistants in the organisation menu. The products it works with have to be on. |
| [Set how AI writes for you](features.md#topic-ai-guide) | An owner or admin opens AI guide in the organisation menu. |
| [Start the day with your own work](features.md#topic-home-brief) | Open My work in the account menu. |
| [Connect your own software](features.md#topic-keys-webhooks) | For your own program, open API keys in your account. To hear about events, open Webhooks in the organisation menu. |
| [AI use and limits](features.md#topic-ai-limits) | Open AI usage in the organisation menu. |
| [Propose a new role for a teammate](features.md#topic-member-change) | Start in the organization where you manage members. Find the colleague’s member ID and current role. A manager can request a change for a different member. Ownership changes require an owner. |
| [Search across connected products](features.md#topic-workspace-search) | Choose your workspace and sign in with access to the product you want to search. Use a title or a short distinctive phrase from an existing record. |
| [Control your profile for employers](features.md#topic-network-profile) | Sign in to the personal account whose profile you want to manage. Keep the employer workspace and your personal network profile separate. |
| [Read plan limits and renewal dates](features.md#topic-hire-usage) | Open Billing for the paying organization. Select Kadr, Niroo or Ahanroba and read the current plan, unit and expiry before comparing prices. |

![Resana Core](../../images/workspace.png)

Core records workspace membership, delegated permissions and approval decisions in PostgreSQL. Product records stay with their own services.

<a id="topic-waiting"></a>

## Review an assistant's request

<p align="center"><img src="../figures/guide-waiting.svg" alt="Review an assistant&#x27;s request" width="496"></p>

Choose the organization in Copilot and open Waiting for me. The badge counts requests you can still decide.

### Steps

1. Check the recipient, amounts, units and any defaults.
2. Edit the permitted fields or ask for changes.
3. Use Show more requests to read the next twelve.

### Worked example

Two people named Sara applied for a support role. Open the assistant’s invitation request and follow the application link before reading the proposed message.

Compare the application ID with the shortlist and check the recipient. If they differ, decline the request and ask for a new invitation for the correct record.

### Check the result

Your own requests require someone else to decide. A private request can only be decided by the named person. An expired request needs a new review.

> **Field note**
>
> Two applicants can have the same name. Check the organization and record link before approving. Ask for a new proposal if the target changed.

### Related API operations and tools

- [`GET /platform/v1/approvals`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapprovals)
- [`GET /platform/v1/approvals/{approval_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D)
- [`POST /platform/v1/approvals/{approval_id}/decision`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D%2Fdecision)
- [`core.list_approvals`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_approvals)

[Interactive chapter](../../explore.html?lang=en#guide/waiting) · [All features](features.md)

<a id="topic-hiring-overview"></a>

## Check hiring across the organization

<p align="center"><img src="../figures/guide-hiring-overview.svg" alt="Check hiring across the organization" width="496"></p>

As an owner, admin or recruiter, open the organization’s Overview and scroll to Hiring activity.

### Steps

1. Choose 7, 30 or 90 days.
2. Select a stage with applications to see which jobs have people at that stage.
3. Choose Download counts to save the visible jobs as a CSV.

### Worked example

Northlight Studio received 12 applications in 30 days. Two for Product Designer and one for Researcher are now at Interview. Mina selects Interview before downloading the counts.

The CSV should have two job rows. The interview counts add up to three. Each row still includes the counts for the other stages, without applicant names.

### Check the result

The chart shows the current stages of applications submitted during that period. The open role count reflects today’s vacancies.

> **Field note**
>
> If someone applied eight days ago and reached Interview today, choose 30 days to include that application. A seven-day view starts too late.

### Related API operations and tools

- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)

[Interactive chapter](../../explore.html?lang=en#guide/hiring-overview) · [All features](features.md)

<a id="topic-publish"></a>

## Publish a job

<p align="center"><img src="../figures/guide-publish.svg" alt="Publish a job" width="496"></p>

Your company has to be verified. A recruiter, admin or owner opens Hiring.

### Steps

1. Enter the title, city, work mode and description.
2. Fill in the lowest and highest pay and read the text once more.
3. After publishing, open the job the way an applicant sees it.

### Worked example

A design team has one hybrid opening in Shiraz. Give the vacancy a clear title, add the two on-site days to the description and enter the agreed salary band in the unit shown on the form.

Open the public job link in a private window. A reader should see the city, the days on site and the same pay range before starting an application.

### Check the result

Pause the job when you do not want new applications. If a colleague changed it in the meantime, reload the page before you save.

> **Field note**
>
> Read the published pay range as an applicant. If the upper figure is ten times the budget, compare the currency unit on the form with the original brief.

### Related API operations and tools

- [`POST /platform/v1/jobs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fjobs)
- [`GET /platform/v1/jobs/{job_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fjobs%2F%7Bjob_id%7D)
- [`PATCH /platform/v1/jobs/{job_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=patch+%2Fplatform%2Fv1%2Fjobs%2F%7Bjob_id%7D)
- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)

[Interactive chapter](../../explore.html?lang=en#guide/publish) · [All features](features.md)

<a id="topic-screening"></a>

## Questions for applicants

<p align="center"><img src="../figures/guide-screening.svg" alt="Questions for applicants" width="496"></p>

Open the job for editing and describe the actual work.

### Steps

1. Write one question per line, or ask the assistant for suggestions.
2. Before publishing, check that each question belongs to the job and decide which ones must be answered.

### Worked example

For a support position, ask applicants to describe a time they diagnosed a recurring complaint. Ask separately which shifts they can work so a reviewer can assess each answer on its own.

Preview the form as a candidate. The two questions should have distinct answers, and the form should clearly mark which ones are required.

### Check the result

An application cannot be sent while a required answer is empty. You see the answers next to the application, and the decision is yours.

> **Field note**
>
> Try answering each required question as a person changing careers. Replace requests for personal history with a concrete example of the skill the role needs.

### Related API operations and tools

- [`GET /platform/v1/jobs/{job_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fjobs%2F%7Bjob_id%7D)
- [`GET /platform/v1/applications/{application_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapplications%2F%7Bapplication_id%7D)

[Interactive chapter](../../explore.html?lang=en#guide/screening) · [All features](features.md)

<a id="topic-pipeline"></a>

## Set up the hiring stages

<p align="center"><img src="../figures/guide-pipeline.svg" alt="Set up the hiring stages" width="496"></p>

An owner or admin does this for an open job. Switch on the products you plan to use first.

### Steps

1. In Hiring, choose a job and open Hiring stages.
2. Add checks from the list or copy them from another job.
3. Give each check a name and a stage, decide whether it is required, and use the arrows to change the order.

### Worked example

Use the existing analyst opening as a starting point for a senior analyst role. Keep the work sample, add a team interview and remove the introductory test before asking anyone to confirm a check.

Reopen both jobs. The senior role should show the new stages in order, and the original analyst opening should still include its introductory test.

### Check the result

You can have up to 24 checks. Changing them clears earlier confirmations, and nobody is invited by it. Pazira is only useful after someone is hired.

> **Field note**
>
> A copied flow may include a test that only the previous team uses. Remove it before collecting confirmations so nobody has to confirm the remaining checks twice.

### Related API operations and tools

- [`GET /platform/v1/jobs/{job_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fjobs%2F%7Bjob_id%7D)
- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)
- [`core.open_page`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.open_page)

[Interactive chapter](../../explore.html?lang=en#guide/pipeline) · [All features](features.md)

<a id="topic-plan-assistant"></a>

## Let the assistant suggest the stages

<p align="center"><img src="../figures/guide-plan-assistant.svg" alt="Let the assistant suggest the stages" width="496"></p>

An owner or admin opens Hiring stages for an open job. The job title, skills, products you use and what you write here are sent to the AI.

### Steps

1. Say what you want or pick one of the suggestions.
2. Leave out personal details.
3. Read the proposal, replace your draft with it or add it to the draft, then edit and save.

### Worked example

Ask Copilot to suggest a two-stage evaluation for a warehouse coordinator. Give it the shift pattern and the job’s safety requirements. Leave names and personal details out of the request.

Read each suggested check and name the person who can verify it. Drop any stage that repeats a check already in the plan, then save the draft.

### Check the result

You can undo changes while the page is open. You can download the draft as a file or load one of up to 64 KB. The proposal sends nothing and decides nothing. Without AI you can still set the steps yourself.

> **Field note**
>
> When a draft already includes an interview, adding a second suggestion can duplicate it. Compare the two steps and keep the one with the right reviewer before saving.

### Related API operations and tools

- [`POST /platform/v1/ai/assist`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fai%2Fassist)
- [`GET /platform/v1/jobs/{job_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fjobs%2F%7Bjob_id%7D)
- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)

[Interactive chapter](../../explore.html?lang=en#guide/plan-assistant) · [All features](features.md)

<a id="topic-checklist"></a>

## Confirm a check

<p align="center"><img src="../figures/guide-checklist.svg" alt="Confirm a check" width="496"></p>

In Hiring, open the application at that stage.

### Steps

1. Look at the result in the product, then come back and confirm the check.
2. Take the confirmation back if the result changes.
3. The assistant link lets you look at the same result again.

### Worked example

An applicant completed the technical exercise yesterday. Open the attempt in Tavan and compare its job, participant and completion time with the application before confirming the check.

If the score is still under review, leave this check open. Once the result is final, confirm it in the correct application and reopen the checklist.

### Check the result

An applicant cannot move on until the required checks are confirmed. If a product is off, switch it on or ask an admin to change the steps. An applicant's reply alone never confirms a check.

> **Field note**
>
> An applicant can finish a test before the score is ready. Keep the check open until you can inspect the result in Tavan.

### Related API operations and tools

- [`GET /platform/v1/applications/{application_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`core.open_page`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.open_page)

[Interactive chapter](../../explore.html?lang=en#guide/checklist) · [All features](features.md)

<a id="topic-invitations"></a>

## Invite an applicant

<p align="center"><img src="../figures/guide-invitations.svg" alt="Invite an applicant" width="496"></p>

Open an application in review, interview or offer. The product that makes the invitation has to be on.

### Steps

1. Create the booking, interview, test or check link in Vaght, Sohbat, Tavan or Tik.
2. Paste it into the field of the same product and make sure it belongs to this applicant.

### Worked example

For the second interview, copy the guest booking link from Vaght and prepare a short invitation with the duration and the time zone. Preview it beside the intended applicant’s name.

Inspect the preview before sending. The link should lead to a choice of guest times for this interview and reveal no other candidate’s booking.

### Check the result

The applicant opens it in My applications and can say it is done, ask for help or decline. When a link is no longer valid, remove it here and cancel it in the product that made it.

> **Field note**
>
> Check the guest view before sharing. If the link opens an interviewer’s dashboard, return to the source product and copy the invitation made for the guest.

### Related API operations and tools

- [`POST /platform/v1/approvals/{approval_id}/invitation-preview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D%2Finvitation-preview)
- [`GET /platform/v1/approvals/{approval_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D)
- [`core.list_approvals`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_approvals)

[Interactive chapter](../../explore.html?lang=en#guide/invitations) · [All features](features.md)

<a id="topic-followups"></a>

## Follow up on replies

<p align="center"><img src="../figures/guide-followups.svg" alt="Follow up on replies" width="496"></p>

Open Applicant follow-ups in the organisation menu.

### Steps

1. Start with the people who asked for help.
2. Read the reply, take the follow-up, and mark it as reviewed when it is done.

### Worked example

A candidate replies that the test link expired. Take the follow-up, check the original deadline in Tavan and agree on a new window with the recruiter before sending another invitation.

Check the newest reply on the same application. Mark the follow-up resolved once the candidate can continue, so another recruiter does not repeat the invitation.

### Check the result

Open it again whenever you need to. Before you change the stage, look at the test or interview result in the product itself.

> **Field note**
>
> A request for help with a broken link needs a working replacement. Open the guest link and check its expiry before marking the reply reviewed.

### Related API operations and tools

- [`GET /platform/v1/applications/{application_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`GET /platform/v1/messages/{message_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fmessages%2F%7Bmessage_id%7D)
- [`core.my_work`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.my_work)

[Interactive chapter](../../explore.html?lang=en#guide/followups) · [All features](features.md)

<a id="topic-handoff"></a>

## Start onboarding in Pazira

<p align="center"><img src="../figures/guide-handoff.svg" alt="Start onboarding in Pazira" width="496"></p>

Pazira has to be on and the applicant hired. Nothing is sent without the applicant's own permission.

### Steps

1. In My applications, the applicant opens the job, enters a mobile number and allows their contact details and job title to be sent.
2. The employer then checks it in Pazira.

### Worked example

A new designer has accepted the offer. Ask them to open their own application, review the contact details to be shared and decide whether to let the onboarding team in Pazira use them.

Check the existing handoff status before creating another file. If consent is missing, wait for the applicant instead of entering their mobile number on their behalf.

### Check the result

If the applicant takes the permission back, no new access is given and the handover is no longer confirmed. Ask the employer about information that was already sent.

> **Field note**
>
> If a hire is missing in Pazira, check which organization received the consent. Look for an existing intake before creating a manual entry.

### Related API operations and tools

- [`POST /platform/v1/products/{product}/handoffs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fproducts%2F%7Bproduct%7D%2Fhandoffs)
- [`GET /platform/v1/handoffs/{handoff_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fhandoffs%2F%7Bhandoff_id%7D)
- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)

[Interactive chapter](../../explore.html?lang=en#guide/handoff) · [All features](features.md)

<a id="topic-broadcast"></a>

## Post a job to a channel

<p align="center"><img src="../figures/guide-broadcast.svg" alt="Post a job to a channel" width="496"></p>

You need a verified organisation, an open job and a connected channel. A manager does this.

### Steps

1. Make your own bot an administrator of the channel in Telegram, Bale or Eitaa.
2. Enter the channel and the bot token in Connections.
3. Then choose Share to channel on the job, read the text, pick the channel and confirm.

### Worked example

The recruiting team wants to share one published opening in its own channel. Select the vacancy, check which bot owns the connection and read the message with the public application link.

After the authorized send, check delivery for that channel. If it failed, check the bot’s posting rights and the saved receipt before attempting another post.

### Check the result

If you are not sure the post arrived, look at the channel first. The same text is not sent to the same channel twice. Closing the job does not delete the post.

> **Field note**
>
> A private conversation with the bot cannot prove it can post to the channel. Check that the bot has posting permission in the exact channel you selected.

### Related API operations and tools

- [`POST /platform/v1/connectors/{connection_id}/messages`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2F%7Bconnection_id%7D%2Fmessages)
- [`GET /platform/v1/workspace/deliveries`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fdeliveries)
- [`core.show_connection_health`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_connection_health)
- [`core.list_deliveries`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_deliveries)

[Interactive chapter](../../explore.html?lang=en#guide/broadcast) · [All features](features.md)

<a id="topic-bot"></a>

## Conversations in Telegram and Bale

<p align="center"><img src="../figures/guide-bot.svg" alt="Conversations in Telegram and Bale" width="496"></p>

Moaref has to be on, with a Telegram or Bale bot used only for this. An owner or admin does this.

### Steps

1. From Connections, go to the bot settings in Moaref, add the bot and test the connection.
2. Then open the bot link, start a conversation and press one of the buttons.

### Worked example

A recruiter handles referrals in Bale and uses a separate Telegram bot for general questions. Choose the correct connection in Moaref and use a private test conversation to check the reply path.

Verify the reply appears in the same conversation. If the other bot receives the update, pause further replies and check which connection owns the incoming event.

### Check the result

The test shows that messages get from Resana to Moaref. Check the private reply separately. If the bot is connected somewhere else, disconnect it there first. Eitaa can only post to channels.

> **Field note**
>
> If the connection test succeeds but buttons stay silent, check which account owns the bot and whether another installation still receives its updates.

### Related API operations and tools

- [`POST /platform/v1/connectors/{connection_id}/replies`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2F%7Bconnection_id%7D%2Freplies)
- [`POST /platform/v1/messenger/hook/ping`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fmessenger%2Fhook%2Fping)
- [`core.list_connections`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_connections)

[Interactive chapter](../../explore.html?lang=en#guide/bot) · [All features](features.md)

<a id="topic-notice"></a>

## News about the next step

<p align="center"><img src="../figures/guide-notice.svg" alt="News about the next step" width="496"></p>

Applicants choose their e-mails under Account → Notifications.

### Steps

1. Switch on Application next steps and verify your e-mail address.
2. Open My applications to answer an invitation.
3. The e-mail only links to your account, so a forwarded message does not give the private link away.

### Worked example

You are waiting for a response to one application and prefer email for the next step. Verify your address, turn on that notice and keep unrelated preferences unchanged.

Reopen preferences and compare the saved channel with the address you verified. When a notice arrives, open the application to check the requested action and deadline.

### Check the result

If an e-mail is late, check the notification setting, your verified address and quiet hours. With e-mail off, you still find the step in My applications.

> **Field note**
>
> If a link opens an empty list, compare the signed-in address with the one that received the notice. Switch accounts before requesting a replacement invitation.

### Related API operations and tools

- [`GET /platform/v1/me/notice-settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fme%2Fnotice-settings)
- [`PUT /platform/v1/me/notice-settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=put+%2Fplatform%2Fv1%2Fme%2Fnotice-settings)
- [`GET /platform/v1/notifications`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fnotifications)
- [`core.show_notice_settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_notice_settings)
- [`core.change_notice_settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=write+core.change_notice_settings)

[Interactive chapter](../../explore.html?lang=en#guide/notice) · [All features](features.md)

<a id="topic-calendar"></a>

## Busy times from Google Calendar

<p align="center"><img src="../figures/guide-calendar.svg" alt="Busy times from Google Calendar" width="496"></p>

Vaght has to be on and the Google connection ready in Resana. Each host connects their own main calendar.

### Steps

1. From Connections, open the calendars in Vaght and allow it to see your busy times.
2. Allow writing too if bookings should appear in your calendar.
3. Then try a busy hour on the booking page.

### Worked example

A panelist has a private appointment on Thursday from 10 to 11 in Tehran. Connect their Google calendar in Vaght and compare that hour with the booking page a guest sees.

The blocked hour should be absent. Check that an adjacent free slot is available and the appointment title is never exposed on the guest page.

### Check the result

A busy hour should not be on offer. Connect again if you took the permission back. After you disconnect, that calendar is no longer checked.

> **Field note**
>
> A calendar event marked free may still appear as a bookable hour. Mark a test event busy and compare the same time zone on both pages.

### Related API operations and tools

- [`POST /platform/v1/connectors/calendar/free_busy`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2Fcalendar%2Ffree_busy)
- [`GET /platform/v1/calendar/availability`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fcalendar%2Favailability)
- [`core.show_free_hours`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_free_hours)
- [`core.show_connection_health`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_connection_health)

[Interactive chapter](../../explore.html?lang=en#guide/calendar) · [All features](features.md)

<a id="topic-meetings"></a>

## Interview meeting links

<p align="center"><img src="../figures/guide-meetings.svg" alt="Interview meeting links" width="496"></p>

The host sets up the meeting type in Vaght. Automatic Zoom needs the host's account connected, and Meet needs permission to write to the calendar.

### Steps

1. Choose the service and book once as a guest to see the link.
2. If you make the Zoom or Teams link yourself, enter that one.
3. Jitsi uses the server chosen for it.

### Worked example

Two interviewers share a 30-minute slot. Choose one connected service for that interview, make a single guest booking and compare the join links on the host and guest views.

Check that both views refer to the same meeting and time. A guest should receive the participant link. Keep any host controls with the organizer.

### Check the result

If the link takes long, check the account at the service before you book again. A link you made yourself has to be cancelled by you.

> **Field note**
>
> Open the guest invitation without the host account. If it requires the host to sign in, confirm you copied the guest link before sending it.

### Related API operations and tools

- [`POST /platform/v1/connectors/zoom/availability`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2Fzoom%2Favailability)
- [`POST /platform/v1/connectors/zoom/create_meeting`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2Fzoom%2Fcreate_meeting)
- [`POST /platform/v1/connectors/zoom/cancel_meeting`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fconnectors%2Fzoom%2Fcancel_meeting)
- [`core.list_connections`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_connections)

[Interactive chapter](../../explore.html?lang=en#guide/meetings) · [All features](features.md)

<a id="topic-copilot"></a>

## Run a ready-made task

<p align="center"><img src="../figures/guide-copilot.svg" alt="Run a ready-made task" width="496"></p>

In Ready-made tasks, check that the products it needs are on and the tools answer.

### Steps

1. Choose the task and the organisation and fill in what it asks for.
2. See what it will do, in order, and press Start.
3. When it asks for permission, read the details before you say yes.

### Worked example

Choose a hiring workflow for the support team and open its first step. Check the selected organization and job before entering the application reference. Inspect the proposed write when the workflow pauses.

If the proposal targets a different vacancy, decline it. Reopen the run to see which steps produced results and which still need a decision.

### Check the result

It stops when a tool is missing, the usage limit is reached or you do not agree. Before you decide something from its report, look at the result in the product too.

> **Field note**
>
> If a task stops halfway, inspect its last completed action. Check for an existing booking or draft before starting again.

### Related API operations and tools

- [`POST /platform/v1/copilot/runs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fcopilot%2Fruns)
- [`GET /platform/v1/copilot/runs/{run_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fcopilot%2Fruns%2F%7Brun_id%7D)
- [`POST /platform/v1/copilot/runs/{run_id}/decisions`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fcopilot%2Fruns%2F%7Brun_id%7D%2Fdecisions)
- [`core.find_tools`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.find_tools)
- [`core.list_agent_runs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_agent_runs)

[Interactive chapter](../../explore.html?lang=en#guide/copilot) · [All features](features.md)

<a id="topic-checks"></a>

## Hand several checks to the assistant

<p align="center"><img src="../figures/guide-checks.svg" alt="Hand several checks to the assistant" width="496"></p>

Open one of your own conversations with the hiring assistant. It only sees what you are allowed to see.

### Steps

1. Open the work map and then Parallel checks.
2. Choose a task, enter the period or the code it needs, and start.
3. Click the title to see what it did.
4. You can stop it until it is done.

### Worked example

Before a weekly recruiting meeting, ask for separate checks of work waiting for you and outstanding approvals. Keep the organization and date range the same in both requests.

Open a record behind each count. If a request appears in both results, mention the overlap in your summary instead of counting it twice.

### Check the result

When it is done, look at the numbers and add them to your message if you like. A conversation can have up to six checks, and a repeated one shows the earlier result. These checks send nothing and work without AI.

> **Field note**
>
> A repeated check may show an earlier result. Read the time window and check the linked record before treating a number as current.

### Related API operations and tools

- [`GET /platform/v1/agents/runs/{run_id}/steps`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fagents%2Fruns%2F%7Brun_id%7D%2Fsteps)
- [`GET /platform/v1/approvals`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapprovals)
- [`core.my_work`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.my_work)
- [`core.list_approvals`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_approvals)

[Interactive chapter](../../explore.html?lang=en#guide/checks) · [All features](features.md)

<a id="topic-destinations"></a>

## Send news to a team channel

<p align="center"><img src="../figures/guide-destinations.svg" alt="Send news to a team channel" width="496"></p>

The administrator of the Resana server has to add your channel: an Apprise address in CORE_ALERT_DESTINATIONS. Do not write passwords or keys in messages.

### Steps

1. As a manager, open Team notifications and choose which news to send.
2. Only switch on a channel your team agreed to.
3. Send a test message and see whether it arrives.

### Worked example

The recruiting lead wants an internal alert when work needs review. Select one authorized team channel and choose only the relevant event. Keep candidate details out of the channel description.

Inspect the delivery record and the destination after the first event. Check the channel before using Retry so a delayed message is not sent twice.

### Check the result

Only the news you chose is sent. Look at the channel before you send again. If the service or the channel name changes, test it and switch it on again. Applicants set their own e-mails in their account.

> **Field note**
>
> Send the first test to a private team channel. Check its membership before allowing applicant-related notifications.

### Related API operations and tools

- [`GET /platform/v1/workspace/deliveries`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fdeliveries)
- [`POST /platform/v1/workspace/deliveries/{delivery_id}/retry`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fworkspace%2Fdeliveries%2F%7Bdelivery_id%7D%2Fretry)
- [`core.list_deliveries`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_deliveries)
- [`core.show_connection_health`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_connection_health)

[Interactive chapter](../../explore.html?lang=en#guide/destinations) · [All features](features.md)

<a id="topic-vacancy-search"></a>

## Find jobs by pay and company

<p align="center"><img src="../figures/guide-vacancy-search.svg" alt="Find jobs by pay and company" width="496"></p>

In Jobs, choose a title or skill, a city and a work mode.

### Steps

1. Open Filter jobs.
2. Enter the type of work, company name, date and lowest pay in toman.
3. You can keep only jobs that state their pay or verified companies.
4. Click a filter to remove it.

### Worked example

Look for remote support jobs at a chosen company with a minimum monthly salary of 35 million toman. Apply the employer and work-mode filters first, then add the pay floor.

Clear just the pay floor and compare the totals. A job without a published salary may reappear. Ask for the range before treating it as a match.

### Check the result

The pay filter and pay order only show jobs that state their pay. You can send the link of your results to others. Developers have the same filters in core.search_jobs; pay is in rial there.

> **Field note**
>
> A salary filter can hide a suitable role with undisclosed pay. Clear both the minimum and the pay sort to see those roles again.

### Related API operations and tools

- [`GET /platform/v1/search/jobs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fsearch%2Fjobs)
- [`GET /platform/v1/job-search`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fjob-search)
- [`core.find_jobs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.find_jobs)
- [`core.search_jobs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.search_jobs)

[Interactive chapter](../../explore.html?lang=en#guide/vacancy-search) · [All features](features.md)

<a id="topic-applicant-views"></a>

## Save an applicant filter

<p align="center"><img src="../figures/guide-applicant-views.svg" alt="Save an applicant filter" width="496"></p>

Open a job in Hiring.

### Steps

1. Under Advanced filters, choose the last change, documents, open required checks and the state of the invitation.
2. You can look at several stages together.
3. Press Keep in this tab; Restore brings the filters back, but not the search text.

### Worked example

Save a view for applications in review or interview that still have an open required check. Give it a recognizable name such as Interview follow-up and return to the full list.

Reopen the saved view. Pick one record from each selected stage and check for an unfinished requirement on both. A completed application should disappear when the view is refreshed.

### Check the result

An applicant has to be in one of the chosen stages and meet all other conditions. The filter is only for you, this job and this tab.

> **Field note**
>
> After restoring a view, type the name again. If the list stays empty, remove the document condition before widening the stages.

### Related API operations and tools

- [`GET /platform/v1/applications/{application_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`core.hiring_overview`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.hiring_overview)

[Interactive chapter](../../explore.html?lang=en#guide/applicant-views) · [All features](features.md)

<a id="topic-queue-filter"></a>

## Sort your follow-ups

<p align="center"><img src="../figures/guide-queue-filter.svg" alt="Sort your follow-ups" width="496"></p>

The top of the page counts all open invitations of the organisation. Choose open or reviewed first.

### Steps

1. Choose the product, reply, person, stage and deadline.
2. The most urgent come first; you can also sort by deadline or latest reply.

### Worked example

You cover interview scheduling this afternoon. Narrow the queue to Vaght, replies asking for help and deadlines due today. Take one item and open the underlying booking.

Return from the booking and verify the filters stayed in place. Find the item in your own list, then clear the product filter to check other deadlines.

### Check the result

Filters stay when you change pages. What you take on is in your own list. Remove the filters to see everything.

> **Field note**
>
> A colleague may have claimed the reply. Clear the person filter and check who is following up before contacting the applicant again.

### Related API operations and tools

- [`GET /platform/v1/workspace/home`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fhome)
- [`core.my_work`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.my_work)

[Interactive chapter](../../explore.html?lang=en#guide/queue-filter) · [All features](features.md)

<a id="topic-execution-history"></a>

## Find an earlier task or conversation

<p align="center"><img src="../figures/guide-execution-history.svg" alt="Find an earlier task or conversation" width="496"></p>

Ready-made tasks lists all tasks. The assistant page shows your last 100 conversations.

### Steps

1. Narrow the tasks by product, type and state.
2. In the assistant's history, choose the state, type and time, or search for a title.

### Worked example

An invitation draft was prepared yesterday but the conversation is no longer at the top. Filter by product and run state, then open the matching history entry before asking for another draft.

Read the step that made the draft and the latest decision. A saved draft, an approved action and a delivery receipt are three separate points to check.

### Check the result

Open the conversation to see its results, permissions and checks. Resetting the filters brings everything back. Changing the organisation clears them.

> **Field note**
>
> If a conversation disappears after switching organizations, return to the original workspace and search a distinctive phrase from the title.

### Related API operations and tools

- [`GET /platform/v1/agents/runs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fagents%2Fruns)
- [`GET /platform/v1/agents/runs/{run_id}/steps`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fagents%2Fruns%2F%7Brun_id%7D%2Fsteps)
- [`core.list_agent_runs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_agent_runs)
- [`core.list_agent_actions`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_agent_actions)

[Interactive chapter](../../explore.html?lang=en#guide/execution-history) · [All features](features.md)

<a id="topic-automations"></a>

## Automate a routine

<p align="center"><img src="../figures/guide-automations.svg" alt="Automate a routine" width="496"></p>

Open Automations in the organisation menu. Owners and admins can use it, and an owner can open it to recruiters under Role access.

### Steps

1. Describe what you want in one sentence, or choose the event, time, conditions and action yourself.
2. Try it with past events to see what would have happened in the last 30 days.
3. Then save and switch it on.
4. Tick the option to be asked if you want to agree each time.

### Worked example

A team wants a weekday reminder to review unanswered applications. Check which triggers are available, choose a supported schedule and run a trial with one matching record and one outside the conditions.

Read the trial result for each record. If both match, narrow the conditions and repeat the trial before activating the rule or raising its daily limit.

### Check the result

The history shows what happened each time. A rule stops at its daily limit and switches off after five failures in a row. If something would leave the organisation, it asks you first, unless you chose to go on without asking.

> **Field note**
>
> Review a day with several events for the same opening. If the preview would send more messages than intended, narrow the event conditions and preview again.

### Related API operations and tools

- [`GET /platform/v1/workspace/automations/triggers`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fautomations%2Ftriggers)
- [`POST /platform/v1/workspace/automations/trial`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fworkspace%2Fautomations%2Ftrial)
- [`GET /platform/v1/workspace/automations/{automation_id}/runs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fautomations%2F%7Bautomation_id%7D%2Fruns)
- [`core.list_automation_triggers`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_automation_triggers)
- [`core.try_automation`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.try_automation)

[Interactive chapter](../../explore.html?lang=en#guide/automations) · [All features](features.md)

<a id="topic-own-agents"></a>

## Make an assistant for your organisation

<p align="center"><img src="../figures/guide-own-agents.svg" alt="Make an assistant for your organisation" width="496"></p>

Open Our assistants in the organisation menu. The products it works with have to be on.

### Steps

1. Write what it should do, tick its tools and choose how much it may do.
2. Add days and a time if it should work on its own schedule.

### Worked example

Create a recruiting assistant named Morning review. Give it read access to the workspace summary and approvals list. Ask a recruiter to try the same task as a manager on a private test case.

Compare the lists with each person’s own access. A teammate should never gain a new record just because the assistant’s creator could see it.

### Check the result

It works for each person with that person's access, and asks before anything is sent outside. On a schedule it works for its owner and puts the result in the notifications.

> **Field note**
>
> Test the same read with a teammate who has fewer permissions. A scheduled result can differ because the scheduled run uses its owner’s access.

### Related API operations and tools

- [`GET /platform/v1/workspace/agents`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fagents)
- [`POST /platform/v1/workspace/agents`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fworkspace%2Fagents)
- [`POST /platform/v1/workspace/agents/{agent_id}/status`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fworkspace%2Fagents%2F%7Bagent_id%7D%2Fstatus)
- [`core.list_company_agents`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_company_agents)
- [`core.show_access_rules`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_access_rules)

[Interactive chapter](../../explore.html?lang=en#guide/own-agents) · [All features](features.md)

<a id="topic-ai-guide"></a>

## Set how AI writes for you

<p align="center"><img src="../figures/guide-ai-guide.svg" alt="Set how AI writes for you" width="496"></p>

An owner or admin opens AI guide in the organisation menu.

### Steps

1. Describe the tone, the facts it may state, words you like and topics to leave alone.
2. You can go back to an earlier version.

### Worked example

Your team writes interview invitations in plain language and signs them with the team name. Save a short tone example and list the facts the assistant must not promise, such as a guaranteed start date.

Generate a fresh draft and read it against the example. If it promises an unconfirmed date, revise the guide and request a new draft before sending anything.

### Check the result

All assistants write by this guide from the next time on. Privacy, fairness and approval rules stay the same.

> **Field note**
>
> Use a short, fictional vacancy to compare drafts after changing tone. Remove any wording that implies a benefit the company has yet to confirm.

### Related API operations and tools

- [`GET /platform/v1/workspace/ai-guide`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fai-guide)
- [`PUT /platform/v1/workspace/ai-guide`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=put+%2Fplatform%2Fv1%2Fworkspace%2Fai-guide)
- [`core.company_guide`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.company_guide)

[Interactive chapter](../../explore.html?lang=en#guide/ai-guide) · [All features](features.md)

<a id="topic-home-brief"></a>

## Start the day with your own work

<p align="center"><img src="../figures/guide-home-brief.svg" alt="Start the day with your own work" width="496"></p>

Open My work in the account menu.

### Steps

1. Read what is urgent first, then the lists.
2. Use Arrange this page to hide or move lists.
3. Under Work brief, choose the days, the time, the topics and whether it should come by e-mail.

### Worked example

You start today with two interview replies and an approval waiting for you. Move the work list above the other sections and ask for a short briefing about deadlines.

Open the first urgent item and compare its deadline with the briefing. Refresh the page to check the layout was saved for your account.

### Check the result

Only things you are allowed to see are counted. AI puts the same numbers into a few sentences, and without it you still get the lists.

> **Field note**
>
> A smaller total after a role change can reflect different access. Compare the visible records in the same organization and date range before escalating.

### Related API operations and tools

- [`GET /platform/v1/workspace/home`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fhome)
- [`GET /platform/v1/workspace/briefs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fbriefs)
- [`core.my_work`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.my_work)
- [`core.list_briefs`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_briefs)

[Interactive chapter](../../explore.html?lang=en#guide/home-brief) · [All features](features.md)

<a id="topic-keys-webhooks"></a>

## Connect your own software

<p align="center"><img src="../figures/guide-keys-webhooks.svg" alt="Connect your own software" width="496"></p>

For your own program, open API keys in your account. To hear about events, open Webhooks in the organisation menu.

### Steps

1. Choose only the permissions it needs and an end date, then copy the key; it is shown once.
2. Send it as a bearer token with X-Resana-Org.
3. For a webhook, enter an https address and choose the events of one product.

### Worked example

An internal reporting service only needs news about hiring changes. Register a private test receiver, select a supported hiring event and create a short-lived key with just the permissions that service needs.

Send a test event, check the subscription’s delivery history and match its ID to the receiver log. Store secrets separately from logs and screenshots.

### Check the result

A key belongs to one organisation and stops working when you leave it. Check the signature of every webhook. The delivery log shows every attempt and answer.

> **Field note**
>
> Use the organization that issued the key in every request. When handling retries, record the delivery identifier before applying an update a second time.

### Related API operations and tools

- [`POST /platform/v1/webhook-subscriptions`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fwebhook-subscriptions)
- [`POST /platform/v1/webhook-subscriptions/{sub_id}/test`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fwebhook-subscriptions%2F%7Bsub_id%7D%2Ftest)
- [`GET /platform/v1/webhook-subscriptions/{sub_id}/deliveries`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fwebhook-subscriptions%2F%7Bsub_id%7D%2Fdeliveries)
- [`core.show_access_rules`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_access_rules)

[Interactive chapter](../../explore.html?lang=en#guide/keys-webhooks) · [All features](features.md)

<a id="topic-ai-limits"></a>

## AI use and limits

<p align="center"><img src="../figures/guide-ai-limits.svg" alt="AI use and limits" width="496"></p>

Open AI usage in the organisation menu.

### Steps

1. Choose a period and see which product, task or model used most.
2. Set a monthly limit or switch AI off for the organisation.

### Worked example

Transcription usage increased this month. Compare the current period with the previous one, identify the requesting product and review its volume before changing the team’s budget.

Read the displayed units alongside the model name. Check the next request after an authorized limit change, then verify the team can still work on existing records without AI.

### Check the result

The limit applies to every product from the next request on. Work that does not need AI goes on.

> **Field note**
>
> When an AI draft stops, check organization-wide usage for the current month. A busy second product may have consumed the remaining budget.

### Related API operations and tools

- [`GET /platform/v1/workspace/ai-usage`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fai-usage)
- [`core.show_ai_usage`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_ai_usage)

[Interactive chapter](../../explore.html?lang=en#guide/ai-limits) · [All features](features.md)

<a id="topic-member-change"></a>

## Propose a new role for a teammate

<p align="center"><img src="../figures/guide-member-change.svg" alt="Propose a new role for a teammate" width="496"></p>

Start in the organization where you manage members. Find the colleague’s member ID and current role. A manager can request a change for a different member. Ownership changes require an owner.

### Steps

1. In Hire Copilot, identify the member, current role and proposed role.
2. Read the approval card.
3. Compare both IDs, the two roles and the named decision maker.
4. Only that authorized manager can accept this exact change.
5. Decline if any detail is wrong.

### Worked example

In the North team, ask Hire Copilot to change Mina from viewer to interviewer. Open the proposal as the named decision maker and verify Mina’s account, team and current role.

A proposal alone should leave Mina as a viewer. After approval, check Members for interviewer access. If her role has already changed, request a fresh proposal.

### Check the result

Open Members and verify the new role. If someone changed the membership before approval, reload Members and request a fresh proposal. Editing a pending role change invalidates its review.

> **Field note**
>
> When a colleague leaves and rejoins with the same title, a previous approval belongs to the old membership. Start over from the new record.

### Related API operations and tools

- [`GET /platform/v1/orgs/{org_id}/members`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Forgs%2F%7Borg_id%7D%2Fmembers)
- [`GET /platform/v1/approvals/{approval_id}`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D)
- [`POST /platform/v1/approvals/{approval_id}/decision`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fapprovals%2F%7Bapproval_id%7D%2Fdecision)
- [`core.list_members`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.list_members)
- [`core.change_member_role`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=critical+core.change_member_role)

[Interactive chapter](../../explore.html?lang=en#guide/member-change) · [All features](features.md)

<a id="topic-workspace-search"></a>

## Search across connected products

<p align="center"><img src="../figures/guide-workspace-search.svg" alt="Search across connected products" width="496"></p>

Choose your workspace and sign in with access to the product you want to search. Use a title or a short distinctive phrase from an existing record.

### Steps

1. Search in English or Persian, then narrow the results by product and date.
2. Read the total beside the source.
3. Open a result, inspect the original and return to the results.
4. Authorized recruiters can find Sohbat interview rounds by title.
5. Interview kits additionally need kit read access.

### Worked example

Search for the backend hiring round in the active organization. Select Sohbat as the source, restrict the date range and open a matching interview round from the results.

On return, compare the selected filters and total. An authorized recruiter can see a title and status, while the search result keeps candidate responses and recordings private.

### Check the result

A Sohbat row shows a title, status and link. Recordings, candidate answers, questions and evaluations stay in Sohbat. If a source cannot respond, restore that connection before interpreting an empty list.

> **Field note**
>
> If a round appears and its kit is missing, confirm that the recruiter can open the kit in the same organization. Access to the round alone is insufficient.

### Related API operations and tools

- [`GET /platform/v1/workspace/search`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fworkspace%2Fsearch)
- [`core.search_workspace`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.search_workspace)

[Interactive chapter](../../explore.html?lang=en#guide/workspace-search) · [All features](features.md)

<a id="topic-network-profile"></a>

## Control your profile for employers

<p align="center"><img src="../figures/guide-network-profile.svg" alt="Control your profile for employers" width="496"></p>

Sign in to the personal account whose profile you want to manage. Keep the employer workspace and your personal network profile separate.

### Steps

1. Review the details employers can see.
2. For an integration, inspect consent for core.network_profile:write before editing or removing this profile.
3. Ordinary account and notification settings use their existing account permissions.

### Worked example

You want to show a new portfolio to potential employers while keeping your preferred notification address unchanged. Review the existing profile and choose the details you are comfortable sharing.

Reload your own employer-facing profile and separately reopen notification preferences. An app with permission to edit ordinary account settings cannot use that permission to change your network profile.

### Check the result

Reload the profile from the same account. When an employer application can update preferences but cannot edit the network profile, open the personal profile editor in Core.

> **Field note**
>
> Changing your notification address and changing what employers see involve different permissions. Grant only the one the task needs.

### Related API operations and tools

- [`GET /platform/v1/me/network-profile`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fme%2Fnetwork-profile)
- [`PUT /platform/v1/me/network-profile`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=put+%2Fplatform%2Fv1%2Fme%2Fnetwork-profile)
- [`GET /platform/v1/me/notice-settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fme%2Fnotice-settings)
- [`core.show_talent_profile`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_talent_profile)
- [`core.show_notice_settings`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=tools&item=read+core.show_notice_settings)

[Interactive chapter](../../explore.html?lang=en#guide/network-profile) · [All features](features.md)

<a id="topic-hire-usage"></a>

## Read plan limits and renewal dates

<p align="center"><img src="../figures/guide-hire-usage.svg" alt="Read plan limits and renewal dates" width="496"></p>

Open Billing for the paying organization. Select Kadr, Niroo or Ahanroba and read the current plan, unit and expiry before comparing prices.

### Steps

1. For Kadr compare monthly screenings with reservations already made.
2. For Ahanroba choose the seat count and billing period, then check the total.
3. Niroo separates a one-time project or extension from a 30-day Plus term.
4. Check the target project before buying an extension.

### Worked example

A Kadr team has reserved 99 out of 100 screenings this calendar month. Before screening a large batch, read the remaining allowance and compare it with the Team plan for the same organization.

One more reservation fills the free allowance. After an authorized Team upgrade, the first 100 still count toward 1,000. The remaining allowance is 900 for the current month.

### Check the result

Use the verified receipt and the current entitlement to confirm a change. If an invoice is pending, check its status before starting another payment. A Kadr upgrade retains usage from this calendar month.

> **Field note**
>
> An Agency quote for three recruiters uses three times the per-seat price. Check the number of seats and payment period together before accepting.

### Related API operations and tools

- [`GET /platform/v1/plans`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fplans)
- [`GET /platform/v1/entitlements`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=get+%2Fplatform%2Fv1%2Fentitlements)
- [`POST /platform/v1/usage/reservations`](../../../src/resana_core/web/static/reference/index.html?lang=en&product=core&section=api&item=post+%2Fplatform%2Fv1%2Fusage%2Freservations)

[Interactive chapter](../../explore.html?lang=en#guide/hire-usage) · [All features](features.md)

[Introduction](index.md) · **Features** · [AI agents](agents.md) · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [All products](products.md)
