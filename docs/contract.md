# Resana Core contract

This is the contract every Resana product builds on. It covers the OAuth 2.1 / OpenID Connect server,
the upstream sign-in connector, the Platform API `/platform/v1/*` and the `core.*` events. It is the
union of what the six hire products (fori, ahanroba, kadr, moaref, pazira, niroo) call. Every endpoint
listed here keeps real state; none returns canned data. The AI layer's endpoints (`/platform/v1/ai/*`,
`/match/score`, agents, approvals, policies, MCP, sandboxes) are owned by the AI layer and listed in
their own section below.

The OpenAPI document of a running Core (`/openapi.json`, `/docs`) is the machine-readable form of the
Platform API. This page adds who may call what, which product uses it, and the event contract.

## Conventions

| Topic | Rule |
|---|---|
| Base URL | `CORE_PUBLIC_URL` (one origin for OAuth, pages and the API). The Platform API lives under `/platform/v1`. |
| Tokens | `Authorization: Bearer <Core access token>`, an RS256 JWT with `aud` containing `resana`, verified against `/.well-known/jwks.json`. |
| Token kinds | **user**: authorization-code flow for a person (`resana_actor: user`, or `agent` for a third-party/agent client). **service**: `client_credentials` of a product's manifest client (`token_type: service`, `product`). **cross-product service**: `client_credentials` for another product's API (see below). **exchanged**: RFC 8693 token Core mints for a product audience (`token_type: exchanged`, `act`). |
| Caller rule | Each route accepts a user token, a service token, or either; the "Token" column says which. On org-scoped calls a user token must belong to a member of the org (others get `404`). A service token acts only in an org that **installed** its product (`/orgs/{org_id}/products`, below); naming any other org answers `403 org_not_installed` with `org_id` and `product`, on every route, whether the org comes from the header, a query parameter or the body. People's own tokens do not depend on installation. |
| Ownership | A record named by id (path, query or body) must belong to the org the call names and, where records are a product's own (files, messages, jobs and their applications, webhook subscriptions, sequences, runs, approvals, agent memory, sandboxes, prompts, calendar events, channel postings, one-time codes, grants), to the calling product. Anything else answers `404`, exactly as an id that does not exist, so ids cannot be probed. `tests/integration/test_ownership.py` walks the route table and fails for a route that takes an id without such a check (or a documented exemption). |
| Scopes | Every Platform API route needs the Core scopes listed under Scopes (below), from user and service tokens alike; a token without them gets `403 insufficient_scope` with `WWW-Authenticate: Bearer error="insufficient_scope", scope="…"`. Tokens get the `core.*` scopes their manifest client lists (asking for `platform`, or for no core scope, gets all of them) and the product scopes the client may hold (wildcards like `kadr.*`), with the person's consent. |
| Organization | The org a call is about: `X-Resana-Org` header (Kadr, Ahanroba, Pazira), else the `org_id` query parameter (Fori, Moaref), else `tenant` (Niroo). Bodies that carry `org_id` are honoured first. A missing org is `400 org_required`. |
| Idempotency | `Idempotency-Key` on every write marked "yes": the first answer is stored per route and caller and replayed for the same key (with `Idempotent-Replayed: true`), so a retry never acts twice. A key answers one request: Core stores a SHA-256 of the canonical request (method, path and query, org, caller, JSON body with sorted keys) with it. The same key with another request is `422 idempotency_key_reused`; the same key while its first request is still running is `409 idempotency_key_in_flight` (retry shortly). A request that fails frees its key. Use one key per distinct request (per recipient, per item), as draft-ietf-httpapi-idempotency-key-header asks. On `POST /messages` the key names one message: Core stores a SHA-256 of what it names (product, org, channel, recipient, subject, text, buttons, connection), and the key with another message, such as a second recipient, is `422 idempotency_key_reused`; it is never taken as the first message again. `POST /agents/runs` and `POST /approvals` work the same way: the key (header or `idempotency_key` in the body) names one run or approval in the org, the same request again answers `200` with it, and another request under the key is `422 idempotency_key_reused`. A second request with a key whose first is still being made waits for it rather than racing it. |
| Errors | RFC 9457 `application/problem+json`: `type` (`https://docs.resana.ai/problems/<code>`), `title`, `status`, `detail`, `code` (`CORE_<CODE>`), plus fields such as `field` or `retry_after`. 429 answers carry `Retry-After`. |
| Lifetimes | Access tokens `CORE_ACCESS_TOKEN_TTL` (900 s); service tokens `CORE_SERVICE_TOKEN_TTL` (3600 s); refresh tokens `CORE_REFRESH_TOKEN_DAYS` (30) with rotation; delegated MCP tokens `CORE_MCP_DELEGATED_TOKEN_TTL` (300 s). |
| Product APIs | Validate Core JWTs yourself via JWKS: `iss` = `CORE_ISSUER`, `aud` contains your product id (service and exchanged tokens) or `resana`, `exp`, `scope`, and the org (`orgs` claim, or `org_id` on exchanged tokens). |

## OAuth 2.1 and OpenID Connect

Core is the only authorization server. Products never run their own.

| Method | Path | Notes |
|---|---|---|
| GET | `/.well-known/openid-configuration`, `/.well-known/oauth-authorization-server` | Discovery (RFC 8414 / OIDC). Lists the token-exchange grant. |
| GET | `/.well-known/jwks.json`, `/oauth/jwks` | Signing keys. Keys rotate; the previous key stays published until its tokens expire. |
| GET | `/oauth/authorize` | Authorization code with PKCE (required, S256 only), `state`, `nonce`, `prompt` (`login`, `none`), `ui_locales` (`en`, `fa`), RFC 8707 `resource`. Signed-out browsers go to `/signin?next=…`; first-party manifest clients skip the consent screen. |
| POST | `/oauth/consent` | The consent screen's form (CSRF protected). |
| POST | `/oauth/token` | `authorization_code`, `refresh_token` (rotation; reuse revokes the family), `client_credentials`, `urn:ietf:params:oauth:grant-type:token-exchange` (RFC 8693). `resource` must be `{CORE_PUBLIC_URL}/mcp` or a product's `mcp.url` (for `client_credentials`, also another product's `api_url`, below), else `invalid_target`; it is added to `aud` and kept on refresh. A replayed code revokes what it issued. |
| GET/POST | `/oauth/userinfo` | `sub`, `name`, `email`, `email_verified`, `phone_number`, `phone_number_verified`, `locale`, `zoneinfo`, `avatar_color`, `orgs`. |
| POST | `/oauth/revoke` | RFC 7009: a refresh token and its whole rotation family. Access tokens are short-lived JWTs and simply expire. |
| POST | `/oauth/introspect` | RFC 7662, for registered confidential clients only (`client_secret_basic` or `client_secret_post`; anything else is 401 `invalid_client`). `token` and optional `token_type_hint`. An access token is reported to the client it was issued to and to the product in its `aud`; a refresh token only to its own client. Active tokens answer `{active: true, token_type, scope, client_id, sub, aud, iss, exp, iat, jti, act?}` (refresh: `token_type: refresh_token`). Revoked, expired, unknown or foreign tokens, tokens of a disabled or erased account, and access tokens of a browser session that was signed out answer exactly `{"active": false}`. |
| POST | `/oauth/register` | RFC 7591 dynamic registration for MCP clients (when `CORE_ALLOW_DYNAMIC_REGISTRATION`). The answer's `scope` names only what the app may ask a person for; scopes kept for Resana's own assistant are left out. Redirect URIs are https, or plain http on `127.0.0.1` or `localhost` (RFC 8252 loopback: any port is then accepted at authorize). A host CSP cannot name is refused (`http://[::1]` or any IPv6 literal, a non-ASCII host: use punycode). The consent and sign-in pages' Content-Security-Policy `form-action` names `'self'` plus the origin of the redirect_uri the authorization request resumes at (a private-use scheme as `scheme:`), so the browser may follow the redirect after the form; every other Core page is `form-action 'self'` (the billing page adds the payment gateway). |
| GET | `/oauth/logout` | RP-initiated logout: ends the browser session; `client_id`, `post_logout_redirect_uri` (must be registered) and `state`. |

**One product calling another product's API.** A product's service client asks Core's token
endpoint with `grant_type=client_credentials`, the target's scopes, and the target named by
`audience=<product id>` or `resource=<its api_url>` (RFC 8707). For example, Fori asks for Kadr
`scope=kadr.transfers:write&audience=kadr`.

The target's manifest says which products may ask for which of its scopes
(`scopes: [{name: kadr.transfers:write, accepts_from: [fori]}]`). The calling client must also list
the scope in its own `scopes` (`fori-api: scopes: [platform, "fori.*", kadr.transfers:write]`).

The token has:
- `aud` = `[<target id>]`, plus the `resource` URL when one was given. It never includes `resana`,
  so Core's own API refuses it.
- `sub`, `client_id` and `azp` = the calling client, and `product` = the calling product.
- `token_type: service`.
- the granted scopes only.
- a lifetime of `CORE_CROSS_PRODUCT_TOKEN_TTL` (300 s).

Scopes the target does not accept from the caller are dropped. If none are left, the answer is
`invalid_scope`. Asking for two products' scopes at once is `invalid_target`.

The target checks the token as it checks any Core token: JWKS signature, `iss`, its own id in
`aud`, `exp` and `scope`. A product's ordinary service token never carries another product's
scopes.

**Token exchange (RFC 8693).** `grant_type=urn:ietf:params:oauth:grant-type:token-exchange` with
`subject_token` (a Core access token), `audience` or `resource` (a registered product), optional
`scope` and `actor_token`. The answer carries `issued_token_type`. The new token has `aud` = the
product's `mcp.audience`, the scopes the subject token holds for that product, an `act` claim
(`{sub: "resana-core", run, agent}`, nested for chains), `token_type: exchanged`, and a TTL of
`CORE_MCP_DELEGATED_TOKEN_TTL`. An exchanged token cannot be exchanged again. When the subject token
holds no scope of the product, a first-party client gets the product's agent scopes, or only those
named in `scope`; an app that registered itself and a personal API key get `invalid_scope`, and
Core's `/mcp` neither lists nor runs that product's tools for them. In process, Core's gateway
calls `resana_core.services.oauth.exchange(session, rt, subject=…, audience=…, scope=…, actor=…)`.

**Products sign people in** with "Sign in with Resana": a BFF authorization-code flow using the web
client from their manifest. Service-to-service calls use `client_credentials` of the manifest's
confidential client.

## Upstream sign-in (Google, Microsoft, GitHub, LinkedIn, any OpenID provider)

People can sign in to Core with an account at another identity provider. Products need no change:
"Sign in with Resana" shows the same buttons, and the person returns to the product's authorization
request afterwards.

