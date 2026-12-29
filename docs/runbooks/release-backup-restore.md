# Start, back up, restore and go back

For the compose deployment. The Helm chart does the same steps with a migration job.

## Which file
- `deploy/compose/core.yaml`: the whole of Core. One image in five roles: `core` (web and API), `core-worker` (events, mail,
  webhooks), `core-scheduler` (timed work, one leader), `core-agents` (the assistant's runs) and `core-migrate` (runs once).
- `compose.coolify.production.yaml`: the public site only (`CORE_DIRECTORY_ONLY=true`). It has **no** worker, scheduler or agents
  role: with that setting off, no message is sent and no assistant answers. Use the first file for the full product.

## Start
1. Copy `.env.example` and fill it in. With `CORE_ENV=production` Core refuses to start with an empty or known secret, over plain
   http, without Redis or Kafka, or with open client registration.
2. `core-migrate` must end with exit code 0 before the other roles start.
3. Check `GET /readyz` on every role (8080, 8019, 8020, 8029), sign in, and ask the assistant one question.

More people: add copies of `core`, `core-worker` and `core-agents`. Copies of `core-agents` share one queue: a person with no run
at work goes first. Two copies of `core-scheduler` are safe; one leads. Database connections are at most
`(CORE_DB_POOL_SIZE + CORE_DB_MAX_OVERFLOW) x processes`: keep that below the server's `max_connections`.

## Secrets: make each one new
Never take a value from a test installation, and never use one value twice. Production and staging refuse to start with a short or
very simple `CORE_SECRET_KEY`, with the key of the shared test Core, with a common password for the database, S3, SMTP or LiveKit,
and with a product's `…-dev-secret`. Core cannot recognise any other value that was used elsewhere. `resana-core check-release` checks
the settings without contacting anybody and names a setting, never its value.

Some access in `deploy/products` was approved by the owner for the test Core only. A production Core refuses to start with it, and
`check-release` names each entry as `<client id or assistant>=<scope>`. Ask the owner. Then list the approved entries in
`CORE_APPROVED_ACCESS` (a JSON list), or take the others out of the product files. The list is in `src/resana_core/approved_access.py`.

| Setting | How it is made |
|---|---|
| `CORE_SECRET_KEY` | `openssl rand -hex 32`, once per installation. Do not change it later: stored connections and signing keys are encrypted with it |
| `CORE_CLIENT_SECRET_<CLIENT>` | `openssl rand -hex 32`, a different one per client; the product gets the same value in its own secret |
| `CORE_METRICS_TOKEN` | `openssl rand -hex 32`; the monitoring gets the same value |
| Database password | `openssl rand -hex 24` for a new role, or the one the database service makes; part of `CORE_DATABASE_URL` and `CORE_DATABASE_DIRECT_URL` |
| Redis password | `openssl rand -hex 24`; part of `CORE_REDIS_URL` |
| `CORE_S3_ACCESS_KEY`, `CORE_S3_SECRET_KEY` | made in the storage service, for one bucket only |
| `CORE_REALTIME` (LiveKit key and secret) | made by the LiveKit server or service |
| `CORE_SMS_WEBHOOK_SECRET` | `openssl rand -hex 32`; the same value goes into the SMS service's callback |
| `CORE_BOT_TOKENS` | a new bot per messenger and product, from Telegram's or Bale's BotFather |
| `CORE_SMTP_PASSWORD`, `CORE_SMS_API_KEY`, `CORE_ZARINPAL_MERCHANT_ID`, `OPENROUTER_API_KEY`, `CORE_AI_TRANSCRIPTION_API_KEY`, `CORE_SANDBOX_API_KEY`, `CORE_X_BEARER_TOKEN` | in the account at that service |
| `CORE_GOOGLE_…`, `CORE_GOOGLE_CALENDAR_…`, `CORE_MICROSOFT_…`, `CORE_GITHUB_…`, `CORE_LINKEDIN_CLIENT_SECRET` | from an app registered there with the production address |
| Token signing keys | Core makes them at its first start; `resana-core rotate-keys` makes a new one |

Keep them in the secret store of the platform, not in a file in the repository.

## Back up
Three things, taken together:
1. The database: `pg_dump -Fc "$DB" > core-$(date +%F-%H%M).dump`
2. The files: the volume at `CORE_STORAGE_PATH`, or the S3 bucket with versioning on.
3. `CORE_SECRET_KEY`, kept apart from the dump. Without it the stored connections and signing keys cannot be read, and everybody
   has to sign in and connect again. Never put it in the same place as the dump.

Redis holds only limits and short locks. Kafka holds events that Core also keeps in its outbox for seven days.

## Before each release
Take the dump, write down `alembic current`, keep the image that runs now, and prove once that it still starts.

## Restore
Rehearse this on another database first; `scripts/restore_rehearsal.sh` does.
1. Stop `core`, `core-worker`, `core-scheduler` and `core-agents`.
2. `createdb core_restored`, then `pg_restore --no-owner --exit-on-error -d core_restored core-….dump`
3. Put the files back, and use the same `CORE_SECRET_KEY`.
4. Point `CORE_DATABASE_URL` at the restored database, run `core-migrate`, start the roles, and check `/readyz` and a sign-in with
   an account that was there before.

## Go back to the release before
1. Do not run `alembic downgrade` in production: from 0027 on it drops the tables with automations, alerts and settings.
2. Migrations 0027 to 0033 add tables and columns with defaults, and let `org_id` of a bot update be empty (0030). The image
   before them has been written against the older schema and does not read the new parts; start it without its migration step.
   This has been read from the migrations, not tried.
3. Only when the data itself is wrong: restore the dump from before the release. What was written since then is lost; say so first.
