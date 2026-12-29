# Candidate step notifications

## What applicants receive

A recruiter can share an existing Tik, Tavan, Sohbat or Vaght invitation on an eligible Core application. Core checks the organization, application, active grant, product installation, destination and expiry before creating a step. After commit, the applicant receives a private `candidate_step` notification in their account feed. Core also queues email when the account permits it.

Both messages use the applicant’s English or Persian locale. They link to **My applications** at `/account/applications`. The user signs in there to find the current step. The invitation URL, token, employer, role, applicant details and record identifiers stay out of the message. Opening a step checks authorization, expiry and the destination again. A recipient cannot use an old notification to reopen a withdrawn invitation.

## Read messages in Core

In **Account → Notifications**, switch between **All** and **Unread**. The inbox shows ten items per page, newest first. Choose **My applications** on a step notice to view its current status. **Mark as read** changes only the selected notice. **Mark all as read** includes older pages. Neither control opens an invitation or replies to a recruiter.

Use **Email preferences** on the same page to choose which future notifications also arrive by email. Selecting **Save** leaves the inbox history intact.

## Recipient and delivery rules

- Core uses the application owner’s account and verified address. An email supplied on the application has no effect on delivery. Disabled or erased accounts receive neither channel. Accounts without a valid verified address still receive the private inbox item.
- Applicants can change email delivery in **Account → Notifications**. With no saved preferences, the Core email defaults apply. With saved preferences, only a selection containing `candidate_step` enables email. Changing this option affects future shares. Delivery eligibility is evaluated when the step is shared.
- Quiet hours defer email until the local window ends. A saved personal window takes precedence over the deployment default. If the delay would outlast the invitation, Core keeps only the inbox item.
- The step, audit record, inbox item and email queue entry share one database transaction. Repeating a share while that product’s invitation is still active returns a conflict. Removing it and sharing a new one creates a new step and a fresh notice. Reading, opening and replying do not enqueue another invitation email.
- Removing a step, or replacing an expired one, clears its inbox item and suppresses any email still queued or awaiting retry. SMTP delivery already in progress or complete cannot be recalled. Natural expiry alone can leave a historical notice. Delayed delivery or a lost SMTP acknowledgement can still result in a late or repeated email.

## Diagnose missing delivery

1. Check that the recruiter successfully created the step. Review the `application.invitation.shared` audit entry. Avoid logging invitation URLs, message bodies or email addresses.
2. Inspect the applicant’s unfiltered `GET /platform/v1/notifications` feed using their own session or authorized client. This is a private account notice with no organization ID. An organization filter excludes it.
3. If the inbox item exists but email is missing, check the saved email choices, verification and quiet hours. The notification’s `emailed_at` records queueing. Use the corresponding `messages.notification_id` to inspect status, attempts and the next delivery time. A delivered status means the SMTP server accepted the message.
4. Check the [Core worker](ResanaCoreWorkerDown.md), outbound SMTP and the configured public Core URL. The worker retries transient failures. Avoid creating another invitation to retry mail.

## Isolated verification

Use the integration harness in OpenSandbox with a disposable PostgreSQL database and Mailpit as the only SMTP destination. Keep production credentials and real applicant data out of the test environment.

```sh
uv run pytest -q tests/integration/test_step_delivery.py
```

The suite uses synthetic registrations, an isolated example invitation, the Core notification feed and SMTP delivery to Mailpit. It covers duplicate and invalid shares, recipient isolation, marking one or all notices read through the bilingual web inbox, cross-account read protection, private content, opt-out, unverified and disabled accounts, quiet hours and removal before dispatch.

## Filter the inbox

Combine category, receipt window (1, 7, 30 or 90 days) and the email-copy setting with **Unread**. The email flag indicates whether a copy was queued. It cannot establish delivery to an external mailbox. With filters active the bulk action marks only unread notices shown on the current page. The request carries at most ten message identifiers and the server restricts updates to the signed-in account. Clear filters to restore the account-wide action.
