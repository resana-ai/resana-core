# Resana Core · AI agents

[Introduction](index.md) · [Features](features.md) · **AI agents** · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [All products](products.md) · [فارسی](../fa/agents.md)

A support team has one opening, applicants from two channels and an offer waiting for review. Open the organization, confirm which hiring products are connected and compare the channel report with the original applications before assigning the next step.

<p align="center"><img src="../figures/ai.svg" alt="Request, assistant and review" width="496"></p>

## Try this request

> Compare the hiring channels I can access. Identify any source that did not respond and give me a 30-minute follow-up plan. Leave all applications unchanged.

Open Copilot and check the active account, product and workspace. Choose a record you can inspect yourself. If several records match, identify the intended one before continuing.

![Resana Core](../../images/assistant-guide.png)

## Check job and referral channels

```mermaid
sequenceDiagram
    actor Person
    participant Run as Workflow
    participant P0 as Kadr
    participant P1 as Moaref
    participant P2 as Ahanroba
    Person->>Run: channel_review
    Note over Person,Run: Check account, permissions and inputs
    Run->>P0: list_jobs
    P0-->>Run: Result or request for review
    Run->>P1: list_referable_jobs
    P1-->>Run: Result or request for review
    Run->>P2: list_pools
    P2-->>Run: Result or request for review
    Run-->>Person: Inspect the record and any outstanding decision
```

The diagram follows the published workflow definition. A free-form model request can choose a different route. Read the inputs and tool order below before starting.

Open a source row before trusting a total. A disconnected app produces a coverage gap. Reconnect it and run the report again before treating an empty result as zero.

Open the member in the correct organization. Compare their current role, the requested role and the person who can authorize the change. Decline a proposal if the member has changed roles in the meantime.

## Registered workflows

### Review a team invitation

`invite_teammate` · `resana.hire_copilot` · Tool sequence

**Inputs** `email`, `role`

1. `core.invite_member`

### Meetings in the next 7 days

`my_meetings` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `core.my_work`

### Pipeline and connected products

`pipeline_snapshot` · `resana.hire_copilot` · Tool sequence

**Inputs** `days`

1. `core.hiring_overview`
2. `core.list_products`

### Compare public job and project listings

`market_comparison` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `core.search_jobs`
2. `core.market_research`
3. `core.market_research`

### Check job and referral channels

`channel_review` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `kadr.list_jobs`
2. `moaref.list_referable_jobs`
3. `ahanroba.list_pools`

### Review branches and recent hires

`staffing` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `fori.list_branches`
2. `niroo.list_hires`

### Check availability and assessment kits

`interview_kit` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `vaght.list_bookings`
2. `sohbat.list_interviews`
3. `tavan.list_assessments`

### Check salary data and verification options

`offer_checks` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `shafaf.get_salary_benchmark`
2. `tik.list_verification_packages`

### Preview onboarding from a template

`onboarding_preview` · `resana.hire_copilot` · Tool sequence

**Inputs** `onboarding_template_id`

1. `pazira.draft_onboarding_plan`

### Check first-week tasks

`first_week` · `resana.hire_copilot` · Tool sequence

**Inputs** `new_hire_id`

1. `pazira.get_onboarding_status`
2. `pazira.get_first_week_plan`

### Explain this period’s hiring activity

`pipeline_insights` · `resana.hire_copilot` · Model-assisted

**Inputs** `days`

1. `core.hiring_overview`

### Search Kadr roles

`kadr_roles` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `kadr.list_jobs`

### Review Niroo hires

`niroo_hires` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `niroo.list_hires`

### Find Fori branches

`fori_branches` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `fori.list_branches`

### Inspect Ahanroba sourcing pools

`ahanroba_pools` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `ahanroba.list_pools`

### Find roles open to referrals

`moaref_roles` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `moaref.list_referable_jobs`

### My hosted appointments

`vaght_calendar` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `vaght.list_bookings`

### Review open interviews

`sohbat_interviews` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `sohbat.list_interviews`

### Find available assessments

`tavan_library` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `tavan.list_assessments`

### Compare credential checks

`tik_packages` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `tik.list_verification_packages`

### Look up role compensation

`shafaf_salary` · `resana.hire_copilot` · Tool sequence

**Inputs** `job`

1. `shafaf.get_salary_benchmark`

### Review a branch hiring funnel

`fori_branch` · `resana.hire_copilot` · Tool sequence

