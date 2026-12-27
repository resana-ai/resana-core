# Product PostgreSQL bootstrap

Build with the Core repository root as the context and `deploy/production/db/Dockerfile`. Use an empty dedicated persistent PostgreSQL 17 volume, separate from the Core database. Leave `POSTGRES_USER=postgres` and `POSTGRES_DB=postgres` and supply a private `POSTGRES_PASSWORD`. Only the database service receives that bootstrap password.

Supply 25 distinct random secrets, each exactly 48 hexadecimal characters. Generate each from 24 random bytes and store it in the deployment secret manager. The login is the lowercase suffix after `RESANA_DB_`. Use `postgresql+asyncpg://<login>:<secret>@<private-database-service>:5432/<database>` in the corresponding product. Never grant application containers the bootstrap login.

| Database | Owner secret | Runtime secret | Product URL variables in owner, runtime order |
| --- | --- | --- | --- |
| `kadr` | `RESANA_DB_KADR` | `RESANA_DB_KADR_APP` | `KADR_MIGRATION_DATABASE_URL`, `KADR_DATABASE_URL` |
| `niroo` | `RESANA_DB_NIROO` | same login | `NIROO_API_DATABASE_URL` |
| `fori` | `RESANA_DB_FORI` | same login | `FORI_DATABASE_URL` |
| `moaref` | `RESANA_DB_MOAREF` | `RESANA_DB_MOAREF_APP` | `MOAREF_MIGRATION_DATABASE_URL`, `MOAREF_DATABASE_URL` |
| `pazira` | `RESANA_DB_PAZIRA` | `RESANA_DB_PAZIRA_APP` | `PAZIRA_MIGRATION_DATABASE_URL`, `PAZIRA_DATABASE_URL` |
| `ahanroba` | `RESANA_DB_AHANROBA` | `RESANA_DB_AHANROBA_APP` | `AHANROBA_MIGRATION_DATABASE_URL`, `AHANROBA_DATABASE_URL` |
| `vaght` | `RESANA_DB_VAGHT` | `RESANA_DB_VAGHT_APP` | `VAGHT_MIGRATION_DATABASE_URL`, `VAGHT_DATABASE_URL` |
| `tavan` | `RESANA_DB_TAVAN` | `RESANA_DB_TAVAN_APP` | `TAVAN_MIGRATION_DATABASE_URL`, `TAVAN_DATABASE_URL` |
| `sohbat` | `RESANA_DB_SOHBAT` | `RESANA_DB_SOHBAT_APP` | `SOHBAT_MIGRATION_DATABASE_URL`, `SOHBAT_DATABASE_URL` |
| `tik` | `RESANA_DB_TIK` | `RESANA_DB_TIK_APP` | `TIK_MIGRATION_DATABASE_URL`, `TIK_DATABASE_URL` |
| `shafaf` | `RESANA_DB_SHAFAF` | `RESANA_DB_SHAFAF_APP` | `SHAFAF_MIGRATION_DATABASE_URL`, `SHAFAF_DATABASE_URL` |

| Additional secret | Database | Product URL variable | Access |
| --- | --- | --- | --- |
| `RESANA_DB_KADR_WORKER` | kadr | `KADR_WORKER_DATABASE_URL` | Owns the intake, screening and publisher schemas. Requires database CREATE to run its schema checks. |
| `RESANA_DB_AHANROBA_AGENT` | ahanroba | `AHANROBA_AGENT_DATABASE_URL` | Agent schema |
| `RESANA_DB_TAVAN_GRADER` | tavan | `TAVAN_GRADER_DATABASE_URL` | Grader schema. The API can read grader results. |
| `RESANA_DB_SHAFAF_INGEST` | shafaf | `SHAFAF_INGEST_DATABASE_URL` | Ingest schema |
| `RESANA_DB_SHAFAF_ANALYTICS` | shafaf | `SHAFAF_ANALYTICS_DATABASE_URL` | Analytics schema |

The bootstrap creates database and role boundaries, required `pg_trgm` and `btree_gist` extensions, and permissions on current and future objects. `kadr_reports` is a non-login role. Execute all product migration jobs as the respective owner, including secondary schemas. The owner must create the objects for default privileges to apply. A database-local event trigger keeps Alembic migration state private when migration scripts grant privileges on all tables. Niroo and Fori currently share a single owner login between migrations and the API by design of their Compose files. They have broader access inside their own databases.

The official image runs `02-products.sh` on first initialization only. For a repair or coordinated credential rotation, back up first and run `/docker-entrypoint-initdb.d/02-products.sh` inside the database container as the postgres OS user without a TTY. Preserve the same environment, local socket and bootstrap access. The script validates inputs before changes, refuses unmanaged roles and mismatched database ownership, and sets each managed password from its current environment. A rerun preserves product records. Update dependent service DSNs together if changing secrets. Use the private service network with no public PostgreSQL port.

## Talent databases

The default profile keeps the original 11 databases. For a full installation set
`RESANA_TALENT_DATABASES=true` and provide two additional independent secrets per
product in the same 48-hex format. All 37 secrets are checked before any role is
changed. On a populated volume, take a backup, keep the old secrets unchanged,
and follow the bootstrap rerun procedure above. The readiness check verifies
the database names and owners for the selected profile. Switching the flag off
does not delete data or revoke existing accounts.

| Database | Migration owner secret | Runtime login secret | Schema |
| --- | --- | --- | --- |
| jaryan | RESANA_DB_JARYAN | RESANA_DB_JARYAN_APP | public |
| jooya | RESANA_DB_JOOYA | RESANA_DB_JOOYA_APP | public |
| masir | RESANA_DB_MASIR | RESANA_DB_MASIR_APP | api |
| separ | RESANA_DB_SEPAR | RESANA_DB_SEPAR_APP | public |
| tajrobe | RESANA_DB_TAJROBE | RESANA_DB_TAJROBE_APP | public |
| vitrin | RESANA_DB_VITRIN | RESANA_DB_VITRIN_APP | public |

Run migrations as the owner. Use the corresponding `_app` login for normal requests.
Jooya's standalone Compose file provisions its own database. To use these roles,
supply external database URLs for migration and runtime separately. Set
`RESANA_PROBE_PRODUCTS` on the monitoring stack to the space-separated list of
enabled product names. Keep the `<name>-api` aliases. The readiness ports for
Jooya and Vitrin are 9340 and 9320 respectively.