| Method | Path | Notes |
|---|---|---|
| GET | `/signin/{provider}?next=` | Sends the browser to the provider. `next` must be a local path (an `/oauth/authorize?…` URL keeps a product's sign-in going); anything else is dropped. Rate limited like password sign-in. |
| GET | `/signin/{provider}/callback` | The provider's redirect URI. Register exactly `{CORE_PUBLIC_URL}/signin/{provider}/callback` at the provider. |
| POST | `/account/linked/{id}/unlink` | The security page's unlink form (CSRF protected). |

**How it works.** One OpenID Connect client drives every provider from its discovery document
(`{issuer}/.well-known/openid-configuration`, cached `CORE_LOGIN_DISCOVERY_SECONDS`). Each attempt uses
PKCE (S256), `state` and `nonce`. They are kept in a sealed (AES-GCM) cookie `resana_federation`
(HttpOnly, SameSite=Lax, path `/signin/`, lifetime `CORE_LOGIN_STATE_MINUTES`) that the callback
deletes. The code is redeemed with the client secret (`client_secret_basic` or `client_secret_post`).
The id_token is verified against the provider's JWKS: asymmetric algorithms only, issuer (plus aliases),
audience, `azp` when there are several audiences, expiry with 60 s leeway, and nonce. Outside dev and
test, every provider URL must be https. GitHub has no OpenID sign-in; a small adapter reads `/user` and
the verified primary address from `/user/emails`.

**Linking rules.**
1. A known (provider, `sub`) signs in to its linked account.
2. Otherwise the provider must vouch for the e-mail: `email_verified: true`, or Entra's `xms_edov`.
   An address the provider has not verified never creates or links an account (`federation_email_unverified`).
3. A verified address that matches a Resana account links to it, unless the provider sets
   `link_by_email: false` (`federation_link_required`).
4. **Pre-registration defence.** If that Resana account was never verified, whoever proved the address
   at the provider takes it over. The account is marked verified, its password is removed and all its
   sessions and refresh tokens are revoked. Someone who registered the address first, without being
   able to read its mail, keeps nothing.
5. With no match, a new verified account is created (no password; the person can set one later)
   and `core.user.created` is emitted.

Links and unlinks are recorded in the audit chain (`user.identity_linked`, `user.identity_unlinked`).
A link is stored in `platform.federated_identities`, unique on (provider, subject). Sign-ins show up
on the security page as "Linked account" sessions.

**Configuration.** A provider is offered only when its credentials are set.

| Provider | Variables | Notes |
|---|---|---|
| Google | `CORE_GOOGLE_CLIENT_ID`, `CORE_GOOGLE_CLIENT_SECRET` | Issuer `https://accounts.google.com` (alias `accounts.google.com`). |
| Microsoft (Entra ID) | `CORE_MICROSOFT_CLIENT_ID`, `CORE_MICROSOFT_CLIENT_SECRET`, `CORE_MICROSOFT_TENANT` (`common`) | Multi-tenant issuers are checked against the id_token's `tid`. Use a tenant GUID (not a domain) for single-tenant apps. Add the optional `email` and `xms_edov` claims, or work accounts cannot link by e-mail. |
| GitHub | `CORE_GITHUB_CLIENT_ID`, `CORE_GITHUB_CLIENT_SECRET` | OAuth app; scopes `read:user user:email`. |
| LinkedIn | `CORE_LINKEDIN_CLIENT_ID`, `CORE_LINKEDIN_CLIENT_SECRET` | "Sign In with LinkedIn using OpenID Connect"; `client_secret_post`, no PKCE. |
| Any OpenID provider | `CORE_LOGIN_PROVIDERS` | JSON keyed by provider id (`[a-z][a-z0-9-]{1,31}`): `{label, client_id, client_secret, issuer, issuer_aliases?, scopes?, token_auth?, pkce?, link_by_email?}`, or `kind: github` with `authorize_url`, `token_url`, `api_url`. Entries override presets with the same id. |

Tested end to end against a real Dex in the integration suite. The Google, Microsoft, GitHub and
LinkedIn presets are not exercised by tests, because they need real credentials.

## Platform API

"Used by" lists the products whose Core client calls the route today. It was found by scanning each
product's `platform` client, so web apps calling with user tokens are not counted. "—" means no
product client calls it yet; Core's own pages or product web apps may.

Token: **service** = a product's `client_credentials` token; **user** = a person's token; **user or service** = either. Idem. = `Idempotency-Key` ("yes": the header is required, 422 without it).

One route sits outside `/platform/v1`: `POST /webhooks/sms/kavenegar?secret=` (no token; the shared secret `CORE_SMS_WEBHOOK_SECRET`) receives Kavenegar delivery reports and incoming SMS.

### Identity, people and organizations

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/me` | user |  | — | OIDC userinfo claims plus `orgs`. |
| GET | `/me/application-resume` | user | | jooya-web | Candidate-only review metadata for the current personal upload. See the application review rules below. |
| POST | `/me/applications` | user | yes | jooya-web | Apply as the signed-in candidate for one listed opening after reviewing the letter and file. |
| GET | `/me/orgs` | user |  | — | Organizations and roles of the signed-in person. |
| POST | `/me/phone` | user |  | — | `{phone, locale?}` → `{otp_id, expires_at}`; SMS code. |
| POST | `/me/phone/verify` | user |  | — | `{code}`; sets `phone_number_verified`. |
| POST | `/orgs` | user |  | — | Creates an org with the caller as owner; `core.org.created`. Created through a product's client (its web app's token), the org starts with that product installed. |
| GET | `/users/{user_id}` | user or service |  | moaref | A person in the caller's org (user token) or known to the calling product (service token). |
| GET | `/public/orgs/{org}/appearance` | none |  | Product web apps | Verified organizations can publish light and dark theme tokens. Missing, closed and unverified organizations return 404. Without a valid color, or when branding is disabled, clients receive `{"apply_brand":false,"tokens":null}` and keep the default theme. Cache for 300 seconds. |
| GET | `/orgs/{org_id}` | user or service |  | ahanroba, fori, kadr, moaref |  |
| GET | `/orgs/{org_id}/members` | user or service |  | ahanroba, fori, kadr, moaref, pazira | Members and roles; `department` and `avatar_url` are null until Core stores them. |
| POST | `/orgs/{org_id}/invitations` | user |  | kadr | Mails an invitation page; `core.user.invited`. |
| DELETE | `/orgs/{org_id}/invitations/{invitation_id}` | user |  | — |  |
| PATCH | `/orgs/{org_id}/members/{user_id}` | user |  | — |  |
| DELETE | `/orgs/{org_id}/members/{user_id}` | user |  | — |  |
| POST | `/orgs/{org_id}/close` | user (owner) |  | — | Closes the org for everyone: it answers 404 from then on, open invitations are revoked, its published and paused marketplace jobs close in the same transaction (`core.job.closed`, `reason: org_closed`, one each, before `core.org.closed`), and `core.org.closed` goes out. Rows stay for the audit trail and billing records. |
| POST | `/orgs/{org_id}/verification` | user (owner or admin) |  | — | Ask Resana to verify the company: `{legal_name, national_id (11 digits with its check digit), registration_number?, website?, domain_email?, document_file_ids?}` (files of this org; any other id is 404). 422 for an invalid national ID, 409 while a request is pending. Answers the verification view below. |
| GET | `/orgs/{org_id}/verification` | user (member or staff) |  | — | `{org_id, company_verified, verified_at, request: {id, status, legal_name, submitted_at, reviewed_at, decision_note} \| null}`. |
| POST | `/admin/orgs/{org_id}/verification` | user (Resana staff) |  | — | `{approve, note?}` decides the pending request (404 if none); approving sets `verified_at` and emits `core.company.verified`. Products seed verified companies this way. |

### Authorization and consent

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/authz/check` | user or service |  | ahanroba, fori, kadr, moaref, pazira | Kadr `{user, relation, object}`, Ahanroba `{user, org, relation}`, Fori/Moaref/Pazira `{subject: "user:<id>", relation, object: "org:<id>"}` → `{allowed, role}`. |
| POST | `/authz/relations` | service |  | fori, kadr, moaref, pazira | `{tuples: [{user, relation, object}]}` (Kadr) or one `{subject, relation, object}`. |
| DELETE | `/authz/relations` | service |  | fori, kadr, moaref, pazira | `{tuples: [{user, relation, object}]}` (Kadr) or one `{subject, relation, object}`. |
| POST | `/otp` | service |  | ahanroba, fori, kadr, moaref, niroo, pazira | `{destination, channel?, purpose, locale}`; SMS or e-mail code. |
| POST | `/otp/{otp_id}/verify` | service |  | ahanroba, fori, kadr, moaref, niroo, pazira | `{code}` → `{verified, reason?, attempts_left?}`. |
| POST | `/grants` | service | yes | fori, moaref, niroo, pazira | Kadr `{org_id, purpose, user_id\|contact, resource, scope}`; Fori/Moaref/Pazira `{subject, audience, purpose, data}`; Niroo `{subject, purpose, audience: tenant}`. `subject` is `user:<id>` (or a bare user id) for a Resana account, which must exist (404). Any other `kind:…` subject (`hire:fori:<id>`, `transfer:fori:<id>`) is the product's own reference for someone who may have no account; it needs `contact` (422 without it). A grant naming `hire:<product>:<id>` lets the audience product read that hire. Answers `{id, grant_id, subject, created_at}`. |
| DELETE | `/grants/{grant_id}` | service |  | fori, moaref, pazira |  |
| GET | `/grants/check` | service |  | kadr | `?grant_id=` → `{grant_id, valid, purpose}`; valid only for the product the grant names. |
| POST | `/dsr/{dsr_id}/result` | service |  | ahanroba, fori, kadr, moaref, niroo, pazira | A product reports its part of a data-subject request. |
| POST | `/me/dsr` | user | yes | — | `{kind: access\|delete}` only: the subject is always the caller's own verified e-mail and mobile number, and any other field (`email`, `phone`) is ignored, so nobody can request someone else's data. `access` fans out `core.dsr.requested` at once. `delete` answers `status: scheduled` with `erase_after` (now + `CORE_DSR_ERASE_AFTER_HOURS`, 72 h): nothing is erased and products hear nothing until then (account erasure, below). Asking again while one is scheduled answers the same request. 409 `sole_owner` with `orgs: [{id, name}]` while the caller is an org's only owner: make another member an owner or close the org first. |
| GET | `/me/dsr` | user |  | — | `{items: [{id, kind, status, created_at, erase_after, cancelled_at, completed_at, export_url, products, note}]}`. `status`: `scheduled`, `cancelled`, `blocked`, `open` (products answering), `completed`. An access request's export is kept 30 days: then the scheduler deletes it and `export_url` is `null`. |
| POST | `/me/dsr/{dsr_id}/cancel` | user |  | — | Cancels a `scheduled` deletion (409 otherwise). The account page offers the same button. |

### Products, plans and billing

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/capabilities` | user or service |  | kadr | What this deployment runs: channels, AI, payments, malware scan, OCR, storage. |
| GET | `/entitlements` | user or service |  | ahanroba, fori, kadr, moaref, niroo, pazira | `{plan, plan_id, plan_name, status, limits, features, seats, usage, period, …}` of the org in the calling product; A count the plan leaves out or sets to null is written as the manifest's `unlimited_limit` (`-1` for Fori, Moaref and Pazira, `null` for Kadr), so treat any negative value as unlimited. Flags are `0` or `1`. |
| POST | `/usage` | service | yes | ahanroba, fori, kadr, moaref, niroo, pazira | `unit` (Kadr, Ahanroba, Moaref), `metric` (Fori, Pazira) or `meter` (Niroo) with `quantity` and, for work held before, `reservation_id` → `{accepted, replayed}`. Use an `Idempotency-Key` of 1–200 characters for reserved work. A confirmed receipt replays after release or expiry. A new claim on an expired hold, a claim above the remaining units or a changed report with the same key returns 409. Reconcile completed work with an expired hold before charging again. |
| POST | `/usage/reservations` | service | yes, needed | kadr | `unit`, `quantity`, `expires_in_seconds` (a day by default, a week at most) → 201 `{id, unit, quantity, left, remaining, expires_at}`; 402 `quota_exceeded` with `limit`, `used` and `reserved`. What is held counts against the limit until it is reported, given back or over. `remaining` is null without a limit. |
| DELETE | `/usage/reservations/{reservation_id}` | service | - | kadr | Gives back what was not used → `{id, freed}`. |
| GET | `/plans` | none |  | — | Plans of every product (or `?product=`). |
| PUT | `/products/{product_id}` | service |  | kadr | Register or update a product manifest (plans, limits, roles, notifications, documents); `core.product.registered`. |
| GET | `/products/{product_id}` | none |  | — | A product's public manifest (launcher data). |
| GET | `/products` | user or service |  | pazira | Registered products; `?status=active` for the org's. |
| GET | `/products/{product}/hires/{ref_id}` | service |  | pazira | Read another product's hire; needs the person's grant to the reader. |
| POST | `/products/{product}/handoffs` | user or service |  | pazira | `{user_id?, file_id, purpose}`: send a file to another product's import page; `core.handoff.created`. |
| PUT | `/orgs/{org_id}/members/{user_id}/product-roles` | user |  | — | Owner/admin sets a member's roles in a product (manifest `roles`). |
| GET | `/orgs/{org_id}/members/{user_id}/product-roles` | user or service |  | — |  |
| POST | `/orgs/{org_id}/subscription` | user |  | — | Resana staff move an org to a plan; the plan's product is installed for the org. |
| GET | `/orgs/{org_id}/products` | user or service |  | — | Installed products: `{items: [{org_id, product, installed_at, installed_by, source}]}`; `source` is `org_created`, `owner`, `checkout`, `plan_change` or `subscription` (installed by migration 0013 from an active subscription). |
| PUT | `/orgs/{org_id}/products/{product}` | user (owner or admin) |  | — | Installs a registered product: `201` the first time, `200` after; `core.product.installed` and an audit entry. 404 for an unknown product. |
| DELETE | `/orgs/{org_id}/products/{product}` | user (owner or admin) |  | — | Uninstalls: the product's service token is refused (`403 org_not_installed`) from its very next call in the org; `core.product.uninstalled` and an audit entry. `204`, or `404` if it was not installed. |
| POST | `/checkout-sessions` | service | yes | niroo | Zarinpal checkout for a plan or item → `{id, url}`. |
| GET | `/checkout-sessions/{payment_id}` | originating service | no | tajrobe | Send `X-Resana-Org` with `core.billing:read` or its write scope. Returns only `payment_id`, `org_id`, `product`, `item`, `amount_irr`, `status` and `verified_at` for a one-off checkout in an installed workspace. Accept a paid receipt only after matching all identifiers, amount and verification time. No provider call, charge or redirect occurs. |

### Notifications and messages

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/notifications` | service | yes | ahanroba, fori, kadr, moaref, pazira | Kadr sends rendered `{user_ids, kind, title, body, link}` and an optional `interview` revision (see below). Fori, Moaref, Pazira: `{recipient, template, data, channels, failover, connection_id, org_id, respect_quiet_hours}`. `recipient` is `{user_id}` or addresses (`email`, `phone`, `chat_id`) with an optional `ref`, the product's reference for someone without an account (`employee:pazira:emp_7`, at most 120 characters). Each e-mail, SMS or messenger part is the calling product's message (`X-Resana-Product` on e-mail), so `core.message.delivered` and `core.message.failed` go to that product, each naming the `notification_id` and the person as `recipient_ref` (`user:<id>` or the `ref`). With `failover: true` the channels other than `in_app` are tried in their order, one at a time: the first goes out and the rest wait as `standby`; when one fails for good (a hard bounce, retries used up, an opt-out, no bot connection), the next goes out, and once one is delivered the rest are `skipped`. Only when every channel has failed does `core.message.failed` come, once, for the last channel, with `attempts` listing each `{message_id, channel, reason}`. `connection_id` names the org's bot connection the `telegram` or `bale` part goes through, under the rule of `POST /messages`: a connection of that org (else 404) and of that messenger (else 422), and a chat that is the bot's own channel or one whose update Core delivered to the calling product, which takes the bot's updates (else `403 chat_not_reached`). Without `connection_id`, when the calling product takes a conversational bot (`messenger_bot`) of that messenger in the org, the part is not sent from another bot: it fails with reason `no_connection`. The answer is `{id, notification_id, accepted, deliveries}`. |
| GET | `/notifications` | user |  | pazira | The signed-in person's notifications across every org; naming an org (`X-Resana-Org` or `org_id`) narrows them to that org. `product` filter. |
| POST | `/notifications/read` | user |  | — | Send `{"ids":["<notification-id>"]}` to mark specific items. An omitted body or missing or null `ids` marks **all** of the caller’s unread notices. An explicit empty list now leaves all items unchanged. Clients that previously sent `[]` for “mark all” should omit `ids`. Returns 204. |
| POST | `/messages` | service | yes | ahanroba, fori, kadr, moaref, niroo, pazira | Kadr `{channel, to, subject, body}`; Ahanroba `to: {email\|phone\|profile_id}` with `kind`, `ref`, `from_name`, `headers`, `contact_hashes`; Fori `{channel, chat_id, text, buttons}`; Niroo `{channel, to, text, buttons, priority}`. Quiet hours and suppressions apply. |
| GET | `/messages/{message_id}` | service |  | ahanroba | Status of an outgoing message, or the text of an inbound reply (`text`). |
| POST | `/inbound-addresses` | service |  | kadr | A reply-to mailbox for a `ref` (Kadr resume intake). |

#### Applicant inbox

The personal feed returns `{items, unread}`. `limit` defaults to 30 and accepts 1–100. A
`candidate_step` item has no organisation ID. Omit the organisation filter to see it. A successful
share writes the step, audit entry, private notice and any eligible email queue entry in one
transaction. The account owner receives the notice. The email address on an application does
not select the recipient. The link resolves to `/account/applications`, where Core checks the
current grant and step before opening an encrypted invitation. Marking an item read does not
open, accept or complete it.

The authenticated browser inbox at `/account/notifications` supports `unread=1` and page numbers,
ten notices per page. It also controls what reaches the person by e-mail and in their own chats
(below). See the
[delivery runbook](runbooks/step-delivery.md) for quiet hours, removal, suppression and SMTP checks.

#### Interview updates

For a Kadr interview, send `interview: {"id":"int_abc","version":2}` on the rendered
notice with the organization context. Use the stable interview ID and its increasing
integer revision. Applicants and staff have separate timelines even when the same
account plays both roles. Each account, organization, product and interview is isolated.
A person choosing another time sees a request to pick a slot until the new time is confirmed.
A cancellation removes the action. A new invitation after cancellation uses a new interview ID.

The list shows only the current event of each timeline and counts it once. An additional
`history` array holds earlier revisions, newest first, with `id`, `kind`, `title` and
`created_at`. Previous links and message bodies stay out of the array. Duplicate versions
do not notify again. An event delivered late can complete a gap in the history.
Opening a replaced inbox item returns to the inbox. Acknowledging an ID includes earlier
revisions of that interview and leaves later revisions and other invitations unread.
Existing notices without revisions continue as standalone items.

#### Notice kinds, and a person's own chats

A person links their private Telegram or Bale chat with Core's bot on `/account/notifications` and
ticks which kinds arrive there. A product does nothing for this but name the right `kind`:

| `kind` | Use it for |
|---|---|
| `approval_requested` | something waits for the person's decision |
| `interview_assigned` | the person takes part in an interview |
| `offer_decision` | a candidate answered an offer |
| `application_received` | someone applied to a job the person owns |
| `candidate_step` | the person's own application has a next step |
| `message` | someone wrote to the person |
| `job_match` | a job that fits the person's search was found |
| `deadline` | something the person follows ends soon |
| `learning` | a course, an exercise or a plan step waits |
| `mention`, `automation`, `agent_run` | mentions in notes, and Core's own notices |

To subscribe a notice of your product to a person's chats:

1. Send it with `POST /notifications` to `user_ids`, or to a `recipient` with `user_id`, with
   `in_app` among the `channels` and one of the kinds above. Core copies it to the chats the person
   ticked for that kind. When `kind` is your own word (`kadr.offer_result`, or a template's name),
   name the one from the table in `topic`: the stored notice keeps your `kind`, and the person's
   settings, chats, e-mail and quiet hours follow `topic`. A `topic` outside the table is a 422;
   a notice with neither stays in the app.
2. Write a `title` that says enough in one line without private data. A chat gets the kind, the
   title and a link that asks for sign-in, never the body. Core takes phone numbers, e-mail
   addresses and amounts out of the title, but it cannot recognize a diagnosis or a reason.
3. Give a `link` to your own registered public address. The link in the chat opens the notice after
   sign-in and goes on to yours; an address outside Core and its registered products is not opened.

**In the chat.** `/today`, `/interviews`, `/applications`, `/jobs`, `/link` and `/stop` answer in
short lines. An approval the person may decide carries Approve and Reject; one that leaves the
organization asks twice, and a private or critical one, or one whose line had something taken out,
is approved only after opening it. A button works once, for its person, in its chat, for three
days, and the right to decide is checked when it is pressed. Any other text starts the Copilot for
that person in one of their organizations: it reads, everything else waits for approval, and the
chat only says that the answer is ready.

**A job application in the chat.** When Jooya sends `jooya.application.prepared`, Core reads
`GET /v1/approvals/{id}/summary` as that person and puts company, job, the names of the documents
and a link that needs sign-in in their linked chat, with the buttons in `chat_choices`. Approve
asks once more. The last press becomes `POST /v1/approvals/{id}/chat-decision` with a token that
Core signs: `aud: ["jooya"]`, `token_type: chat_decision`, `sub`, `jti` (one per button),
`approval_id`, `version` (the `confirm` of the summary they were shown), `decision` (`approved` or
`rejected`) and `via` (`telegram` or `bale`). It lives 120 seconds and has no scope, no `act` and no
`org_id`; Core's own addresses refuse it, token exchange, introspection and userinfo included. Every
press is in the audit log (`chat.button_pressed`, `chat.application_approved`,
`chat.application_rejected`) and the person gets a notice of the outcome. Without an answer from
Jooya Core says so and does not press again.

To ask for the chat itself, put `telegram` or `bale` in `channels` with only a `user_id`: the
delivery is `skipped` with `not_linked` when the person has no linked chat or did not choose the
kind (the answer does not say which). Quiet hours are the person's own, else the platform's. When
a person blocks the bot, Core stops sending there and says so in the app.

`GET /me/notice-settings` (`core.me:read`) answers `{modes, chats, digest, digest_at, quiet_hours,
kinds, chat_states}`; `PUT` (`core.me:write`) takes any of the first five, and what is left out
stays. `chat_states` is `[{provider, state, linked_at, last_sent_at}]` with `state` one of
`not_connected` (Core has no bot there), `not_linked`, `linked` or `blocked`. Copies by text
message stay off until the operator sets `CORE_NOTICE_SMS_PER_DAY`.

#### Notification templates

A `template` names copy the product declares in its manifest (`notifications:`). Core renders it
in a sandboxed Jinja environment, in the recipient's language (`recipient.locale`, else the
person's own, else `CORE_DEFAULT_LOCALE`). The template reads:

- every key of `data`;
- `product`, the calling product;
- `org_name`, Core's name for the org of the call (`org_id`, `X-Resana-Org`), in the recipient's
  language. It takes the place of a `data.org_name`, which is used only when the call names no
  org.

Two filters print dates for the reader:

- `{{ reply_by | date }}`: a Jalali date in Persian (`۱۹ آذر ۱۴۰۵`), a Gregorian one in English
  (`December 10, 2026`).
- `{{ starts_at | datetime }}`: the same date and the time in the recipient's time zone (the
  person's own, else `CORE_TIME_ZONE`): `۱۷ آذر ۱۴۰۵، ۱۴:۰۰`, `December 8, 2026, 14:00`.

Values are ISO 8601 dates (`2026-12-10`) or date-times. A date-time without an offset is the
recipient's local time. A value that is not a date prints as it was sent.

### Files and documents

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/files` | user or service |  | fori, kadr, moaref, niroo, pazira | `name` (Kadr, Moaref) or `filename` (Fori, Pazira), `content_type`, `size`, `purpose?` → upload ticket; PUT the bytes to `upload_url`. `?for=service` (service tokens) puts `upload_url` on `CORE_INTERNAL_URL`. Scanned before use. |
| POST | `/files/direct` | user or service |  | — | Multipart upload in one call → `{file_id, scan}`. |
| POST | `/files/scan` | service |  | ahanroba | Scan bytes without storing them → `{verdict, signature, engine}`. |
| PUT | `/files/{file_id}/content` | none |  | — | Upload target of a ticket (signed `exp`/`sig`). |
| GET | `/files/{file_id}/content` | none |  | niroo | Signed link, or a service bearer token. |
| GET | `/files/{file_id}` | user or service |  | kadr, pazira | `{id, name, content_type, size, sha256, scan_status, source_encoding, ...}`. |
| GET | `/files/{file_id}/url` | user or service |  | fori, kadr, moaref, niroo, pazira | `?ttl=` signed download URL → `{url, ttl, for}`. `?for=browser` (default) signs it on `CORE_PUBLIC_URL`; `?for=service` (service tokens only, else 422) on `CORE_INTERNAL_URL`, for the product's own server to fetch. |
| GET | `/files/{file_id}/text` | user or service |  | moaref | A text file's content decoded to UTF-8 (no byte-order mark); `Resana-Source-Encoding` names what it was stored in. A view: the stored bytes do not change. |
| DELETE | `/files/{file_id}` | user or service |  | fori, kadr, moaref, niroo, pazira |  |
| POST | `/documents/parse` | user or service |  | ahanroba, fori, kadr, moaref, niroo, pazira | The text of a file and the e-mail, phone and links in it; `core.document.parsed`. Only `kind` `resume` (the default) or `cv` is also read by an AI model for name, skills and the like. Any other kind (`contract`, `payslip`, `national_card`, ...) makes no model call. |
| POST | `/documents/text` | user |  | the Copilot page | Multipart `file` (PDF or DOCX, 5 MB): `{text, pages, truncated}`, at most 12,000 characters. The file and its text are not kept, and no model is called. |
| POST | `/documents/render` | user or service | yes | fori, kadr, niroo, pazira | Kadr `{html, title}`; Niroo `{html, file_name}` (answers with the PDF); Fori, Moaref, Pazira `{template, data}` with a manifest template. `core.document.rendered`. |

Text files (`text/csv`, `text/plain`, `text/calendar`, `text/html`, `application/json`) may arrive
as UTF-8 (with or without a byte-order mark) or UTF-16 with a byte-order mark (Excel's "Unicode
Text"). A declared `text/csv` or `text/plain` file may also arrive in Windows-1256 (Excel's "CSV
(Comma delimited)" on Persian or Arabic Windows) if it reads as Persian or Arabic text. Latin-1 and
other code pages are refused with 415. Core records what a text file arrived in as
`source_encoding` (`utf-8`, `utf-8-sig`, `utf-16le`, `utf-16be`, `windows-1256`; `null` for binary
files) and **never changes the bytes it stores**: a file downloads byte for byte as it was
uploaded, a byte-order mark included, so `size` and `sha256` are the uploaded file's. The download
names the stored charset (`text/csv; charset=windows-1256`, `charset=utf-16`, `charset=utf-8`).
Readers decode: `/documents/parse` reads text in its `source_encoding`, and `GET
/files/{file_id}/text` gives any text file as UTF-8. Code page 1256 has no Persian yeh, so Excel's
1256 files carry the Arabic yeh (U+064A) and Core keeps it as it is.

Signed file links name an origin; the signature does not depend on it. Links for people's browsers
are on `CORE_PUBLIC_URL`. A product's server inside the cluster or compose network often cannot
reach that origin, so it asks with `?for=service` and gets the link on `CORE_INTERNAL_URL`
(compose: `http://core:8080`; the Helm chart: the API Service; unset: `CORE_PUBLIC_URL`). Never
hand a `for=service` link to a browser.

### Marketplace, hires and hand-offs

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/jobs` | service |  | kadr, moaref | Publish a job to the Resana marketplace; `core.job.published`. Only verified companies (403 `company_not_verified`); a closed org answers 409 `org_closed`. Answers `{id, status, url, published_at}`. |
| GET | `/jobs/{job_id}` | service |  | moaref | The calling product's own job, whatever its status (`external_id`, `status`, full salary, `questions`, `closed_at`), in an org that installed it; or the board's public fields of any job open on the board (`title`, `title_en`, descriptions, `city`, `org_name`, `remote_type`, `employment_type`, `seniority`, `skills`, the salary if shown, `published_at`, `url`). Any other job answers 404. `core.jobs:read` (`core.jobs:write` includes it). |
| PATCH | `/jobs/{job_id}` | service |  | kadr | Update, pause, republish or close; `core.job.updated` (an edit or a pause), `core.job.published` (paused back to published) or `core.job.closed`. On a closed org only `{"status": "closed"}` is accepted (a no-op if the job is closed already); publishing, pausing or editing answers 409 `org_closed`. |
| GET | `/applications/{application_id}` | service |  | kadr | A marketplace application to one of the product's jobs. |
| POST | `/applications/{application_id}/status` | service |  | — | Status back to the applicant, with an optional `step` (see the event); `core.application.status_changed`. Core also reads the step from a product's `<product>.interview.scheduled` (`resana_application_id`, `starts_at`, `status`) and `<product>.offer.sent` (`application_id`, `expires_at`). |
| PUT | `/hires/{ref_id}` | service |  | — | Record a hire made in the calling product (`name`, `position_title`, `start_date`, `resana_user_id`, `consent_grant_id`, …); `core.hire.recorded`. |
| GET | `/handoffs/{handoff_id}` | user or service |  | — | The receiving product claims a hand-off. |
| POST | `/applications` | service | yes | moaref, jooya | A referral or confirmed application to a published job emits `core.application.created`. A paused or closed listing returns 409 `job_not_open` with `job_status`. |
| GET | `/search/jobs` | user or service |  | niroo | Open marketplace jobs. Combine `q`, `city`, `remote`, `employer`, `verified`, `employment`, `posted_days` (0–365), `min_pay_toman`, `disclosed` and `order` (recent, oldest, pay). Pay order requires a disclosed minimum. `fields=salary` adds the visible range in rial and ISO 8601 `posted_at` or null. `fields=posting` adds `url`, `description_fa` and `description_en`. Pass `fields=salary,posting` for both. Hidden pay stays null. A closed org's jobs never appear (nor on the board, a job page or the company page, which answer 404). |

**Application review and retries.** With the candidate's Jooya web access token, request `GET /platform/v1/me/application-resume` immediately before review. The result is `{"resume":null}` or a résumé containing only `id`, `filename` and `created_at`. Never cache it or expose a download URL. A manager, another application or a service credential cannot read this response for the candidate.

**Personal submission.** The candidate confirms the employer, contact disclosure, note and attachment. Jooya sends `POST /platform/v1/me/applications` with that person's access token, `core.apply:write` and a stable `Idempotency-Key` per approved package. The signed-in Jooya client is the only permitted caller. The employer need only install the product publishing the vacancy. The body contains these four fields.

```json
{
  "job_id": "mjob_listing",
  "org_id": "org_employer",
  "expected_resume_id": null,
  "note": "I can walk the team through the deployment plan in an interview."
}
```

Supply the exact reviewed upload ID when a file was present. The note must contain 1–2,000 characters with some non-whitespace text. Core gets the identity from the token and grants the publisher access to this job's application snapshot, including the reviewed contact data. Success returns 201 with `application_id`, `grant_id` and `status`. Hidden or mismatched jobs return 404. A 409 `questions_required` directs the candidate to the original form. A 409 `resume_changed` requires fresh review. A lost response must be retried with the same request body and key after the user returns. Neither a service credential nor a different candidate can submit it on the original candidate's behalf. Jooya does not persist this access token for a worker. Enable the new scope in production only after the access review and client consent rollout.

**Service referrals and existing installations.** On `POST /platform/v1/applications`, Jooya sends the reviewed `expected_resume_id` or explicit JSON null alongside `job_id`, `candidate_user_id`, `org_id`, `grant_id` and the confirmed `note`. The application grant must name this posting, organization and person and cover `profile.basic`, `contact` and `resume`. A different default upload, a removed file or an unavailable scan verdict stops submission with 409 `resume_changed`. Withdraw any unused grant, refresh the review and ask again. A Moaref referral without résumé permission never attaches the account default. On a lost response, resend the same body with the original idempotency key. The original receipt is returned even if the candidate has since uploaded a different résumé.

A different active application for the same person and opening returns 409 `already_applied`. After withdrawal obtain a fresh grant and a new confirmation. Reusing a pre-withdrawal grant returns 409 `consent_required`. An invalid grant or an unrelated posting returns 403 `consent_required`. A missing résumé decision returns 422. Jooya and Core must be updated together. Process or review older unpinned applications before rollout.

**Résumé access after submission.** For a product reading a personal file through an application, Core checks the installed product, job, company, candidate and active résumé permission. The service must pass both the company header `X-Resana-Org` and the exact Core `application_id` query parameter on file access, URL creation and document parsing. A different application with the same CV confers no permission. A borrowed CV cannot be parsed with `retain=false`. Update the intake and recruiter clients in the same rollout. The employer may read the shared copy but cannot delete the original upload. Core binds new employer download links to the application and checks access on each download. Withdrawal or revocation invalidates those links and stops further stage updates for that application. Older unbound download links expire on their original schedule. Already downloaded copies remain subject to the destination’s retention controls.

#### Job search

One search over Resana's own board, public job sources, the boards a person added and the
operator's MCP connectors. `GET /search/jobs` above stays the search of Resana's own board. This
is a cache of what the sources answered last, not a store of jobs: do not page through it to copy
a source.

`GET /job-search` takes a person's or a service's token with `core.jobs:read`:

| Query | Meaning |
|---|---|
| `q` | Job title or skills, at most 100 characters. An e-mail address, a link or a phone number is refused. |
| `place`, `company` | Part of the place or company as the source wrote it |
| `type` | `full_time`, `part_time`, `contract`, `temporary`, `internship` or `volunteer` |
| `days` | 0 (any), 1, 3, 7, 14 or 30 |
| `remote`, `pay` | Only remote jobs; only jobs that state their pay |
| `order` | `match` (default) or `recent` |
| `sources` | Comma separated ids; empty means every source |
| `live` | `true` also asks the sources that search per request (Jobicy, Himalayas, Hacker News and connectors); the words then leave Core. 20 calls a minute, otherwise 120. |
| `limit` | 1 to 200, 50 by default; `total` counts all of them |

A filter on something a source did not state leaves that posting out. Each of `items` has `title`,
`company`, `place`, `remote` (true, false or null), `type`, `posted_at`, `expires_at`, `pay`
(`{min, max, currency, period}`; `IRT` is toman; currency or period may be null), `pay_text` (as
the source wrote it), `tags`, `text` (plain text, at most about 1,200 characters), `url`,
`sources` (`[{source, id, url, posted_at}]`: the same job found at several sources is one item) and
`why` (`[{word, in}]` with `in` one of `title`, `skill`, `company`, `text`). `posted_at` is the
earliest date a source stated, or null.

`sources` of the answer lists every source with `id`, `name`, `state`, `count`, `fetched_at` and
`took_ms`, and `due: true` when a `live` call would ask it again. `state` is `ok`, `no_results`, `waiting` (not read yet, or being read now), `slow`,
`busy`, `unavailable`, `denied`, `missing`, `not_connected`, `needs_agreement`, `needs_words`,
`sign_in`, `not_for_keys` or `off`. Jobs of a source that failed stay for two days with the
`fetched_at` of its last answer. `GET /job-search/sources` gives each source's terms, the day they
were read and how often it may be read.

What a product must do with the answer: show the source's name and link to its `url` unchanged,
without `nofollow` or a redirect; show the date; treat `title`, `company` and `text` as untrusted
data; do not pass postings on to other sites or feeds, and do not ask for sign-up to see a posting
of `remotive`. Sources whose terms forbid passing postings on (`may_leave_resana: false`) are left
out for personal API keys and third-party apps (`not_for_keys`).

A person's token also opens their own `boards` (public boards at Greenhouse, Lever and Ashby, or a
page with schema.org `JobPosting` data; https only, public addresses only, robots.txt respected)
and `saved` searches: `{name, query, channels, schedule?, enabled?}` with `query` as the
parameters above, `channels` from `in_app`, `email`, `telegram` and `bale`, and `schedule`
`{days, at}` or null for alerts as jobs are found. `POST /job-search/filters` turns
`{text, locale}` into filters and lists in `left_out` what they cannot express; it searches nothing.

`POST /job-search/channels` takes `{provider}` (`telegram` or `bale`) and gives `{id, provider, bot,
code, expires_at}`. The channel's owner makes the bot an administrator and posts the code there within
30 minutes. New job posts of the channel then appear in `GET /job-search` as source `channels`, each
with the link of its post and without contact details; never for software outside Resana. An edited
post changes or ends its posting. The Bot API does not report deleted posts, so a posting also ends
after 30 days, by `DELETE /job-search/channels/{id}/jobs/{message_id}`, or with the channel by
`DELETE /job-search/channels/{id}`. `GET /job-search/channels` lists `{id, provider, state, title,
url, connected_at, jobs}`; `state` is `waiting`, `active`, `ended` (the bot was removed), `private`
(only public channels can be shown) or `taken` (connected by somebody else).

`POST /job-search/import` reads one job from `{input, origin?}` and saves nothing. `input` is a
link or the text of a post (at most 20,000 characters); `origin` says where a forwarded post came
from: `{platform, url, author, author_url, channel, channel_title, message_id, posted_at}` with
`platform` one of `x`, `telegram`, `bale`, `page`, `text`, `other`. The answer is

`{state, why, looks_like_job, draft, missing, origin, same}`

- `state` is `draft`, or `needs_text` with `why`: `telegram_link` or `bale_link` (these are never
  opened: ask for the text or a forwarded post) or `no_job_data` (the page states no job for
  programs, or does not allow reading it).
- `draft` has `title`, `company`, `place`, `remote`, `mode` (`remote`, `hybrid`, `on_site`), `type`
  (as above), `level` (`intern`, `junior`, `mid`, `senior`, `lead`), `pay` (as above; `IRT` is
  toman, never rial), `pay_text`, `tags`, `contacts` (`[{kind, value}]` with `kind` one of `email`,
  `phone`, `telegram`, `url`), `expires_at` and `text`. Nothing is guessed: what the post does not
  say is empty and named in `missing`, with exactly these field names.
- `same` lists jobs the person already has that look like this one: `[{id, title, company, url}]`.

An X post is read through X's public embed answer, one post for one request; pages of x.com are
never read. Another page is read only for its schema.org `JobPosting`. The words are somebody
else's: show them as data. Errors: 422 `validation_error` (`field: "input"`), 422
`link_not_supported`, 404 `post_not_found` (deleted, private or never there), 503
`source_unavailable`, 429 `rate_limited` (20 a minute for one person).

`POST /job-search/imported` keeps `{draft, origin}` after the person checked it: 201, or 200 with
the job that is there when the same post or text was saved before. `GET` lists them, `PUT` corrects
the draft and `DELETE` removes one. Only the person who saved a job sees it, contacts included; at
most 500 jobs.

Use `core.find_jobs` for a read over the most recent eligible sources. Omit `sources` to use all available sources. An explicit list must contain distinct supported IDs and cannot be empty. Set `summary_only` to receive only the deduplicated total and each source’s ID, state, matching count and fetch time. Two boards can list the same vacancy, so the sum of their counts can exceed the total.

```json
{"q":"designer","sources":["weworkremotely"],"summary_only":true}
```

Use `core.market_research` for an approved outward search. With `source` set to `all`, put `q` at the top level and pass the other filters in `filters`. Search terms can leave Core. Timer-based feeds keep their scheduled refresh. The summary option limits the tool result and does not hide the query from a live source. State the source and freshness, and identify unavailable sources separately.

```json
{"source":"all","q":"designer","filters":{"sources":["jobvision"],"summary_only":true}}
```

#### Core hiring workspace

These are browser paths relative to the public Core origin. They require a signed-in session
and CSRF validation on writes. They are separate from the service-token routes above.

| Browser route | Contract |
| --- | --- |
| `GET /orgs/{org}/jobs/{job}/pipeline` | Owners, administrators and recruiters inspect a Core job's plan. Optional `source` names another Core job in the same organisation. |
| `POST /orgs/{org}/jobs/{job}/pipeline` | Managers send `version`, `intent=save` and aligned, repeated `product`, `phase`, `title` and `rule` fields. Use `intent=clear` to remove the plan. Closed roles reject edits. |
| `POST /orgs/{org}/jobs/{job}/checks` | Recruiters or managers submit `application`, plan `version`, application `revision`, zero-based `position` and `action=verify` or `reopen`. Stale versions redirect for review. |
| `GET /orgs/{org}/follow-ups` | Recruiter queue with `view` set to `all`, `due`, `help`, `free`, `mine` or `reviewed`. Pages start at 1 and contain up to 25 items. |
| `POST /orgs/{org}/follow-ups/{step}` | Submit `revision` and `action` set to `claim`, `release`, `later`, `review` or `reopen`. Only a manager can override another recruiter's assignment. A new reply clears review and reminder state. |
| `POST /orgs/{org}/jobs/{job}/broadcast` | Managers submit an active organisation `channel` connection ID and exact `preview` for a published, unexpired Core vacancy in a verified organisation. |

Plans accept 1–24 checks with titles of 1–100 characters, ordered by `in_review`, `interview`,
`offer` and `hired`. The rules are `required` and `optional`. A changed plan invalidates prior
confirmations. Advancing requires all required checks from earlier phases, including the
availability of their products. The check records a human review. It does not execute a product
operation. A Pazira check requires `hired` and the applicant's active `pazira.onboarding` grant
for `hire:core:{application_id}`.

Broadcast accepts Telegram, Bale, Eitaa, Slack or Discord `messenger_channel` connections. Core reconstructs the
title, organisation, city and public vacancy URL server-side. A changed preview returns to review.
An existing successful receipt for the same channel and text prevents another post. New posts
are limited to 10 per minute per organisation. Check the channel after uncertain delivery.
The `hiring.channel.published` audit entry contains the provider and receipt ID.

### Outreach

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/sequences` | service | yes | ahanroba | Multi-step e-mail/SMS outreach with its enrollments → `{id, sequence_id, status, enrollments: [{ref, enrollment_id}]}`. Replies stop an enrollment. |
| GET | `/sequences/{sequence_id}` | service |  | — |  |
| PATCH | `/sequences/{sequence_id}` | service |  | ahanroba | Pause, resume or edit steps. |
| POST | `/sequences/{sequence_id}/enrollments/{enrollment_id}/stop` | service |  | ahanroba |  |
| POST | `/sequences/{sequence_id}/enrollments/{enrollment_id}/resume` | service |  | ahanroba |  |
| POST | `/suppressions` | service |  | ahanroba | `{contact_hash or contact_hashes, channel?, reason}` → `{suppressed, org_id, contact_hashes}`; stops enrollments that reach them. |
| POST | `/skills/normalize` | service |  | ahanroba | Map free-text skills to the Resana skill list. |

### Talent network

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/search/talent` | service |  | ahanroba | Opt-in talent network search: only shown fields are searched and returned. Name the company (`X-Resana-Org`): without it, people who blocked any company are left out. |
| GET | `/profiles/{profile_id}` | service |  | ahanroba | A network profile as its owner lets this org see it. |
| GET | `/me/network-profile` | user |  | — |  |
| GET | `/me/notice-settings` | user |  | — | How the person wants to be told (Notice kinds, above). |
| PUT | `/me/notice-settings` | user |  | — | Change any part of it; the rest stays. |
| PUT | `/me/network-profile` | user |  | — | The person's opt-in profile and visible fields. |
| DELETE | `/me/network-profile` | user |  | — |  |
| GET | `/me/contact-requests` | user |  | — |  |
| POST | `/me/contact-requests/{request_id}/decision` | user |  | — | `{decision}` `accept` or `decline`; accepting grants the org contact. |

### Integrations, calendar and webhooks

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/connections` | user or service |  | ahanroba, fori, kadr, vaght | Connected accounts. Personal `kind=google_calendar` requires a Vaght user session. |
| POST | `/connections` | user |  | kadr, vaght | Google Calendar uses a personal grant as described below. `{provider, bot_token, channel}` connects a channel the bot posts to (`kind: messenger_channel`, the default; checked with `getMe`, `getChat`, `getChatMember`). `{provider, bot_token, kind: "messenger_bot"}` connects a bot that converses and has no channel (Telegram or Bale; checked with `getMe` only); only a product that declares `messenger.hook_url` connects one, else 422 `messenger_hook_required`. A product whose manifest declares `messenger.hook_url` takes the bot's updates (below). |
| DELETE | `/connections/{connection_id}` | user |  | kadr, vaght | Disconnect the channel or personal grant. |
| POST | `/connectors/zoom/availability` | service | | vaght | Check the configured Zoom host mapping. |
| POST | `/connectors/zoom/create_meeting` | service | booking key | vaght | Create or recover the scheduled meeting for an approved host. |
| POST | `/connectors/zoom/cancel_meeting` | service | booking key | vaght | Cancel the meeting created for a specific booking. |
| POST | `/connectors/calendar/free_busy` | service |  | fori, kadr, niroo | Busy slots across connected calendars. |
| POST | `/connectors/{connection_id}/messages` | service | yes | fori, kadr, niroo | Post to the channel of a connected Telegram, Bale or Eitaa bot, or of a Slack or Discord incoming webhook (a Slack post cannot be changed or removed afterwards) (409 `not_a_channel` for a `messenger_bot`). |
| POST | `/connectors/{connection_id}/replies` | service | yes | moaref | A bot's reply to one chat, `{chat_id \| update_id, text, reply_to?, buttons? \| keyboard? \| remove_keyboard?}` → 202 `{message_id, status, chat_id}`. Only to a chat that wrote to the bot (Bot updates, Conversations). |
| POST | `/connectors/{connection_id}/callback-answers` | service |  | moaref | `{callback_query_id, text?, show_alert?, cache_time?}` answers a button press (`answerCallbackQuery`) the product took. |
| POST | `/connectors/{connection_id}/files` | service |  | fori, niroo | A file a person sent to the bot, kept as the product's Core file (Bot updates, Conversations). |
| POST | `/connectors/{provider}/{action}` | service | yes for writes | fori, kadr, niroo, vaght | Calendar events, meeting links and other provider actions. Google `free_busy` is exempt from key requirements. |
| POST | `/messenger/hook/ping` | user or service |  | moaref | A test delivery `{type: "ping"}` to a product's bot hook → 202 `{id, product, org_id, status}` (Bot updates, Ping). |
| GET | `/messenger/hook/pings/{ping_id}` | user or service |  | moaref | How the ping went: `status` (`pending`, `delivered`, `dead`), `attempts`, `response_status`, `error`. |
| GET | `/webhooks` | user or service |  | fori | Fori's alias of `/webhook-subscriptions`. |
| GET | `/webhook-subscriptions` | user or service |  | kadr, moaref, pazira |  |
| POST | `/webhooks` | user or service |  | fori |  |
| POST | `/webhook-subscriptions` | user or service |  | kadr, moaref, pazira | `{url, events, description?}`; deliveries signed with `Resana-Signature`. |
| PATCH | `/webhooks/{sub_id}` | user or service |  | — |  |
| PATCH | `/webhook-subscriptions/{sub_id}` | user or service |  | moaref, pazira |  |
| DELETE | `/webhooks/{sub_id}` | user or service |  | fori |  |
| DELETE | `/webhook-subscriptions/{sub_id}` | user or service |  | kadr, moaref, pazira |  |
| POST | `/webhooks/{sub_id}/test` | user or service |  | fori |  |
| POST | `/webhook-subscriptions/{sub_id}/test` | user or service |  | kadr, moaref, pazira |  |
| POST | `/webhook-subscriptions/{sub_id}/rotate-secret` | user or service |  | moaref, pazira |  |
| GET | `/webhook-subscriptions/{sub_id}/deliveries` | user or service |  | kadr, moaref, pazira |  |
| GET | `/calendar/availability` | user |  | — | The person's working hours for scheduling. |
| PUT | `/calendar/availability` | user |  | — | Replaces the hours and days off. Without `timezone` the stored one stays (before: Tehran). |

#### Vaght calendar and meeting connectors

For Google, only a `vaght-web` user may manage their own `kind=google_calendar` connection
in the selected organisation. The client requests `core.connections:write`, which covers
read access. Use `GET /connections?kind=google_calendar` for the personal list and
`DELETE /connections/{connection_id}` for removal. Send `POST /connections` with
`provider=google`, `kind=google_calendar`, `scopes` and optional `return_to`. Supply
`https://www.googleapis.com/auth/calendar.freebusy` and, for writes, also
`https://www.googleapis.com/auth/calendar.events.owned`. The return path is `/app/calendars`
with optional `/fa` or `/en` prefix, relative or on the registered Vaght origin. Creation
returns HTTP 201 with the personal connection and a Core `authorize_url` under
`/calendar/google/connect/{id}`. Finish consent in the browser. A pending connection cannot
be used for calendar actions.

The following POST actions require the installed `vaght-api` service client, product `vaght`,
`core.connectors:use` and a matching `X-Resana-Org`. Google requests carry `user_id` and
`connection_id` and operate on the primary calendar only. Include an `Idempotency-Key` on
each creation and cancellation. Keep the same key and body on retries of that operation.

| Action | Additional fields and result |
| --- | --- |
| `/connectors/google/free_busy` | `start` and `end` yield `calendars.primary.busy` intervals. A calendar error cannot establish availability. No key required. |
| `/connectors/google/create_event` | `request_id`, `start`, `end`, `summary` and optional `description`, `location` and boolean `meet`. Returns `{event_id, meet_link}`. Google invitations are suppressed. Retry `google_meet_pending` with the original identifiers. |
| `/connectors/google/cancel_event` | Supply the owned `event_id` or its original `request_id`. Core checks ownership and the current event version. |
| `/connectors/zoom/availability` | `user_id` yields `{enabled}` from the active member and account mapping. No external API call or key required. |
| `/connectors/zoom/create_meeting` | `user_id`, `request_id`, `start` and `end` yield `{meeting_id, join_url}`. Use zone-aware timestamps, no fractional seconds, and a duration of 1–1,440 whole minutes. |
| `/connectors/zoom/cancel_meeting` | `user_id` and the original `request_id`, optionally `meeting_id`. An inconsistent meeting ID is rejected. Returns `{cancelled: true}`. |

Managed Zoom uses a dedicated booking record keyed by organisation, host and request.
The create key and schedule must remain stable. A retry after an uncertain create looks up
the private meeting marker and verifies the match before reuse. Cancellation blocks future
creation for the booking. Core returns only the participant join URL and meeting ID. The
provider grant and host start URL stay outside the response. See the
[Google setup](runbooks/hire-shared.md#connect-a-hosts-google-calendar) and
[Zoom setup](runbooks/hire-shared.md#provision-automatic-zoom-meetings).

#### Organisation notification destinations

`GET /orgs/{org}/destinations` is a browser page. Members see the supported Apprise directory.
Only managers see targets and recent delivery history or submit an authenticated, CSRF-protected
`POST /orgs/{org}/destinations/{target}`. The server resolves each target from
`CORE_ALERT_DESTINATIONS`. The browser cannot supply or retrieve the secret URL.

Each post includes the current `revision` and one `action`. A stale revision returns 409.
`save` activates one or more repeated `event` names from the current catalogue. `pause`
disables an existing subscription. `test` queues a synthetic `resana.delivery.test` ping
after confirmation, limited to five per minute per organisation. It does not save a selection.

The worker matches tenant, topic, event time, enabled subscription and current product
installation. It deduplicates deliveries by target and event identity. Dispatch rechecks
subscription revision and target binding. Superseded or expired work becomes `cancelled`.
The remaining states are `pending`, `retrying`, `sent` and `failed`. Failed sends retry after
60 and 120 seconds, with at most three attempts. Outbound text is derived from the event
name. An alert omits the event payload. Use signed webhook subscriptions for structured
integration data. The [verification report](runbooks/hire-shared.md#verification-report-and-manual-checks)
separates supported adapters, receiver checks and end-to-end deployment work.

#### Bot updates

A product that declares a bot hook in its manifest receives the updates of the Telegram and Bale
bots it connects through `POST /connections`:

```yaml
messenger:
  hook_url: ${FORI_BOT_URL:-http://fori-bot:8000}/resana/updates
```

- **How Core gets them.** `CORE_MESSENGER_UPDATES` chooses per provider (default
  `{"telegram": "webhook", "bale": "poll"}`). *Webhook*: when the connection is created Core
  calls `setWebhook` with `{CORE_PUBLIC_URL}/webhooks/messengers/{connection_id}` and a random
  `secret_token`, and keeps only its SHA-256. Telegram's requests must carry it in
  `X-Telegram-Bot-Api-Secret-Token`; a wrong or missing secret, or an unknown or revoked
  connection, gets 401 `invalid_secret_token`. Telegram calls only https URLs, so where
  `CORE_PUBLIC_URL` is not https Core polls instead. *Poll*: Core calls `deleteWebhook`, and the
  scheduler's `messenger_poll` job long-polls `getUpdates` (`CORE_MESSENGER_POLL_TIMEOUT_SECONDS`)
  from the connection's offset. The scheduler has one leader, so each bot has one poller. Bale
  polls by default because whether Bale sends the secret header back is not verified.
- **Once per update.** Core stores each update once per `(connection_id, update_id)`, in the same
  transaction as `core.messenger.update_received`. A resent or replayed update is answered 200
  (`{"ok": true, "duplicate": true}`) and is not stored or delivered again.
- **Delivery.** The worker POSTs JSON to `hook_url`, at least once:
  `{type: "update", id, connection_id, org_id, provider, update_id, update}`, where `update` is
  the provider's Update object as sent. It adds the headers `Resana-Event` (`update`),
  `Resana-Delivery` (the `id`) and `Resana-Update-Id`, and `Authorization: Bearer <JWT>` signed
  by Core. The JWT's header has `typ: resana-hook+jwt`. Its claims are `iss` (Core's issuer),
  `aud` (your product id), `sub: resana-core`, `token_type: messenger_update`,
  `purpose: messenger.update`, `type` (`update`), `org_id`, `connection_id`, `update_id`,
  `delivery_id`, `body_sha256` (hex SHA-256 of the exact body) and `jti`, with
  `CORE_MESSENGER_HOOK_TOKEN_TTL` (300 s). The hook MUST:
  - verify the JWT against `/.well-known/jwks.json` with `iss`, `aud` and `typ`;
  - compare `body_sha256` with the body it received;
  - act on the body's `type`: `update`, or `ping` (below); ignore a type it does not know;
  - dedupe on `(connection_id, update_id)`;
  - answer 2xx once it has the update.

  Your API MUST refuse a token whose `typ` is `resana-hook+jwt`: it is not an access token and
  carries no scope. Updates are not strictly ordered across retries, so sort by `update_id` if
  order matters.
- **Retries and dead letters.** A non-2xx answer or a network error is retried on the webhook
  backoff (1 min, 5 min, 15 min, 1 h, 3 h, 6 h, 12 h). After the last attempt, after
  `CORE_WEBHOOK_MAX_AGE_HOURS`, or at once when the product declares no hook or is no longer
  installed in the org, the update is dead-lettered and `core.messenger.update_dead_lettered`
  goes out. A delivered update's content is cleared at once. Delivered and dead-lettered rows
  are deleted after `CORE_MESSENGER_UPDATE_RETENTION_DAYS` (7).
- **Not verified here.** `setWebhook`, `deleteWebhook` and `getUpdates` against the live Telegram
  and Bale APIs need a real bot token, which the test suite does not have. The suite tests the
  webhook by posting a real Telegram Update with the secret header to Core's endpoint, and checks
  that the test product's process receives the signed update once. Against the live Bot API it
  covers only Telegram refusing a revoked token: registering answers 422
  `connection_invalid_token`, and polling marks the connection `error` and sends
  `core.connection.failed`.
- **One taker per bot.** A bot has one webhook and one `getUpdates` reader. If another live
  connection already takes a bot's updates, connecting it as a `messenger_bot` answers 409
  `bot_in_use`, and a channel connection with it only posts.
- **Ping.** `POST /messenger/hook/ping` asks Core for a test delivery to a product's hook, as
  GitHub's ping webhook does, so the product can check its hook against Core itself. The
  product's own service token pings its own hook; an owner or admin of an org that installed the
  product pings it with `{product}` (a person's token from the product's own client may leave it
  out). The worker posts `{type: "ping", id, org_id, product}` with the same JWT (`purpose:
  messenger.update`, `type: ping`, `body_sha256`, no `connection_id` or `update_id`) and the
  header `Resana-Event: ping`. The body is Core's own: whatever the caller sends, a ping never
  carries an update, a chat or a connection, and it opens no chat for replies. A ping is tried
  once, is not retried or dead-lettered, and sends no event; `GET
  /messenger/hook/pings/{ping_id}` tells how it went (`delivered` with `response_status`, or
  `dead` with `error`, for example `HTTP 503`). Each ping is audited
  (`messenger.hook_pinged`) and limited to `CORE_MESSENGER_PING_PER_MINUTE` (5) per org and
  product, else 429 `rate_limited` with `retry_after`. A product with no hook answers 409
  `no_hook`; a product the org has not installed answers 404.

#### Conversations

A `messenger_bot` connection (or a channel connection whose updates a product takes) lets that
product talk with the people who write to the bot.

- **Who may be written to.** Only the product the connection hands its updates to, only in the
  connection's org, and only to a chat whose update Core delivered to that product through that
  connection (Core records the chat before it posts the update,
  so a hook may reply before it answers). Any other chat answers 403
  `chat_not_reached`; another product, org or connection answers 404. `POST /messages` naming
  the connection (`connection_id`) follows the same rule, apart from the connection's own
  channel. A product cannot write to arbitrary chats through a connected bot.
- **Replies.** `POST /connectors/{connection_id}/replies` with `chat_id`, or with the
  `update_id` of a delivered update (its chat), and `text` (1 to 16000 characters; above 4096
  it goes in parts, and the answer names the last). `reply_to` is
  the chat's `message_id` the reply answers. The reply is queued as a message (`kind:
  bot_reply`) and sent by the messages worker with its retries; `GET /messages/{message_id}`
  tells how it went. A permanent refusal fails the message with the provider's own error and
  sends `core.message.failed`. A revoked token also marks the connection `error` and sends
  `core.connection.failed` once. A person who blocked the bot fails only that message.
- **Buttons.** One of:
  - `buttons`: an inline keyboard, rows of `{text, callback_data}` or `{text, url}`.
    `callback_data` is 1 to 64 bytes of UTF-8 (Telegram's limit: 32 Persian letters), and a
    press comes back as a `callback_query` update. `url` is an http, https or `tg://` link.
  - `keyboard`: a one-time reply keyboard, rows of `{text}` or `{text, request_contact: true}`
    (asks for the person's phone number; private chats only, else 422).
  - `remove_keyboard: true`: removes a reply keyboard.

  A button's text is 1 to 64 characters, a row has at most 8 buttons and a keyboard at most 100
  (Core's caps). A keyboard Telegram would refuse is a 422 naming the `field` (for example
  `buttons[0][1].callback_data`), before anything is queued.
- **Button presses.** `POST /connectors/{connection_id}/callback-answers` answers a press at once
  (Telegram expects an answer within seconds): `text` (up to 200 characters) as a notice, or an
  alert with `show_alert`. Only a `callback_query_id` Core delivered to the product through this
  connection, else 404 `callback_not_found`. A provider refusal answers 422
  `provider_<reason>` (502 when worth retrying).
- **Files.** `POST /connectors/{connection_id}/files` `{update_id, file_id, org_id, name?}` fetches
  a voice note, a document or a photo a person sent and answers 201 `{file_id, name,
  content_type, size, scan_status, ...}`: the product's own Core file, read with
  `GET /files/{file_id}/content`. Only a file named in an update Core handed to this product
  (else 404), at most 20 MB (413), of a type Core takes, judged by its bytes (415). The malware
  scan is that of any upload: `scan_status` is `not_scanned` where no scanner is set, and an
  infected file is never served. Asking again answers the same file. 502 when the messenger
  gives nothing.
- **A product's shared bot.** A bot of the product itself (`CORE_BOT_TOKENS`,
  `<product>:<provider>`) serves every company. Its connection is `bot:<product>:<provider>`; a
  delivery is signed as any other, with `org_id` null in the body and the token. Replies,
  callback answers and files work for that product's service token only, and name no company,
  except that a file needs the `org_id` it is for, where the product is installed. Core reads
  such a bot only when the product declares `messenger.hook_url`. When its token becomes that of
  another bot, the chats start anew.
- **Not verified here.** A bot accepting replies, keyboards and answers needs a real bot token.
  Against the live Telegram API the suite covers a revoked token: connecting a `messenger_bot`
  answers 422 `connection_invalid_token`, answering a press answers 422
  `provider_invalid_token`, and a queued reply fails with Telegram's `Unauthorized`. Bale's API
  is not reachable from the test network.

### Reference data and audit

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/reference/holidays` | user or service |  | kadr, niroo, pazira | Iranian public holidays, Gregorian or Jalali `year`. |
| POST | `/audit/events` | service | optional | kadr | One audit event into the org's hash chain. With an `Idempotency-Key` the same request sent again (after a lost answer) adds no second entry; so does `POST /audit`. |
| GET | `/audit/events` | user or service |  | — | The org's audit trail (admins). |
| GET | `/reference/labor-law/packs` | user or service |  | pazira | Newest effective labor-law pack (`?year` Jalali, `as_of`); 404 when none applies. |
| GET | `/reference/labor-law/packs/{version}` | user or service |  | — |  |
| POST | `/reference/labor-law/packs` | user |  | — | Staff publish a reviewed pack `{year, effective_from, source_ref, reviewed_by, values}`; `core.reference.released`. |
| POST | `/audit` | service | optional | ahanroba | Batch of up to `CORE_AUDIT_BATCH_MAX` events. |

### AI layer (owned by core-ai)

The README's [AI layer](../README.md#ai-layer) section explains the design, and
[`docs/adr/ai-layer`](adr/ai-layer) records the decisions. Every model call is routed by Core over
free OpenRouter models by default (`CORE_AI_FREE_MODELS_ONLY`), with personal values masked before
they leave, and is metered against the org × product budget of the plan (402 `ai_budget_exceeded`
and `core.ai.budget_exceeded` when it runs out).

**Models**

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| PUT | `/ai/prompts/{prompt_id}` | service |  | — |  |
| GET | `/ai/prompts/{prompt_id}` | service |  | — |  |
| POST | `/ai/chat/completions` | user or service |  | ahanroba, kadr, niroo | Every product shape of `/ai/chat/completions`. With `prompt_id` a registered prompt runs: `input` (Kadr) or `variables` (Ahanroba) fill its template and `messages` (Niroo) follow it. Without it the call is a raw chat over `messages` routed by `route` or `model`, like the OpenAI-compatible endpoint. **Limit:** a call ends within `CORE_AI_TIMEOUT_SECONDS` (90) from start to answer, over every model tried, every correction of a wrong JSON answer and all waiting; `timeout_seconds` asks for less. The first attempt gets 55 s of it (`CORE_AI_FIRST_ATTEMPT_SECONDS`); a stuck or lost request is then made once more with the rest. The answer says it in `resana.limit_seconds` (raw chat). Set your own waiting time to the limit plus 5 s. When the caller hangs up, Core stops the model call and logs it as `cancelled`. The same holds for `/ai/openai/v1/chat/completions` and `/ai/completions`; a stream ends at the same limit. |
| POST | `/ai/openai/free/v1/chat/completions` | user or service |  | Jooya | [Text drafts with an explicit zero-price receipt](free-drafts.md) |
| POST | `/ai/openai/v1/chat/completions` | user or service |  | — | OpenAI Chat Completions, routed: `model` is a route (`fast`, `smart`, …) or a model id. |
| GET | `/ai/openai/v1/models` | user or service |  | — |  |
| POST | `/ai/completions` | service |  | fori | Fori: `{"prompt": "fori.polish_text", "input": {...}}` runs `prompts/fori/polish_text`. `output` is the prompt's `text` (or `output`) field when its schema has one, otherwise the whole structured output. |
| POST | `/ai/embeddings` | user or service |  | ahanroba |  |
| POST | `/ai/rerank` | user or service |  | ahanroba | Order documents by relevance: embedding cosine when an embedding model answers, BM25 otherwise (`method` says which). |
| POST | `/ai/audio/transcriptions` | user or service |  | fori, niroo | Speech to text. |
| POST | `/match/score` | user or service |  | ahanroba, kadr, niroo | Niroo `{criteria, text}` or Ahanroba `{requirements: {must_have, nice_to_have}, candidate}` → evidence-based score. |

**Policy and approvals.** Every action has a class: `read`, `write`, `outward` (reaches someone
outside the org: a mail, an offer, a post) or `critical` (money, contracts, deletion). The class is
the stricter of the one the product's manifest declares for the tool and the one the caller names.
An agent acts under an autonomy mode (`observe`, `suggest`, `act_with_approval`,
`autonomous_within_limits`) with daily caps per class. `critical` actions always wait for a
person. `outward` actions wait for one too, unless a person (signed in again, see
`/agents/autonomy-profiles`) set `autonomous_within_limits` and the daily outward cap has room.
`write` waits under `suggest` or once its daily cap is used up, and `observe` only reads. A person's own profile counts
before the default, but never beyond the profile their company set: the stricter mode and the lower cap hold. A person whose account is disabled or erased gets
nothing done in their name: `deny` from policy, 422 for a new approval, 409 for a message to a run.

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/policies/check` | user or service |  | fori, moaref, niroo, pazira | `{agent, action: "<product>.<tool>" (or product + tool), subject: "user:<id>" (or on_behalf_of), tool_class (or Niroo's class), profile?}` → `{decision: allow \| approval \| deny, reason, autonomy, tool_class, approval_id?}`. A product checks only its own actions. A person's token always asks for that person, whatever `subject` says. **An approved approval leaves a pass that one matching check uses, and only for the approved content.** Send `arguments`: the tool's arguments as Core's gateway sent them, **before you fill in your defaults** (with your defaults an approved call never matches). Core compares them with what the person approved, after an edit with the edited content. **A field that is null is the same as one left out**, on both sides; key order, text escaping and `5` or `5.0` make no difference either. With other content, or without `arguments`, a pass that has content is not used and the answer is `approval`; only an approval without any payload leaves a pass that needs none. If you ask for the yes yourself, send the same object as `payload` to `/approvals`, and put names and other words for the person in `summary`; leave `run_id` out of that `/approvals` request, because an approval that belongs to a run leaves no pass (Core goes on with the run itself). Send `run_id` (the token's `act.run`) too: then only a pass of that run counts. Core withdraws a grant that is still unused as soon as the approved call has ended, also when it failed. |
| POST | `/approvals` | user or service | yes (header or `idempotency_key`) | ahanroba, moaref, niroo, pazira | The union of the products' shapes: `action` or `tool` (or `kind`), `tool_class`/`class`, `subject`/`on_behalf_of`, `title`, `summary` (text or `{en, fa}`), `payload`, `editable` (the fields a decider may change), `approver_ids` or `approver_role`/`required_role`, `review_url`, `callback_ref`, `run_id`, `expires_at`, `subject_only`. `subject_only: true` is for what an employer must not learn (Shafaf's anonymous salary): only the person in `subject` can list, read and decide it, owners and admins get 404, its events name no person, and it stays out of the org's audit log, ledger, webhooks, alerts and automations. It takes no `approver_ids`, `approver_role` or `requested_by` of the same person. An MCP tool asks for the same when Core holds its call by setting `_meta: {"ai.resana/subject-only": true}`; the run that called it is then closed to managers too. 201 when created, 200 for a replay. Deciders are notified; `core.approval.requested`. |
| GET | `/approvals` | user or service |  | ahanroba | Filter by `status`, `product`, `subject`, `agent` or `run_id`. A service sees its product's approvals. People can pass `actionable=true` for live requests they can decide. Returns `items`, `total` and `next`. Pass `next` as `before` with the same filters and `limit` (1–200, default 50) until null. |
| GET | `/approvals/{approval_id}` | user or service |  | — | Same visibility as the list; others get 404. `amounts` says every amount of money in `payload` in words, with its unit: `[{field, name, fa, en}]`; show it beside the value. `not_said` names the fields the assistant left out: `known: true` when the default of the tool's schema was written into `payload` (the card marks it "Not given, so:"), `known: false` when the product decides. |
| POST | `/approvals/{approval_id}/invitation-preview` | user | | Core | A person who can decide a pending team invitation can preview the email with optional `edits`. This creates no invitation or secret link. |
| POST | `/approvals/{approval_id}/decision` | user or service |  | ahanroba, niroo | `{decision: approve \| reject \| request_changes, edits?, note?}`. A service decides only for a person it verified (`on_behalf_of: usr_…`, Niroo's bot buttons); an agent token never decides. Nobody decides their own request. 409 once decided. `core.approval.decided`; a Core run waiting on it is queued again with the edited payload. |
| PUT, POST | `/approvals/{approval_id}/outcome` | service |  | — | What happened after the approval: `{status, result?}`. |

**Agent runs.** Core runs its own agents (`executor: core`, like `resana.hire_copilot`) in the
`agents` role. Products whose agents run in their own code register runs and report them here, so a
person sees every agent in one place.

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| GET | `/agents/definitions` | user or service |  | — | Agents, their tools, autonomy and playbooks (`?locale=en\|fa`). |
| POST | `/agents/runs` | user or service | yes (header or `idempotency_key`) | ahanroba, niroo | A person starts a Core agent for themselves: `{agent, message? \| goal? \| playbook + inputs?, title?, autonomy?, budget?, answer_only?}`. A service registers a run of its own agent (`agent` or Ahanroba's `kind`, `subject_ref`, `status`, `on_behalf_of`/`requested_by`, a member of the org). 201, or 200 for a replay. |
| POST | `/ai/assist` | user |  | every product | Reads what a page shows: `{product, surface, task, locale, title?, context, labels?, instruction?, refresh?}`; `task` is `summarize`, `classify`, `suggest`, `explain` or `draft`. Numbers that were not given are dropped or sent back once. `source` is `rules` (a plain summary) when there is no checked model answer, and `reason` says why. |
| POST | `/ai/classify` | user |  | every product | Gives each of up to 25 `items` one of `labels`, or none. |
| POST | `/ai/refine` | user |  | every product | Proposes a better version of one text: `{product, surface, field?, text, action, instruction?, facts?}`. Saves nothing. `status`: `ok`, `unchanged`, `off`, `limit`, `busy` or `refused`. |
| POST | `/copilot/runs` | user | yes (header) | every product | `{goal, locale}` starts Career Copilot (talent products) or Hire Copilot; 202 with `{id, status, answer, steps, pending_approval_id}`. `GET /copilot/runs/{run_id}` reads it, `POST /copilot/runs/{run_id}/decisions` decides its approval (`{approval_id, decision}`). Only the person who started the run sees it. |
| GET | `/agents/runs` | user or service |  | — | `status`, `agent`, `limit`, `roots_only` (default false), `q` (title, first message, answer), `kind` (`chat`, `plan`, `brief`), `product` (used one of its tools), `days`, `used_tools`, `mine`; `next` is the `before` of the following page. Owners and admins see the org's runs, others their own; a service sees its product's. |
| GET | `/agents/runs/{run_id}` | user or service |  | — | The run with `pending_approvals`, `trace_id` (its OpenTelemetry trace) and, unless `steps=false`, `step_list`. |
| PATCH | `/agents/runs/{run_id}` | service |  | ahanroba | A product reports its run: `status`, `output`, `error`, `usage`, `title`, `reason`. A terminal status emits `core.agent.run_completed`. |
| PUT | `/agents/runs/{run_id}/title` | user |  | — | `{title}` names a conversation (empty: its first message again). Only the person who started it or it acts for. |
| POST | `/agents/runs/{run_id}/cancel` | user or service |  | — | Stops the run at its next step. |
| POST | `/agents/runs/{run_id}/messages` | user or service |  | — | `{content, answer_only?}` continues a conversation. For a Core run acting for a person, only that person may send a follow-up. A manager with access to shared history receives 403 for another person's conversation. A new turn on a finished Core run clears its earlier output and error while queued. The history remains available. Returns 409 if cancelled or the person is gone. |
| GET | `/agents/runs/{run_id}/steps` | user or service |  | — | Steps after `?after=<seq>`, with the run's `status`. |
| GET | `/agents/runs/{run_id}/stream` | user or service |  | — | Server-sent events: `step` (id = seq) until the run ends or waits for a person, then `end`. Resumes from `Last-Event-ID`. |
| GET | `/agents/ledger` | user or service |  | — | Every action an agent took, with masked input and output, class, reason, approval and cost (`run_id`, `agent`, `limit`). |
| POST | `/agents/ledger` | service |  | ahanroba | One entry or `{entries: [...]}` (up to 500) of the product's own actions. [Sourcing receipts](#sourcing-receipts) include the approval and remaining mission budget. |
| GET | `/agents/memory` | user or service |  | niroo | What agents remember: a person reads their own; a service reads its agents' memory of `subject` or of the org. `agent`, `q`. |
| PUT, POST | `/agents/memory` | user or service |  | niroo | `{agent, key, value, subject?, scope: me \| org}`. Org-wide memory is for owners and admins. |
| DELETE | `/agents/memory/{item_id}` | user or service |  | niroo | People delete what agents remember about them; a product deletes only its agents' org-wide items. |
| GET | `/agents/autonomy-profiles` | user or service |  | — | The org's and the person's profiles, the default mode and caps, and the modes. |
| PUT | `/agents/autonomy-profiles/{agent}` | user (signed in within `CORE_AGENTS_STEP_UP_SECONDS`) |  | — | `{mode, caps, scope: me \| org}`; otherwise 401 `step_up_required` with `max_age`. Org scope is for owners and admins. |

**Answer without tools.** Set the boolean `answer_only` to `true` on a Core chat message or follow-up to ask for an isolated answer. It defaults to `false`. This option requires a `message` or follow-up `content`. A playbook, product-managed run or non-boolean value is rejected with 422.

```http
POST /platform/v1/agents/runs
Content-Type: application/json

{"agent":"resana.hire_copilot","locale":"en","message":"Summarize these interview notes in two sentences. …","answer_only":true}
```

The provider still receives the current text, applicable organization guidance and language and time settings. Prior conversation steps and saved personal memories stay out of that review. The agent skips tool discovery and refuses a tool call or incomplete model response. The message flag appears on the `user_message` step. The original file text stays in the conversation. After the review succeeds or fails, a later turn can see the question and any answer, but the file body added by the composer is omitted. Send the file again for another review. The flag does not cancel a previous request or an outstanding approval.

### Private reading progress

With Masir installed, start a read for your own account. It takes no inputs.

```http
POST /platform/v1/agents/runs
Content-Type: application/json

{"agent":"resana.talent_copilot","playbook":"masir_library","locale":"fa"}
```

Request `GET /platform/v1/agents/runs/{id}` to check completion. The single `masir.list_my_library` call uses `{"progress_only":true}`. Its `progress` object reports `total`, `not_started`, `in_progress`, `finished`, `page_size` and the one-based `part`. The `result` array lists up to 20 items in descending order of the last update. Only title, author, format and percentage are retained for each item. If the installed tool lacks this projection or the counts do not match, the report fails without automatically requesting full records.

The report is private to the requester. It does not call a language model, update any item or accept further messages. Start another run to refresh it. The saved report reflects the library as it was at the time of the request.

### Personal meeting schedule

A signed-in user can start this read-only playbook in the current organization. It takes no inputs and makes no model calls.

```http
POST /platform/v1/agents/runs
Content-Type: application/json

{"agent":"resana.hire_copilot","playbook":"my_meetings","locale":"en"}
```

Open the returned run with `GET /platform/v1/agents/runs/{id}`. Its `core.my_work` result contains one list with `id` set to `meetings`, a total `count`, up to five `items` in start order and a calendar link. A count of zero includes an empty array. An event counts if the person organizes it or attends it, it has not been cancelled, it ends after the request and it starts within the next seven days. A meeting already in progress can appear. The report omits the location field. Only the person who requested it can open it in their team's history. Start a fresh report to refresh the times. Sending a follow-up returns 409.

The underlying tool accepts the optional `section` argument. Omit it for nonempty lists in the user's home layout. Pass `{"section":"meetings"}` to see only the agenda, including when its card is hidden on Home. Other sections require the corresponding role. Each meeting item includes `at` for its absolute start, an IANA `timezone` from the account and two ISO 8601 timestamps, `local_start` and `local_end`. Use each endpoint's own UTC offset when the clocks change during a meeting. Reads that may include an agenda make the corresponding agent run and its immediate parent private.

**MCP gateway.** `POST /mcp` (outside `/platform/v1`) is a stateless streamable-HTTP MCP server.
It lists Core's tools and the tools of every product active for the org, named
`<product>.<tool>`, and calls them through policy, approvals and the ledger. Its token is a user
token (a person, or an agent client acting for one) whose audience includes
`{CORE_PUBLIC_URL}/mcp`: clients ask for it with the RFC 8707 `resource` parameter after RFC 7591
registration and the code flow with PKCE. Without one it answers 401 with `WWW-Authenticate:
Bearer resource_metadata=…`, which points to `/.well-known/oauth-protected-resource` (RFC 9728).
The org is `X-Resana-Org`, else the person's first org. Core calls a product's own `/mcp` with an
RFC 8693-exchanged token for that product only (`token_type: exchanged`, `org_id`, the person as
`sub`, `act: {sub: resana-core, run, agent}`) and an idempotency key per call. A tool's class comes
from the manifest, else from its MCP annotations; Core's tools carry the annotations of their class. `core.run_code` is `read` without network
and `outward` (approval first) when it asks for `egress`.

**Sandboxes.** `CORE_SANDBOX_PROVIDER` is `disabled`, `docker` or `opensandbox`. A sandbox has no
network unless `egress` names hosts within `CORE_SANDBOX_EGRESS_ALLOW` (an agent token may not ask
here; it uses `core.run_code`). Each org has at most `CORE_SANDBOX_MAX_PER_ORG` live sandboxes and
`CORE_SANDBOX_MONTHLY_SECONDS` a month. A sandbox is seen by whoever created it, by its product's
service and by the org's owners and admins.

| Method | Path | Token | Idem. | Used by | Notes |
|---|---|---|---|---|---|
| POST | `/sandboxes` | user or service |  | — | `{image?, ttl_seconds?, env?, limits?: {cpus, memory_mb, pids, disk_mb}, egress?}` → 201. |
| GET | `/sandboxes` | user or service |  | — | The caller's live sandboxes. |
| GET | `/sandboxes/{sandbox_id}` | user or service |  | — |  |
| POST | `/sandboxes/run` | user or service |  | — | One shot: `{code (python \| shell) or command, files?, outputs?, timeout_seconds?, env?, image?, egress?}` → `{sandbox_id, exit_code, stdout, stderr, …, outputs}` with the files named in `outputs`; the sandbox is gone afterwards. |
| POST | `/sandboxes/{sandbox_id}/exec` | user or service |  | — | `{command, timeout_seconds?, env?, cwd?}`. |
| PUT | `/sandboxes/{sandbox_id}/files` | user or service |  | — | `{path, content, encoding: utf-8 \| base64}` or `{files: [...]}`. |
| GET | `/sandboxes/{sandbox_id}/files` | user or service |  | — | `?path=` → `{path, size, encoding, content}`: UTF-8 text, or base64 for binary files. |
| DELETE | `/sandboxes/{sandbox_id}` | user or service |  | — | Stops it. |

#### Hire Copilot and related checks

`/copilot` is a browser client (`CORE_COPILOT_CLIENT_ID`, public OIDC with PKCE and callback
`/copilot/callback`). It streams each run and displays proposed actions for review. The
workflow directory lists 21 workflows for recruiters. Owners and admins also have a reviewed team invitation task. The agent definition also includes open-ended,
prompt-driven playbooks. Use `GET /agents/definitions?locale=en` or `?locale=fa` to discover
the installed definitions.

For a reviewed invitation, an owner or admin can submit `POST /agents/runs` as the signed-in user with an idempotency key. The task runs independently of model availability. Use this body with a test address in a private environment.

```json
{"agent":"resana.hire_copilot","playbook":"invite_teammate","inputs":{"role":"recruiter","email":"review@resana.test"}}
```

The task accepts only an email and a team role. A missing role, a mixed chat instruction or any extra task field is rejected. Only existing owners may invite an owner. More restrictive policies are preserved. The approval identifies `product=core`, `action=core.invite_member` and `tool=invite_member`. Rejecting it cancels the task. Approval queues a single invitation when Core accepts the action. Creation and inbox delivery are separate events. Reuse the same key with the same request after a connection failure.

The signed-in manager who initiated the task can read `GET /orgs/{org_id}/copilot/{run_id}/invitation-status` from the browser session. The response contains only `state`, one of `queued`, `retrying`, `accepted`, `failed`, `unsent` and `unknown`. Acceptance confirms mail server handoff. Older invitations without a matching queue reference return `unknown`. The read never schedules delivery. A run outside the manager's organization or a revoked role returns 404.

The following 19 fixed read playbooks support either a main run with optional AI guidance
or a delegated check without inference.

| Exact `inputs` keys | Eligible playbooks |
| --- | --- |
| `days` | `pipeline_snapshot` |
| `job` | `channel_review`, `offer_checks`, `kadr_roles`, `moaref_roles`, `shafaf_salary` |
| `onboarding_template_id` | `onboarding_preview` |
| `new_hire_id` | `first_week` |
| `branch_id` | `fori_branch` |
| `hire_id` | `niroo_hire` |
| No inputs | `staffing`, `interview_kit`, `niroo_hires`, `fori_branches`, `ahanroba_pools`, `vaght_calendar`, `sohbat_interviews`, `tavan_library`, `tik_packages` |

For a main run, pass top-level `playbook` and `inputs`. Inference is optional for those
19 workflows. Set `input.guidance` to `actions`, `risks` or `handover` to ask for a report on
selected metrics after successful reads. Do not combine guidance with a message or goal.
`pipeline_insights` is a separate summary workflow. `market_comparison` includes external
research subject to approval. Neither accepts delegation.

To attach a read-only check, the signed-in person uses `POST /agents/runs` with
`X-Resana-Org` in the Copilot client. For example, replace the placeholder with the ID of
the original conversation.

```json
{
  "agent": "resana.hire_copilot",
  "parent_run_id": "<root-run-id>",
  "playbook": "pipeline_snapshot",
  "inputs": {"days": 30}
}
```

- The caller must have requested the root Hire Copilot run for themselves in this organisation.
  A finished root is eligible. A cancelled root, a pending cancellation or another check cannot
  serve as the parent. Service clients cannot delegate.
- Supply exactly the playbook inputs. A check accepts integer `days` of 7, 30 or 90 and
  non-blank string inputs of at most 150 characters for other fields. Omit `message`, `goal`
  and `input`, including guidance. All required products must be installed.
- Core sets autonomy to `observe`, inherits the parent's locale and budget settings and intersects
  current scopes with the parent's scopes. The check executes fixed tools without a model.
- Core derives the check's identity from the parent, playbook and inputs. A new check returns
  201. A repeated combination returns 200 and the existing run. Each parent can have up to
  six distinct checks. A new root is needed for a fresh run with identical inputs.
- Run views include nullable `parent_run_id`. Use `GET /agents/runs?roots_only=true` for the
  conversation list. For a Hire Copilot run, `GET /agents/runs/{run_id}` with a user token
  returns `facts` and `can_delegate`. The latter describes the caller's relation to the run.
  Client identity, capacity and product checks still apply on POST. A root also returns
  `checks` ordered by creation. Each has `id`, `playbook`, `status`, nullable `days` and
  `facts`. Successful checks supply `{tool, metrics}` facts.
  Other statuses have empty facts. Follow-up messages belong on the root conversation.
  Posting a message to a check returns a conflict.

### Workspace

What an organization and its people set up for themselves. Every route takes a person's token, or a
personal API key, and `X-Resana-Org`; `GET /workspace/ai-guide` also takes a service token. The
owner decides under Role access which roles open which part (`GET/PUT /workspace/access`); a role
outside the fixed bounds is refused.

- **AI guide.** Voice, facts, wording and subjects to leave alone. Core adds it to the system
  message of every agent run and registered prompt of the organization (`params.org_guide: false`
  opts a prompt out). A product with its own prompts adds `text` from `GET /workspace/ai-guide`.
- **Sent messages.** `GET /workspace/deliveries?channel=&state=&before=` (owners and admins) lists what
  Core sent for the organization by e-mail, SMS, chat and channel, 50 at a time: `state` is
  `waiting`, `sent`, `failed` or `not_sent`, with `reason`, `attempts`, and for a text message
  `cost` and `unit` as its provider told them (null when it did not). It names no recipient and no
  wording, and leaves out what is private to a person. `POST /workspace/deliveries/{delivery_id}/retry`
  sends a failed one again (202); one that got no answer may have arrived and is refused (409).
- **What a rule may do.** `actions`: `{type: notify, to, text}`, `{type: agent, agent, message}`, and
  three that leave the organization: `{type: channel, connection, text}` (a connected channel),
  `{type: webhook, webhook}` (one of the organization's subscriptions; it gets
  `core.automation.fired` with `{automation_id, run_id, event, facts}`, signed and retried like
  any delivery) and, on `core.application.*` events, `{type: applicant, text}` (a notice to the
  person who applied; no event data in it). With one of the three `ask_first` is always true,
  unless an owner or admin sets `send_without_asking`; only they may post to a channel or webhook.
  A channel post is sent at most once: without an answer from the provider its state is `unknown`.
- **Automations.** `trigger` is `{type: event, event}` or `{type: schedule, days, at}`;
  `conditions` are `{field, op, value}` over the event's top-level fields; `actions` are
  `{type: notify, to, text}` or `{type: agent, agent, message}`. A new rule is paused.
  `POST /workspace/automations/trial` answers what a rule would have done with the last 30 days of
  events and writes nothing. An event starts a rule at most once; five failures in a row pause it.
- **Agents.** `org.<id>` names an agent the organization defined; it runs through
  `POST /agents/runs` like a built-in one, with the same tool, approval and budget checks.
- **Personal API keys** start with `rsk_`, work for one organization, hold only the scopes the
  person picked from a fixed list and expire. They cannot decide approvals, change members, or
  loosen what agents may do. 120 calls a minute.
- **AI limits.** An organization may stop its AI (`402 ai_paused`) or cap its tokens a month
  (`402 budget_exceeded`, unit `org_tokens`); both apply to every product's model calls.
- **Setup file.** `GET /workspace/export` holds the guide, shared prompts, shared agents and
  automations, never a secret, a webhook address, a member or a candidate.

Webhook subscriptions with `product: core` receive Core's own events.

## Scopes

Every Platform API route and every Core MCP tool needs OAuth scopes, for user and service tokens
alike. `src/resana_core/scopes.py` holds the one table below: `deps.caller` enforces it, the MCP
gateway enforces the tool column, `/openapi.json` publishes it (an `oauth2` security scheme and
each operation's `security`), and `tests/integration/test_scopes.py` walks the app's routes so no
`/platform/v1` route ships without an entry.

- **Names.** `core.<resource>:<action>`. `:write` includes `:read` of the same resource.
- **Refusal.** A token without a route's scopes gets `403 insufficient_scope` with
  `WWW-Authenticate: Bearer error="insufficient_scope", scope="<the route's scopes>"` and `scope`
  in the problem body. Over MCP, a Core tool answers a tool error (`isError`) whose content is
  `{status: denied, error: insufficient_scope, scope}`, and `tools/list` leaves out the Core tools
  the token may not call.
- **Granting.** A manifest client lists Core scopes by name in its `scopes` (a pattern such as
  `core.*` lists none; an unknown `core.` name is a manifest error). Those are the client's default
  scopes: a token request that names no `core.*` scope, or asks for `platform`, gets all of them;
  a request that names some gets exactly those it may hold. Staff-only scopes (`core.admin`) are
  never defaults: a staff member's request must name them, and Core drops them for anyone else.
  Third-party and agent clients (dynamic registration) may hold the Core tools' scopes and the
  products' agent scopes (`agent: true`), which `/.well-known/oauth-protected-resource/mcp` lists in
  `scopes_supported`. Such an app reaches a product only with a scope of it that the person allowed
  on the consent page. `CORE_CLIENTS`
  entries take a `scopes` list the same way; the Copilot's client lists the Core tools' scopes.
- **Agent runs.** A run keeps the scopes of the token that started it and may call only the Core
  tools those cover.
- **Signed links.** `GET /files/{file_id}/content` takes a signed link instead of a token; with a
  bearer token it needs `core.files:read`. `PUT /files/{file_id}/content`, `GET /plans` and
  `GET /products/{product_id}` take no token. The public `GET /public/orgs/{org}/appearance` route
  accepts anonymous requests and exposes only theme tokens.

| Scope | Grants |
|---|---|
| `core.me:read` | Read your Resana account; خواندن حساب رسانای شما (agent clients may hold it) |
| `core.network_profile:write` | Edit, publish or remove your talent network profile · ویرایش، انتشار یا حذف نمایهٔ شما در شبکهٔ استعدادها |
| `core.me:write` | Change your Resana account; تغییر حساب رسانای شما |
| `core.people:read` | Read people's account details; خواندن مشخصات حساب افراد |
| `core.orgs:read` | Read your organizations and their members; خواندن سازمان‌ها و اعضای آن‌ها |
| `core.orgs:write` | Create and manage your organizations; ساختن و مدیریت سازمان‌های شما |
| `core.admin` | Resana staff administration; مدیریت کارکنان رسانا (staff only) |
| `core.authz:read` | Check permissions; بررسی دسترسی‌ها |
| `core.authz:write` | Record permission relations; ثبت روابط دسترسی |
| `core.otp:write` | Send and check one-time codes; ارسال و بررسی کدهای یک‌بارمصرف |
| `core.grants:read` | Check consent grants; بررسی رضایت‌نامه‌ها |
| `core.grants:write` | Record and revoke consent grants; ثبت و لغو رضایت‌نامه‌ها |
| `core.dsr:write` | Report the results of data requests; گزارش نتیجهٔ درخواست‌های داده |
| `core.billing:read` | Read plans and entitlements; خواندن طرح‌ها و سهمیه‌ها |
| `core.billing:write` | Report usage and start payments; ثبت مصرف و شروع پرداخت |
| `core.products:read` | Read the product catalog; خواندن فهرست محصولات (agent clients may hold it) |
| `core.products:write` | Register a product; ثبت محصول |
| `core.notifications:read` | Read your notifications; خواندن اعلان‌های شما |
| `core.notifications:write` | Send notifications; ارسال اعلان |
| `core.messages:read` | Read message status and replies; خواندن وضعیت و پاسخ پیام‌ها |
| `core.messages:write` | Send email and SMS; ارسال ایمیل و پیامک |
| `core.files:read` | Read files; خواندن فایل‌ها |
| `core.files:write` | Upload and delete files; بارگذاری و حذف فایل‌ها |
| `core.documents:use` | Read and render documents; خواندن و ساختن سندها |
| `core.ai:use` | Use Resana's AI models; استفاده از مدل‌های هوش مصنوعی رسانا (agent clients may hold it) |
| `core.ai:read` | Read registered prompts; خواندن پرامپت‌های ثبت‌شده |
| `core.ai:write` | Register prompts; ثبت پرامپت |
| `core.approvals:read` | Read approval requests; خواندن درخواست‌های تأیید (agent clients may hold it) |
| `core.approvals:write` | Ask for and decide approvals; درخواست و تصمیم دربارهٔ تأییدها (agent clients may hold it) |
| `core.workspace:read` | Read your work list, saved prompts, automations and the AI guide; خواندن کارها، پرامپت‌ها، خودکارسازی‌ها و راهنمای هوش مصنوعی (agent clients may hold it) |
| `core.workspace:write` | Set up automations, agents and saved prompts; تنظیم خودکارسازی‌ها، دستیارها و پرامپت‌ها (agent clients may hold it) |
| `core.agents:read` | Read agent runs; خواندن اجراهای عامل‌ها (agent clients may hold it) |
| `core.agents:write` | Start and steer agent runs; شروع و هدایت اجرای عامل‌ها (agent clients may hold it) |
| `core.sandboxes:read` | Read sandboxes; خواندن سندباکس‌ها |
| `core.sandboxes:write` | Run code in sandboxes; اجرای کد در سندباکس‌ها (agent clients may hold it) |
| `core.connections:read` | Read connected accounts; خواندن حساب‌های متصل |
| `core.connections:write` | Connect and disconnect accounts; اتصال و قطع حساب‌ها |
| `core.connectors:use` | Act through connected accounts; اقدام از طریق حساب‌های متصل |
| `core.webhooks:read` | Read webhook subscriptions; خواندن اشتراک‌های وب‌هوک |
| `core.webhooks:write` | Manage webhook subscriptions; مدیریت اشتراک‌های وب‌هوک |
| `core.pipeline:read` | Read aggregate hiring activity for a workspace as an owner, admin or recruiter · خواندن آمار جذب تیم |
| `core.jobs:read` | Search and read marketplace jobs; جست‌وجو و خواندن آگهی‌های بازار کار (agent clients may hold it) |
| `core.jobs:write` | Publish and close marketplace jobs; انتشار و بستن آگهی‌های بازار کار |
| `core.apply:write` | Send your reviewed job application · ارسال درخواست شغلی پس از بازبینی شما |
| `core.applications:read` | Read job applications; خواندن درخواست‌های شغلی |
| `core.applications:write` | Send and update job applications; ارسال و به‌روزرسانی درخواست‌های شغلی |
| `core.hires:read` | Read hires another product recorded; خواندن استخدام‌های ثبت‌شده |
| `core.hires:write` | Record hires; ثبت استخدام |
| `core.handoffs:read` | Claim hand-offs; دریافت انتقال‌ها |
| `core.handoffs:write` | Hand files to another product; انتقال فایل به محصول دیگر |
| `core.outreach:read` | Read outreach sequences; خواندن توالی‌های تماس |
| `core.outreach:write` | Run outreach sequences; اجرای توالی‌های تماس |
| `core.talent:read` | Search the talent network; جست‌وجوی شبکهٔ استعدادها (agent clients may hold it) |
| `core.calendar:read` | Read your availability; خواندن زمان‌های آزاد شما |
| `core.calendar:write` | Change your availability; تغییر زمان‌های آزاد شما |
| `core.reference:read` | Read reference data; خواندن داده‌های مرجع |
| `core.audit:read` | Read the audit trail; خواندن رد ممیزی |
| `core.audit:write` | Write to the audit trail; ثبت در رد ممیزی |

| Core MCP tool | Scope |
|---|---|
| `core.whoami` | `core.me:read` |
| `core.list_products` | `core.products:read` |
| `core.find_tools` | `core.products:read` |
| `core.open_page` | `core.me:read` |
| `core.hiring_overview` | `core.pipeline:read` |
| `core.market_research` | `core.jobs:read` |
| `core.search_jobs` | `core.jobs:read` |
| `core.find_jobs` | `core.jobs:read` |
| `core.search_talent` | `core.talent:read` |
| `core.get_profile` | `core.talent:read` |
| `core.match_score` | `core.ai:use` |
| `core.request_approval` | `core.approvals:write` |
| `core.list_approvals` | `core.approvals:read` |
| `core.start_agent_run` | `core.agents:write` |
| `core.get_agent_run` | `core.agents:read` |
| `core.remember` | `core.agents:write` |
| `core.recall` | `core.agents:read` |
| `core.run_code` | `core.sandboxes:write` |
| `core.my_work` | `core.workspace:read` |
| `core.search_workspace` | `core.workspace:read` |
| `core.company_guide` | `core.workspace:read` |
| `core.propose_automation` | `core.workspace:write` |

Routes under `/platform/v1` (the token must hold every scope listed; "none" takes no token):

| Method | Path | Scopes |
|---|---|---|
| GET | `/me` | `core.me:read` |
| GET | `/me/application-resume` | `core.me:read` |
| POST | `/me/applications` | `core.apply:write` |
| GET | `/me/orgs` | `core.me:read` |
| POST | `/me/phone` | `core.me:write` |
| POST | `/me/phone/verify` | `core.me:write` |
| POST | `/me/dsr` | `core.me:write` |
| GET | `/me/dsr` | `core.me:read` |
| POST | `/me/dsr/{dsr_id}/cancel` | `core.me:write` |
| GET | `/me/notice-settings` | `core.me:read` |
| PUT | `/me/notice-settings` | `core.me:write` |
| GET | `/me/network-profile` | `core.me:read` |
| PUT | `/me/network-profile` | `core.network_profile:write` |
| DELETE | `/me/network-profile` | `core.network_profile:write` |
| GET | `/me/contact-requests` | `core.me:read` |
| POST | `/me/contact-requests/{request_id}/decision` | `core.me:write` |
| POST | `/orgs` | `core.orgs:write` |
| GET | `/users/{user_id}` | `core.people:read` |
| GET | `/public/orgs/{org}/appearance` | none |
| GET | `/orgs/{org_id}` | `core.orgs:read` |
| GET | `/orgs/{org_id}/members` | `core.orgs:read` |
| POST | `/orgs/{org_id}/invitations` | `core.orgs:write` |
| DELETE | `/orgs/{org_id}/invitations/{invitation_id}` | `core.orgs:write` |
| PATCH | `/orgs/{org_id}/members/{user_id}` | `core.orgs:write` |
| DELETE | `/orgs/{org_id}/members/{user_id}` | `core.orgs:write` |
| POST | `/orgs/{org_id}/close` | `core.orgs:write` |
| POST | `/orgs/{org_id}/verification` | `core.orgs:write` |
| GET | `/orgs/{org_id}/verification` | `core.orgs:read` |
| GET | `/orgs/{org_id}/products` | `core.orgs:read` |
| PUT | `/orgs/{org_id}/products/{product}` | `core.orgs:write` |
| DELETE | `/orgs/{org_id}/products/{product}` | `core.orgs:write` |
| PUT | `/orgs/{org_id}/members/{user_id}/product-roles` | `core.orgs:write` |
| GET | `/orgs/{org_id}/members/{user_id}/product-roles` | `core.orgs:read` |
| POST | `/admin/orgs/{org_id}/verification` | `core.admin` |
| POST | `/orgs/{org_id}/subscription` | `core.admin` |
| POST | `/authz/check` | `core.authz:read` |
| POST | `/authz/relations` | `core.authz:write` |
| DELETE | `/authz/relations` | `core.authz:write` |
| POST | `/otp` | `core.otp:write` |
| POST | `/otp/{otp_id}/verify` | `core.otp:write` |
| POST | `/grants` | `core.grants:write` |
| DELETE | `/grants/{grant_id}` | `core.grants:write` |
| GET | `/grants/check` | `core.grants:read` |
| POST | `/dsr/{dsr_id}/result` | `core.dsr:write` |
| GET | `/capabilities` | `core.products:read` |
| GET | `/entitlements` | `core.billing:read` |
| POST | `/usage` | `core.billing:write` |
| POST | `/usage/reservations` | `core.billing:write` |
| DELETE | `/usage/reservations/{reservation_id}` | `core.billing:write` |
| GET | `/plans` | none |
| POST | `/checkout-sessions` | `core.billing:write` |
| GET | `/checkout-sessions/{payment_id}` | `core.billing:read` |
| GET | `/products` | `core.products:read` |
| PUT | `/products/{product_id}` | `core.products:write` |
| GET | `/products/{product_id}` | none |
| POST | `/notifications` | `core.notifications:write` |
| GET | `/notifications` | `core.notifications:read` |
| POST | `/notifications/read` | `core.notifications:read` |
| POST | `/messages` | `core.messages:write` |
| GET | `/messages/{message_id}` | `core.messages:read` |
| POST | `/inbound-addresses` | `core.messages:write` |
| POST | `/files` | `core.files:write` |
| POST | `/files/direct` | `core.files:write` |
| POST | `/files/scan` | `core.files:write` |
| PUT | `/files/{file_id}/content` | none |
| GET | `/files/{file_id}/content` | `core.files:read` (or a signed link) |
| GET | `/files/{file_id}` | `core.files:read` |
| GET | `/files/{file_id}/url` | `core.files:read` |
| GET | `/files/{file_id}/text` | `core.files:read` |
| DELETE | `/files/{file_id}` | `core.files:write` |
| POST | `/documents/parse` | `core.documents:use` |
| POST | `/documents/text` | `core.documents:use` |
| POST | `/documents/render` | `core.documents:use` |
| POST | `/jobs` | `core.jobs:write` |
| GET | `/jobs/{job_id}` | `core.jobs:read` |
| PATCH | `/jobs/{job_id}` | `core.jobs:write` |
| GET | `/search/jobs` | `core.jobs:read` |
| GET | `/job-search` | `core.jobs:read` |
| GET | `/job-search/sources` | `core.jobs:read` |
| POST | `/job-search/filters` | `core.ai:use` |
| GET | `/job-search/boards` | `core.workspace:read` |
| POST | `/job-search/boards` | `core.workspace:write` |
| DELETE | `/job-search/boards/{board_id}` | `core.workspace:write` |
| GET | `/job-search/saved` | `core.workspace:read` |
| POST | `/job-search/saved` | `core.workspace:write` |
| PUT | `/job-search/saved/{search_id}` | `core.workspace:write` |
| DELETE | `/job-search/saved/{search_id}` | `core.workspace:write` |
| GET | `/job-search/channels` | `core.workspace:read` |
| POST | `/job-search/channels` | `core.workspace:write` |
| DELETE | `/job-search/channels/{channel_id}` | `core.workspace:write` |
| DELETE | `/job-search/channels/{channel_id}/jobs/{message_id}` | `core.workspace:write` |
| POST | `/job-search/import` | `core.workspace:write` |
| GET | `/job-search/imported` | `core.workspace:read` |
| POST | `/job-search/imported` | `core.workspace:write` |
| PUT | `/job-search/imported/{job_id}` | `core.workspace:write` |
| DELETE | `/job-search/imported/{job_id}` | `core.workspace:write` |
| POST | `/applications` | `core.applications:write` |
| GET | `/applications/{application_id}` | `core.applications:read` |
| POST | `/applications/{application_id}/status` | `core.applications:write` |
| PUT | `/hires/{ref_id}` | `core.hires:write` |
| GET | `/products/{product}/hires/{ref_id}` | `core.hires:read` |
| POST | `/products/{product}/handoffs` | `core.handoffs:write` |
| GET | `/handoffs/{handoff_id}` | `core.handoffs:read` |
| POST | `/sequences` | `core.outreach:write` |
| GET | `/sequences/{sequence_id}` | `core.outreach:read` |
| PATCH | `/sequences/{sequence_id}` | `core.outreach:write` |
| POST | `/sequences/{sequence_id}/enrollments/{enrollment_id}/stop` | `core.outreach:write` |
| POST | `/sequences/{sequence_id}/enrollments/{enrollment_id}/resume` | `core.outreach:write` |
| POST | `/suppressions` | `core.outreach:write` |
| POST | `/skills/normalize` | `core.talent:read` |
| GET | `/search/talent` | `core.talent:read` |
| GET | `/profiles/{profile_id}` | `core.talent:read` |
| GET | `/connections` | `core.connections:read` |
| POST | `/connections` | `core.connections:write` |
| DELETE | `/connections/{connection_id}` | `core.connections:write` |
| POST | `/connectors/zoom/availability` | `core.connectors:use` |
| POST | `/connectors/zoom/create_meeting` | `core.connectors:use` |
| POST | `/connectors/zoom/cancel_meeting` | `core.connectors:use` |
| POST | `/connectors/calendar/free_busy` | `core.connectors:use` |
| POST | `/connectors/{connection_id}/messages` | `core.connectors:use` |
| POST | `/connectors/{connection_id}/replies` | `core.connectors:use` |
| POST | `/connectors/{connection_id}/callback-answers` | `core.connectors:use` |
| POST | `/connectors/{connection_id}/files` | `core.connectors:use`, `core.files:write` |
| POST | `/messenger/hook/ping` | `core.connections:write` |
| GET | `/messenger/hook/pings/{ping_id}` | `core.connections:read` |
| POST | `/connectors/{provider}/{action}` | `core.connectors:use` |
| GET | `/calendar/availability` | `core.calendar:read` |
| PUT | `/calendar/availability` | `core.calendar:write` |
| GET | `/webhooks` | `core.webhooks:read` |
| POST | `/webhooks` | `core.webhooks:write` |
| PATCH | `/webhooks/{sub_id}` | `core.webhooks:write` |
| DELETE | `/webhooks/{sub_id}` | `core.webhooks:write` |
| POST | `/webhooks/{sub_id}/test` | `core.webhooks:write` |
| GET | `/webhook-subscriptions` | `core.webhooks:read` |
| POST | `/webhook-subscriptions` | `core.webhooks:write` |
| PATCH | `/webhook-subscriptions/{sub_id}` | `core.webhooks:write` |
| DELETE | `/webhook-subscriptions/{sub_id}` | `core.webhooks:write` |
| POST | `/webhook-subscriptions/{sub_id}/test` | `core.webhooks:write` |
| POST | `/webhook-subscriptions/{sub_id}/rotate-secret` | `core.webhooks:write` |
| GET | `/webhook-subscriptions/{sub_id}/deliveries` | `core.webhooks:read` |
| GET | `/reference/holidays` | `core.reference:read` |
| GET | `/reference/labor-law/packs` | `core.reference:read` |
| GET | `/reference/labor-law/packs/{version}` | `core.reference:read` |
| POST | `/reference/labor-law/packs` | `core.admin` |
| POST | `/audit/events` | `core.audit:write` |
| GET | `/audit/events` | `core.audit:read` |
| POST | `/audit` | `core.audit:write` |
| PUT | `/ai/prompts/{prompt_id:path}` | `core.ai:write` |
| GET | `/ai/prompts/{prompt_id:path}` | `core.ai:read` |
| POST | `/ai/chat/completions` | `core.ai:use` |
| POST | `/ai/openai/free/v1/chat/completions` | `core.ai:use` |
| POST | `/ai/openai/v1/chat/completions` | `core.ai:use` |
| GET | `/ai/openai/v1/models` | `core.ai:use` |
| POST | `/ai/completions` | `core.ai:use` |
| POST | `/ai/assist` | `core.ai:use` |
| POST | `/ai/classify` | `core.ai:use` |
| POST | `/ai/refine` | `core.ai:use` |
| POST | `/ai/embeddings` | `core.ai:use` |
| POST | `/ai/rerank` | `core.ai:use` |
| POST | `/ai/audio/transcriptions` | `core.ai:use` |
| POST | `/match/score` | `core.ai:use` |
| POST | `/approvals` | `core.approvals:write` |
| GET | `/approvals` | `core.approvals:read` |
| GET | `/approvals/{approval_id}` | `core.approvals:read` |
| POST | `/approvals/{approval_id}/invitation-preview` | `core.approvals:write` |
| POST | `/approvals/{approval_id}/decision` | `core.approvals:write` |
| POST | `/approvals/{approval_id}/outcome` | `core.approvals:write` |
| PUT | `/approvals/{approval_id}/outcome` | `core.approvals:write` |
| POST | `/policies/check` | `core.approvals:read` |
| GET | `/agents/definitions` | `core.agents:read` |
| POST | `/agents/runs` | `core.agents:write` |
| POST | `/copilot/runs` | `core.agents:write` |
| GET | `/copilot/runs/{run_id}` | `core.agents:read` |
| POST | `/copilot/runs/{run_id}/decisions` | `core.agents:write`, `core.approvals:write` |
| GET | `/agents/runs` | `core.agents:read` |
| GET | `/agents/runs/{run_id}` | `core.agents:read` |
| PATCH | `/agents/runs/{run_id}` | `core.agents:write` |
| PUT | `/agents/runs/{run_id}/title` | `core.agents:write` |
| POST | `/agents/runs/{run_id}/cancel` | `core.agents:write` |
| POST | `/agents/runs/{run_id}/messages` | `core.agents:write` |
| GET | `/agents/runs/{run_id}/steps` | `core.agents:read` |
| GET | `/agents/runs/{run_id}/stream` | `core.agents:read` |
| GET | `/agents/ledger` | `core.agents:read` |
| POST | `/agents/ledger` | `core.agents:write` |
| GET | `/agents/memory` | `core.agents:read` |
| POST | `/agents/memory` | `core.agents:write` |
| PUT | `/agents/memory` | `core.agents:write` |
| DELETE | `/agents/memory/{item_id}` | `core.agents:write` |
| GET | `/agents/autonomy-profiles` | `core.agents:read` |
| PUT | `/agents/autonomy-profiles/{agent}` | `core.agents:write` |
| GET | `/workspace/ai-guide` | `core.workspace:read` |
| PUT | `/workspace/ai-guide` | `core.workspace:write` |
| GET | `/workspace/deliveries` | `core.workspace:read` |
| POST | `/workspace/deliveries/{delivery_id}/retry` | `core.workspace:write` |
| GET | `/workspace/automations` | `core.workspace:read` |
| POST | `/workspace/automations` | `core.workspace:write` |
| GET | `/workspace/automations/triggers` | `core.workspace:read` |
| POST | `/workspace/automations/trial` | `core.workspace:read` |
| PUT | `/workspace/automations/{automation_id}` | `core.workspace:write` |
| POST | `/workspace/automations/{automation_id}/status` | `core.workspace:write` |
| DELETE | `/workspace/automations/{automation_id}` | `core.workspace:write` |
| GET | `/workspace/automations/{automation_id}/runs` | `core.workspace:read` |
| GET | `/workspace/agents` | `core.workspace:read` |
| POST | `/workspace/agents` | `core.workspace:write` |
| PUT | `/workspace/agents/{agent_id}` | `core.workspace:write` |
| POST | `/workspace/agents/{agent_id}/status` | `core.workspace:write` |
| DELETE | `/workspace/agents/{agent_id}` | `core.workspace:write` |
| GET | `/workspace/home` | `core.workspace:read` |
| PUT | `/workspace/home/layout` | `core.workspace:write` |
| GET | `/workspace/briefs` | `core.workspace:read` |
| GET | `/workspace/search` | `core.workspace:read` |
| GET | `/workspace/prompts` | `core.workspace:read` |
| POST | `/workspace/prompts` | `core.workspace:write` |
| PUT | `/workspace/prompts/{prompt_id}` | `core.workspace:write` |
| GET | `/workspace/ai-usage` | `core.workspace:read` |
| GET | `/workspace/health` | `core.workspace:read` |
| GET | `/workspace/access` | `core.workspace:read` |
| PUT | `/workspace/access` | `core.workspace:write` |
| GET | `/workspace/export` | `core.workspace:write` |
| POST | `/sandboxes` | `core.sandboxes:write` |
| GET | `/sandboxes` | `core.sandboxes:read` |
| GET | `/sandboxes/{sandbox_id}` | `core.sandboxes:read` |
| POST | `/sandboxes/run` | `core.sandboxes:write` |
| POST | `/sandboxes/{sandbox_id}/exec` | `core.sandboxes:write` |
| PUT | `/sandboxes/{sandbox_id}/files` | `core.sandboxes:write` |
| GET | `/sandboxes/{sandbox_id}/files` | `core.sandboxes:read` |
| DELETE | `/sandboxes/{sandbox_id}` | `core.sandboxes:write` |


## Events

Core writes every event to its outbox in the same transaction as the change. A relay publishes it
to Kafka (Redpanda in compose) as a CloudEvents 1.0 JSON message. The topic is the event type minus
its verb: `core.message.received` goes to `core.message`. The message key is the event `subject`, and
`tenantid` is the org when there is one. Events that cannot be handled go to `core.dlq`. Consumers
must be idempotent on `id`, and Core's own consumer records processed ids.

Event data carries **identifiers, not personal data**: no names, e-mail addresses, phone numbers,
message text or scores. Read those from the API with the caller's rights (for example `GET
/messages/{id}` for a reply's `text`). The one exception is `core.message.inbound_email`, which
carries the mail itself for Kadr's resume intake.

Products publish their own `<product>.<noun>.<verb>` events only if their manifest declares them.
Organizations can subscribe their own endpoints to a product's declared events through
`/webhook-subscriptions`. Deliveries are POSTed with `Resana-Event`, `Resana-Delivery`,
`Resana-Timestamp` and `Resana-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>." + body>`, and are
retried with backoff.

| Event | Data | When |
|---|---|---|
| `core.user.created` | `user_id` | An account becomes usable: e-mail verified, created through upstream sign-in, or an unverified account taken over by upstream sign-in. |
| `core.user.updated` | `user_id`, `changed` | Profile fields change. |
| `core.user.invited` | `invitation_id`, `org_id`, `role` | An org invites someone. |
| `core.org.created` | `org_id` | An organization is created. |
| `core.org.closed` | `org_id`, `closed_by`, `closed_at` | An owner closes the org. Core answers 404 for it from then on. |
| `core.product.installed` | `org_id`, `product`, `source` | A product is installed for an org (created through it, by an owner or admin, at checkout or by a staff plan change). Key `<org_id>:<product>`. |
| `core.product.uninstalled` | `org_id`, `product` | An owner or admin uninstalls a product; its service token no longer acts in the org, and its published and paused jobs there close (`core.job.closed`, reason `product_uninstalled`). |
| `core.company.updated` | `org_id`, `fields` | Company profile fields change. |
| `core.company.verified` | `org_id` | Staff verify a company. |
| `core.member.added` | `org_id`, `user_id`, `role` | Someone joins an org. |
| `core.member.role_changed` | `org_id`, `user_id`, `role`, `previous_role` | A member's org role changes. |
| `core.member.removed` | `org_id`, `user_id`, `reason` (`erased` when the account was erased) | Someone leaves or is removed. |
| `core.product.registered` | `product`, `digest` | A manifest is registered or changes. |
| `core.subscription.changed` | `org_id`, `product`, `plan`, `period` | An org's plan in a product changes. |
| `core.entitlement.changed` | `org_id`, `product`, `plan`, `previous_plan`, `reason`, `item`, `invoice_ref`, `checkout_session_id` | Limits or features change (plan change, purchase). |
| `core.invoice.paid` | `org_id`, `product`, `plan`, `item`, `payment_id`, `amount_irr` | A payment is verified. |
| `core.ai.budget_exceeded` | `org_id`, `product`, `unit`, `limit`, `period` | AI usage reaches the plan's budget (AI layer). |
| `core.approval.requested` | `approval_id`, `org_id`, `product`, `agent`, `action`, `tool`, `tool_class`, `run_id`, `callback_ref`, `expires_at`, `refs` | An agent's action waits for a person (`POST /approvals`, or a tool call that policy holds). |
| `core.approval.decided` | `approval_id`, `org_id`, `product`, `agent`, `action`, `tool`, `tool_class`, `decision` (`approved`, `rejected`, `changes_requested`, `expired`, `cancelled`), `decided_by`, `decided_at`, `subject`, `run_id`, `callback_ref`, `edited`, `has_note`, `refs` | A person decides, the approval expires, or it is withdrawn (its run was cancelled or the person's account erased). A product carries out its own approved action on it; Core resumes its own runs. |
| `core.agent.run_completed` | `run_id`, `org_id`, `product`, `agent`, `status` (`succeeded`, `failed`, `cancelled`, `budget_exhausted`), `reason`, `on_behalf_of`, `steps`, `usage` | A run ends, a Core run or one a product reported. |
| `core.consent.granted` | `grant_id`, `org_id`, `product`, `purpose`, `resource`, `subject` (`user:<id>` or the product reference), `profile_id`, `request_id`, `message_id`, `ref` | A person grants access (consent grant or accepted contact request). |
| `core.consent.revoked` | `grant_id`, `org_id`, `product`, `purpose`, `resource`, `profile_id` | A grant is withdrawn. |
| `core.dsr.requested` | `dsr_id`, `kind`, `subject`, `products` | A person asks for an export, or an account deletion's grace window ended and Core erased its own copy (sent with `core.user.deleted`); every listed product answers on `/dsr/{id}/result`. `subject` carries the addresses products match records without an account on (`emails`, `phones`, `user_id`). |
| `core.user.deleted` | `user_id`, `org_ids`, `requested_at`, `erased_at` | Core erased an account (below). Every product MUST act on it. |
| `core.contact.requested` | `request_id`, `org_id`, `product`, `profile_id`, `message_id`, `ref` | An org asks to contact a talent-network profile. |
| `core.contact.unsubscribed` | `org_id`, `product`, `channel`, `contact_hash`, `recipient_hash`, `source` (`list_unsubscribe`, `sms_keyword`), and the message the person answered: `message_id`, `ref`, `kind`, `sequence_id`, `enrollment_id`, `enrollment_ref` | Someone unsubscribes (link, SMS stop word). Contact hashes are keyed by Core and cannot be recomputed by a product, so match on `ref`, `enrollment_ref` or `message_id`. |
| `core.profile.visibility_changed` | `profile_id`, `visibility`, `visibility_version`, `visible_fields` | A network profile changes what it shows. |
| `core.profile.deleted` | `profile_id` | A network profile is deleted. |
| `core.message.delivered` | message refs, `status`, `provider` | A provider confirms delivery. |
| `core.message.failed` | message refs, `status`, `reason` (`permanent`, `retries_exhausted`, `suppressed`, `no_connection`, `connection_revoked`), `bounce`, and for a notification sent with `failover`, `attempts` (`[{message_id, channel, reason}]`, every channel tried, in order) | A send fails, bounces or is refused by the carrier. A notification with `failover` sends it once, when its last channel has failed. |
| `core.automation.fired` | `automation_id`, `run_id`, `event`, `facts` | An automation sends its webhook. Only that webhook gets it; it is not on the bus. |
| `core.message.received` | message refs, `direction`, `in_reply_to`, `request_id` | A reply arrives (e-mail, SMS, Resana chat). The text is read from `GET /messages/{message_id}`. |
| `core.message.inbound_email` | `product`, `ref`, `message_id`, `from`, `from_name`, `subject`, `body`, `content_type`, `attachments`, `file_id`, `file_name` | Mail to an inbound address (Kadr resume intake). |
| `core.file.scanned` | `file_id`, `product`, `scan_status` | Malware scan finished. |
| `core.document.parsed` | `file_id`, `product`, `method`, `status` | Parsing finished. |
| `core.document.rendered` | `file_id`, `product` | A PDF is ready. |
| `core.calendar.changed` | `event_id`, `product`, `change` | A calendar event is created, moved or cancelled. |
| `core.connection.created` / `core.connection.revoked` | `connection_id`, `provider`, `kind` | A calendar or messenger is connected or removed. |
| `core.connection.failed` | `connection_id`, `org_id`, `provider`, `kind`, `reason` (`invalid_token`, `bot_not_allowed`, `bot_not_admin`), `product` | A messenger bot lost its token or its rights while a product used it. The connection is now `status: error` and needs a person to reconnect it. A failed post itself is answered at once: 422 `provider_<reason>` when permanent, 502 when worth retrying. |
| `core.messenger.update_received` | `delivery_id`, `connection_id`, `provider`, `product`, `update_id` | A connected bot received an update for a product's hook (once per `update_id`; never the update itself). |
| `core.messenger.update_dead_lettered` | `delivery_id`, `connection_id`, `provider`, `product`, `update_id`, `attempts`, `reason` (`delivery_failed`, `no_hook`, `product_not_installed`) | Core gave up delivering a bot update to the product's hook. |
| `core.job.published` / `core.job.updated` / `core.job.closed` | `job_id`, `external_id`, `product`; published and updated add `title`, `city`, `org_name` (the org's display name) and `url` (the job's public page), updated adds `status`; closed adds `reason` (`product` when the product closed it, `org_closed` when its org closed, `product_uninstalled` when the product was uninstalled from the org) | A product's job changes on the marketplace. |
| `core.application.created` | `application_id`, `job_id`, `external_job_id`, `product`, `source`, `grant_id` | Someone applies on the marketplace, or Moaref hands over a referral. |
| `core.application.status_changed` / `core.application.withdrawn` | `application_id`, `product`, `status`, `step?` | Status syncs back to the applicant. `step` is what they see next: `{kind: interview, state: scheduled, rescheduled or cancelled, starts_at?}` or `{kind: offer, state: sent, respond_by?}`. The event also goes out when only the step changes, with the same `status`. It never carries an employer's note. |
| `core.hire.recorded` | `org_id`, `product`, `ref_id`, `user_id` | A product records a hire (Pazira opens onboarding). |
| `core.handoff.created` | `handoff_id`, `from_product`, `to_product`, `purpose`, `user_id` | A file is handed to another product. |
| `core.reference.released` | `kind`, `version`, `year`, `region` | A labor-law pack or holiday calendar is published. |

"Message refs" are `message_id`, `notification_id`, `recipient_ref`, `org_id`, `product`, `channel`,
`kind`, `ref`, `reply_ref`, `sequence_id`, `enrollment_id`, `enrollment_ref` and `step`; never the
recipient's address or the text. `recipient_ref` names the person of a notification by reference
(`user:<id>` or the product's `ref`), never by phone or e-mail. `refs` on
approval events are the payload's identifiers (`*_id`, `*_ref`) and nothing else; read the payload
from `GET /approvals/{id}`. The AI layer's topics are `core.ai`, `core.approval` and `core.agent`.
Bot update events go to `core.messenger`.
The `core.sequence` topic is reserved for outreach events.

### Event contracts

Every event type has a contract: one file per type, `contracts/events/<type>.json` in the
publishing product's repository (`fori.application.received.json`). Core owns the convention and
the check, and publishes its own contracts the same way.

- The file is a JSON Schema 2020-12 (`"$schema": "https://json-schema.org/draft/2020-12/schema"`)
  for the **whole CloudEvent**, not only `data`. Its `$id` is the URL it is published at.
- The envelope is Core's. Refer to it, `"allOf": [{"$ref":
  "https://core.resana.ai/contracts/events/cloudevent.json"}]`, or inline its attributes exactly as
  that schema has them (`specversion`, `id`, `source`, `subject`, `time`, `datacontenttype`,
  `tenantid`). Then pin `type` with `const` and describe `data`.
- `tenantid` is required: a product's event belongs to an org. Only Core's own events about the
  platform or a person rather than one org (`core.user.*`, `core.product.registered`, ...) use
  `platform-event.json`, where it is optional.
- `$defs` sit at the document root, where `#/$defs/...` points. A `$defs` inside `data` with a
  `$ref` to `#/$defs/...` does not resolve, and the whole event fails to validate.
- `examples` holds at least one whole event, and every example must validate.
- `data` carries ids and refs, never personal fields (names, e-mail addresses, phone numbers,
  addresses, text, scores; `FORBIDDEN_DATA_KEYS` in `resana_core.kit.events`). A public advert
  (`fori.job.published`) is the exception its manifest lists in `events.public_data`.
- A consumer copies the publisher's contract into `contracts/events/consumed/<type>.json`, Core's
  included.

The checker ships with Core, so the vendored copy has it. In a product's CI:

```
uv run --project platform/core python -m resana_core.tools.check_event_contracts \
  contracts/events --manifest deploy/resana/product.yaml
```

For each file it validates the schema, resolves every `$ref` (against the file, the other
contracts in the folder and Core's published schemas), checks the envelope, validates every
example (`date-time` checked), and checks that `type` is pinned to the file name, that `tenantid`
is required and that `data` has no personal field. With `--manifest` it checks that every type the
manifest publishes has a contract, that every type it consumes (other than a pattern such as
`core.*`) has one in `consumed/`, and that no contract is left over. Exit status 1 lists every
problem.

Core's own contracts are in `src/resana_core/contracts/events/` (`platform/core/src/resana_core/
contracts/events/` in a vendored copy), the envelopes `cloudevent.json` and `platform-event.json`
among them. Core serves them at `GET /contracts/events/<file>`, the URL their `$id` names. Core's
tests check them with the same checker, and check every event Core emits during its integration
suite against its contract.

## Account erasure

A person asks to delete their account on the account page or with `POST /me/dsr {kind: delete}`.

1. **Grace window.** The request is `scheduled` for `CORE_DSR_ERASE_AFTER_HOURS` (72 h). Core mails
   the person the date and a link to cancel. They can cancel on the account page or with
   `POST /me/dsr/{id}/cancel`. Products are told nothing yet. Nobody who is an org's only owner can
   ask: they make another member an owner or close the org first (409 `sole_owner`). If they become
   the only owner during the window, the request turns `blocked`, nothing is erased, and they are
   mailed what to do.
2. **Erasure.** When the window ends, the scheduler (`erasure` job, every
   `CORE_SCHEDULER_ERASURE_SECONDS`) erases the account in one transaction:
   - The user row stays with its id, so foreign keys, audit chains and products' references still
     resolve. Name, e-mail (replaced by `<user_id>@erased.invalid`), phone, password, profile and
     staff flag are cleared, and `disabled_at` and `erased_at` are set. Nobody can sign in as it,
     find it or switch it back on.
   - Browser sessions, refresh tokens, authorization codes, one-time codes, app consents and linked
     sign-ins are deleted. Grants are revoked (`core.consent.revoked`). Access tokens already issued
     stop working: `/oauth/userinfo` and `/platform/v1` answer 401, and introspection answers
     `{"active": false}`.
   - Memberships and relations are deleted (`core.member.removed` with `reason: erased`).
     Invitations to the person's address are revoked, and every invitation forgets the address.
   - The network profile (`core.profile.deleted`), availability and calendar feed, notification
     preferences and notifications, marketplace applications, hand-offs, hire records, the
     person's agent memory and autonomy settings, and personal connections are deleted. Org
     calendar events stay, without the person as organizer or attendee.
   - The person's own files (no org: résumé, exports, uploads) and the files they shared through
     applications and hand-offs are deleted, bytes first from object storage. Files they uploaded
     for an org (a logo, a candidate's CV) belong to the org. They stay, no longer tied to the
     person.
   - Messages sent to the person keep their delivery record but lose the address, name and text.
     Anything still queued for them is not sent.
   - Earlier data requests keep what happened but not the addresses. An export still in progress
     is cancelled.
   - One audit entry, `user.erased`, records the request id and counts, and no personal data.
3. **Products.** In the same transaction Core emits `core.user.deleted` (`user_id`, `org_ids`,
   `requested_at`, `erased_at`) and `core.dsr.requested` (`kind: delete`, with the addresses) and
   sets the request `open`. When every product has answered on `/dsr/{id}/result`, the request is
   `completed`. Core mails the person at the address it kept for this, without keeping that address
   on the message, and then drops the address from the request.

Running the job again changes nothing: an erased account is not erased twice.

**Every product MUST consume `core.user.deleted`** (topic `core.user`):
- Erase or anonymise everything it keeps about that `user_id`, within 30 days of `erased_at`. Keep
  only what a law obliges it to keep, without contact details.
- Record a tombstone (the `user_id` and `erased_at`) before or in the same transaction. Event
  replays, retries, late webhooks and imports MUST check the tombstone and never recreate the
  person's data.
- Be idempotent on the event `id`.
- Answer the `core.dsr.requested` that comes with it on `POST /dsr/{dsr_id}/result`
  (`{status: completed, summary: {counts}}`). The summary holds counts, never personal data.

Product records without an account (a candidate known only by e-mail) are matched on the
`subject` addresses of `core.dsr.requested`. A product that receives `core.org.closed` stops
serving that org.

## Changes products make to use this Core

These are the differences between what each product's client did before and this contract.

- **Replies carry references only.** `core.message.received` has no text. Read
  `GET /messages/{message_id}` (`text`, `subject`, `channel`) with a service token (Ahanroba, Kadr).
- **Register product data.** Plans, limits, `unlimited_limit` (`-1` for Fori, Moaref and Pazira),
  features, notification kinds, document templates and product roles come from the manifest (or
  `PUT /products/{id}`). `/entitlements` and `/notifications` with a template read them from there.
- **SMS is metered by Core.** Fori must not also post `usage` for SMS it sends through `/messages`.
- **Hires.** The product where a hire happens calls `PUT /hires/{ref_id}` with the person's
  consent grant. Pazira reads it with `GET /products/{product}/hires/{ref_id}`, which needs a grant
  to Pazira. For Kadr, Fori and Niroo, the originating product issues a `pazira.onboarding`
  grant for `hire:<product>:<ref_id>`. Every supplied reference and user ID must match.
  A record with `consent_grant_id` accepts only that grant. A replacement requires recording the
  hire again with the new ID. Legacy records without an ID can use a matching active grant,
  including an unscoped grant for the same account. A revoked or mismatched grant returns 403.
- **SMS without a carrier contract.** In dev and compose, `CORE_SMS_PROVIDER=smtp` sends each SMS as
  a mail to `<number>@CORE_SMS_SMTP_DOMAIN` (read it in Mailpit). Kavenegar posts delivery reports and
  incoming SMS to `/webhooks/sms/kavenegar?secret=CORE_SMS_WEBHOOK_SECRET`. A stop word (`لغو`, `11`,
  `stop`, …) suppresses the number and stops its enrollments.
- **Webhooks.** Fori's `/webhooks` paths are aliases of `/webhook-subscriptions`; both accept `PATCH`.
- **File links for your server.** Ask `GET /files/{file_id}/url?for=service` (or
  `POST /files?for=service` for an upload) when your server fetches the file itself; the link is on
  `CORE_INTERNAL_URL`. Stop rewriting the host of a public link (Moaref).
- **Bot updates.** To receive the updates of bots connected through Core, declare
  `messenger.hook_url` in the manifest and verify Core's JWT on it (Integrations, Bot updates).
  Messages Core gets for a bot are not posted to the product's own Telegram webhook.
- **Conversational bots (Moaref).** Connect the bot with `kind: messenger_bot` from your web app
  (its client needs `core.connections:write`), take its updates on your hook, and answer with
  `POST /connectors/{id}/replies` and `/callback-answers` (your API client needs
  `core.connectors:use`, and `core.messages:read` to read a reply's status). Replies go only to
  chats that wrote to the bot. Check your hook with `POST /messenger/hook/ping` (your API client
  needs `core.connections:write`, and `core.connections:read` to read the result); the hook
  receives `{type: "ping"}` and should answer 2xx without treating it as an update. Every
  delivery body now carries `type`.
- **Match scoring.** `/match/score` belongs to the AI layer. It takes Niroo's `{criteria, text}` or
  Ahanroba's `{requirements: {must_have, nice_to_have}, candidate}` (turned into weighted criteria)
  and answers with the AI layer's evidence-based score.
- **Installation.** A service token acts only in orgs that installed the product, else `403
  org_not_installed`. Orgs created through your web app's sign-in have it installed; others install
  it on `PUT /orgs/{org_id}/products/{product}` (an owner or admin), at checkout, or by a staff plan
  change. Orgs with an active subscription before Core 0013 were installed by the migration. Consume
  `core.product.installed` and `core.product.uninstalled`. Uninstalling closes the product's
  published and paused jobs in the org (`core.job.closed`, reason `product_uninstalled`): they
  leave the board, the search API and their pages, and applications to them answer 409
  `job_not_open`. Installing again reopens none of them; publish them again (`POST /jobs` with
  the same `external_id`).
- **Ownership.** Another org's or another product's record answers `404`, as an unknown id does;
  `/grants/check` answers `valid: false`. Free/busy takes only the org's own members, a message may
  name only a bot connection of its own org, a DSR answer only the product's own export file, and
  calendar events and channel postings are changed only by the product that made them.
- **Cookies.** Never use Core's cookie names. Core sets `resana_session` (`CORE_SESSION_COOKIE`),
  `resana_csrf`, `resana_locale` and `resana_federation` (path `/signin/`). Cookies ignore ports, so
  on `localhost` a product cookie with one of these names overwrites Core's (Fori's
  `resana_session` replaced Core's session, and its sign-out deleted Core's cookie before Core's
  logout ran). Prefix your cookies with your product id (`fori_session`).
- **Sign-in rate limit.** Password sign-ins and upstream sign-in starts share one limit per client
  IP: 3 × `CORE_RATELIMIT_LOGIN_PER_MINUTE` (10 by default, so 30) a minute, then `429
  rate_limited` with `Retry-After`. End-to-end suites that sign in many people from one address
  should spread them out, reuse sessions, or raise the setting on their test Core.
- **Your manifest is yours.** A product's own repository is authoritative for its manifest
  (`deploy/resana/product.yaml`). Core's copies in `deploy/products/` are for development, the
  compose stack and Core's tests only. `scripts/sync_manifests.py PATH[@REV]...` copies a product's
  file byte for byte. With `--check` it fails when a copy differs, or when a manifest is invalid or
  lists a Core scope no call can use (a read beside its write, `core.admin` or `core.me` on a
  service client). Which routes a product calls only the product knows: check each listed scope
  against Core's route table in your own tests, as Fori does.
- **Scopes.** Every route checks its Core scopes now (Scopes, above). List the `core.*` scopes your
  clients use in your manifest, by name; a `core.` name Core does not know fails the manifest. Ask for `platform`
  (or for no core scope) to get every core scope your client lists, or name the ones a token needs.
  A `403 insufficient_scope` names the missing scope in `WWW-Authenticate` and in the body's
  `scope`. Web clients list `core.admin` so staff can name it for seeding (verifying companies,
  plan changes); it is never a default and never reaches anyone else.
- **Upstream sign-in** needs nothing from products. To skip Core's sign-in page, a product may
  link to `/signin/<provider>?next=<its /oauth/authorize URL>`.
- **Account erasure.** Consume `core.user.deleted` and record tombstones (Account erasure, above).
  `core.dsr.requested` with `kind: delete` now arrives when the grace window ends, not when the
  person asks. Handle `core.org.closed`. Resource servers that want revocation sooner than token
  expiry can call `/oauth/introspect` with their confidential client.
- **Agents and approvals.** Keep calling `/policies/check` before an agent acts, with the tool's
  `arguments` as they arrived, and `/approvals` when a person must decide; Core accepts each product's request shape. Act on
  `core.approval.decided` (topic `core.approval`) rather than polling. Besides `approved` and
  `rejected` it can say `changes_requested`, `expired`, and `cancelled` when the run was cancelled or
  the person's account was erased; a cancelled request is never decided later (409). The event
  carries identifiers only (`refs`); read the payload, with the decider's edits, from
  `GET /approvals/{id}`.
- **Nobody acts for a person who is gone.** Once an account is disabled or erased,
  `/policies/check` answers `deny`, new approvals for it get 422 and messages to its runs 409, and
  Core cancels its open runs and approvals (`core.agent.run_completed` with `status: cancelled`).
  Product agents stop too: treat `deny` as final, and drop queued work for that `user_id` on
  `core.user.deleted`.
- **Slow product tools.** Core ends a tool call after `CORE_MCP_PRODUCT_TIMEOUT_SECONDS` (30) and never
  repeats a call that writes by itself. The model hears that the result is unknown. Every such call carries
  an `Idempotency-Key` header; when the model asks for the same call again after an unknown result, it is
  the same key. Do the work once per key, and answer "working" in time when a model has to be waited for. In a run,
  Core then asks for the result itself: the same call with the same key every few seconds, for up to two minutes, before the
  model is woken. So `{"status": "working", "message": …}` (or `outcome`) must never be the answer that is kept for a key.
- **An answered card.** In one turn of a run, a person is not asked twice: after a no, the same action on the same ids gets
  `denied` without a new card; after a yes that was carried out, the very same call does too. A new message of the person
  opens the matter again.
- <a id="workspace-search"></a>**Workspace search.** See the [operator guide](workspace-operations.md) for search scopes and audit exports.
  Core's search page and `core.search_workspace` ask the selected, authorized products of a company, as the signed-in
  person, through one read tool of the product: `search_records`, declared as `search_records: read` in the manifest's
  `tools`. Input: `{"q": "2 to 80 characters", "limit": 1..20}`. Answer: `{"total": n, "items": [{"id", "kind", "title",
  "note", "url"}]}`, newest or nearest first.
  - Only records this person may open in this company, at this moment; without a right the list is empty, not an error.
    `total` counts these and nothing else.
  - Only kinds of records that a read scope the owner has already granted to that product's tools covers. A kind without
    such a scope is left out and goes to the owner as a question; the tool brings no new scope with it. Sohbat has none by
    the owner's decision.
  - The search covers the whole stock in the database, treats ي/ی, ك/ک, half-space, digits and capitals alike, and needs
    every word of `q` somewhere in the record. No model is called.
  - `title` and `note` hold no salary, phone number, health data or text of a résumé. `kind` is a word the product uses.
  - `url` is a page of the product below its `public_url` that opens exactly this record; Core leaves out any other address.
  - Core asks all products at the same time, with the person's rights at that request, and waits 6 seconds for each. A product that does not answer, or has no such tool, is named on the page.
- **Product MCP servers.** Core's `/mcp` calls a product's own `/mcp` with an RFC 8693-exchanged
  token: `aud` is the product, `token_type: exchanged`, `org_id`, the person as `sub` and
  `act: {sub: resana-core, run, agent}`. Accept it like a user token for that person and org, and
  record `act` with what the tool did. Declare every tool's class in the manifest's `tools`
  (`read`, `write`, `outward`, `critical`). Over MCP an undeclared tool is classed by its
  annotations (`readOnlyHint` read, `destructiveHint` critical, `openWorldHint` outward, anything
  else critical, so a person decides). A tool whose description or annotations change after Core
  registered the manifest is `critical` too, until the manifest is registered again (Core does that
  at each start). On `/policies/check` and `/approvals` it is `write` unless the caller names a
  stricter class. Core calls a `critical` tool only after a person approved it, and an `outward` one
  only after approval or within a person's `autonomous_within_limits` cap.
- **Code in sandboxes.** `core.run_code` runs without network and is `read`. With `egress` it is
  `outward` (a person approves it under the default autonomy), and the hosts must be within
  `CORE_SANDBOX_EGRESS_ALLOW`.
- **Job display fields.** `core.job.published` and `core.job.updated` carry `title`, `city`,
  `org_name` and `url`, so a product can show a job without reading it back. When it needs more,
  `GET /platform/v1/jobs/{job_id}` (`core.jobs:read`) returns its own jobs and the public fields of
  any job open on the board (Moaref's referral suggestions).
- **Legacy CSV.** Uploads of Excel CSVs saved in Windows-1256 or as UTF-16 "Unicode Text" are
  accepted and stored as uploaded; `source_encoding` says what they are. Importers read
  `GET /files/{file_id}/text` (UTF-8) instead of decoding code page 1256 themselves (Moaref).
  Exports keep their bytes: a UTF-8 file with a byte-order mark for Excel, or a Windows-1256 file
  for legacy payroll software, downloads with the same SHA-256 it was uploaded with. (For a
  while after migration 0014 Core re-encoded text to UTF-8 on upload; files stored then stay UTF-8
  and are read as such.)
- **Vendoring.** Each product carries Core at `platform/core`, exported from a Core commit with
  `python scripts/vendor.py ../<product>` (or `--dest <dir> --ref <tag>`). `VENDOR.json` records the
  package, version, Core commit, source and a SHA-256 hash over every file's path and bytes (the
  scheme of `@resana/ui`'s `vendor-hash.mjs`; virtualenvs and caches are left out). Product CI runs
  `python platform/core/scripts/vendor.py --check`, which fails on any local edit; add
  `--core <Core checkout>` to list the changed files. Change Core in the Core repository and
  re-vendor; never edit `platform/core` in place.
- **Event contracts.** Run `resana_core.tools.check_event_contracts` in CI against
  `contracts/events` with `--manifest` (Events, Event contracts). Fori's, Moaref's and Pazira's
  contracts describe the whole CloudEvent but inline an envelope that differs from Core's (`id`,
  `source`, `tenantid`, which must be required) and give no examples. Fori's
  `fori.application.received` and `fori.candidate.hired` put `$defs` inside `data` while their
  `$ref`s point at the root (Moaref's `consumed/` copies too). Kadr publishes data-only schemas;
  wrap each in the envelope. Copy Core's contracts you consume from
  `GET /contracts/events/<type>.json` into `consumed/`.

### Interview rooms

| Scope | Access |
|---|---|
| `core.realtime:read` | Rooms and transcripts |
| `core.realtime:write` | Manage rooms and issue participant tokens |

| Method | Route | Scope |
|---|---|---|
| POST | `/realtime/sessions` | `core.realtime:write` |
| GET | `/realtime/sessions` | `core.realtime:read` |
| GET | `/realtime/sessions/{session_id}` | `core.realtime:read` |
| POST | `/realtime/sessions/{session_id}/tokens` | `core.realtime:write` |
| POST | `/realtime/sessions/{session_id}/end` | `core.realtime:write` |
| GET | `/realtime/sessions/{session_id}/transcript` | `core.realtime:read` |
| POST | `/realtime/sessions/{session_id}/agent-report` | none |
| POST | `/realtime/join/preview` | none |
| POST | `/realtime/join` | none |
| POST | `/realtime/livekit/webhook` | none |

Reports require a room-bound agent token. Join routes use a one-time code. LiveKit signs its webhooks.

### Sourcing receipts

Ahanroba posts an operation to `POST /platform/v1/agents/ledger` with the organization's service token and `core.agents:write`. Core checks the organization, the product-owned sourcing run, the mission reference and the approved brief before recording the amounts. The initial `ai.mission_planner` operation creates the brief and can omit the approval. A private or subject-only approval cannot back an organization charge.

```json
{
  "run_ref": "run_EXAMPLE",
  "subject_ref": "msn_EXAMPLE",
  "approval_id": "apr_EXAMPLE",
  "action": "ai.candidate_assessor",
  "cost": {
    "kind": "mission_settlement",
    "receipt": "debit_19",
    "currency": "IRR",
    "amount": 6100,
    "refund": 700
  }
}
```

The producer supplies nonnegative integer rials, with the refund no larger than the gross amount. The returned cost includes `net`, `budget` and `balance_after`. For a 2,000,000 IRR mission with no prior spend, this receipt leaves 1,994,600 IRR. A negative remainder records an overrun. This ledger tracks metered usage and never moves funds. Core has no authority to infer a rial price from a dollar estimate.

Replay the same receipt for the same mission if delivery is uncertain. It returns the original entry and its historical balance. Changing the amounts or the operation under the same receipt returns 409. A wrong brief, unknown mission, unsupported currency or invalid amount returns 422. A batch is atomic and preserves input order. Billing readers can find each operation under `/orgs/{org}/billing/operations`. Historical rows without a verified receipt are excluded from this view.