**Inputs** `branch_id`

1. `fori.get_branch_funnel`

### Review a hiring project's progress

`niroo_hire` · `resana.hire_copilot` · Tool sequence

**Inputs** `hire_id`

1. `niroo.get_hire_summary`

### Find openings and check my résumés

`job_search` · `resana.talent_copilot` · Tool sequence

**Inputs** `job`

1. `jaryan.search_jobs`
2. `vitrin.list_resumes`
3. `jooya.list_jooya_applications`

### Compare an offer with the market

`offer_review` · `resana.talent_copilot` · Tool sequence

**Inputs** `job`

1. `separ.list_my_cases`
2. `shafaf.get_salary_benchmark`

### Review my plan and find a mentor

`career_plan` · `resana.talent_copilot` · Tool sequence

**Inputs** `job`

1. `masir.get_next_steps`
2. `tajrobe.find_mentors`

### Review my saved jobs

`jaryan_saved` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `jaryan.list_saved_jobs`
2. `jaryan.list_tracked_applications`

### List my résumés

`vitrin_resumes` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `vitrin.list_resumes`

### Ask about pay or workplace rights

`separ_rights` · `resana.talent_copilot` · Model-assisted

**Inputs** `question`

1. `separ.ask_labor_law`

### Review my offer and contract cases

`separ_cases` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `separ.list_my_cases`

### Check applications waiting for me

`jooya_applications` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `jooya.list_jooya_applications`
2. `jooya.list_jooya_opportunities`

### Review my reading progress

`masir_library` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `masir.list_my_library`

### Show my next learning steps

`masir_next` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `masir.get_next_steps`

### Find a mentor and book a session

`tajrobe_choose_mentor` · `resana.talent_copilot` · Tool sequence

**Inputs** `topic`

1. `tajrobe.find_mentors`

### Choose an open time

`tajrobe_open_times` · `resana.talent_copilot` · Tool sequence

**Inputs** `from_run`, `offering_id`

1. `tajrobe.get_mentor_slots`

### Review a mentor session

`tajrobe_request_session` · `resana.talent_copilot` · Tool sequence

**Inputs** `from_run`, `offering_id`, `start`, `goal`

1. `tajrobe.book_session`

### Find a mentor session by code

`tajrobe_find_session` · `resana.talent_copilot` · Tool sequence

**Inputs** `code`

1. `tajrobe.search_records`

### Check my mentor sessions

`tajrobe_sessions` · `resana.talent_copilot` · Tool sequence

**Inputs** —

1. `tajrobe.list_my_sessions`

## Access and effects

<p align="center"><img src="../figures/access.svg" alt="Consent, scopes and restrictions" width="496"></p>

The list below describes registered tools. Product installation, consent, delegated scopes and the current role determine what a particular assistant can use. Direct product access and assistant access are checked separately.

`critical` × 3 · `outward` × 4 · `read` × 45 · `write` × 15

For a proposed change, compare the destination, contents, subject and effect with the source. Decline a stale proposal. After approval, open the resulting record in the product. For external actions, check the separate delivery or acceptance receipt.

[Interface and permission inventory](interfaces.md)

## Connect a model in Core

Configure inference on the Core service. Supply the credential through the server's secret manager. Keep it out of the browser, repository, image and logs. Free routes depend on provider capacity and the models currently in its catalogue.

```dotenv
CORE_AI_FREE_MODELS_ONLY=true
CORE_AI_OPENROUTER_DATA_COLLECTION=deny
CORE_AI_TRACE_CONTENT=false
```

For OpenRouter, provide `CORE_AI_OPENROUTER_API_KEY` on the server. Use a synthetic record and inspect the selected route, usage, cost, result and run identifier. A guided workflow may complete entirely through tools. Look for the actual inference receipt to confirm a model call.

## When a run stops

| Symptom | Next check |
| --- | --- |
| Tool unavailable | Check installation, account, scope and consent in that order. |
| Waiting for a decision | Inspect the revision, the eligible reviewer and required votes. |
| Incomplete model response | Keep the original draft. Inspect the finish reason and route capacity. |
| Unknown outcome after retry | Read the run history and target record before submitting another change. |

Verify the API can read memberships and the agents worker can resume a waiting request. A working sign-in page alone tells you little about background delivery. Keep one effective scheduler and compare queue lag with task completions before adding workers.

[Introduction](index.md) · [Features](features.md) · **AI agents** · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [All products](products.md)
