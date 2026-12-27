#!/bin/sh
# Dedicated PostgreSQL 17 cluster. Execute as a file, never source into the entrypoint.
set +x
set -eu
umask 077
export LC_ALL=C
unset PGSERVICE PGHOSTADDR
: "${POSTGRES_USER:=postgres}"
owners="kadr niroo fori moaref pazira ahanroba vaght tavan sohbat tik shafaf"
talent=""
case "${RESANA_TALENT_DATABASES:-false}" in
    true)
        talent="jaryan jooya masir separ tajrobe vitrin"
        owners="$owners $talent" ;;
    false) ;;
    *) echo >&2 'RESANA_TALENT_DATABASES must be true or false'; exit 1 ;;
esac
# Database, schema, principal, access. The same rows drive repair and readiness.
# A report principal is intentionally NOLOGIN. "read" adds access to another
# service's schema without granting writes or exposing Alembic state.
grants="kadr kadr_api kadr_app write
kadr kadr_api kadr_reports report
kadr kadr_intake kadr_worker own
kadr kadr_screening kadr_worker own
kadr kadr_publisher kadr_worker own
ahanroba ahanroba_agent ahanroba_agent write
tavan tavan_api tavan_app write
tavan tavan_grader tavan_grader write
tavan tavan_grader tavan_app read
shafaf shafaf_api shafaf_app write
shafaf shafaf_ingest shafaf_ingest write
shafaf shafaf_analytics shafaf_analytics write"
for db in moaref pazira ahanroba vaght sohbat tik $talent; do
    schema=public
    if [ "$db" = masir ]; then schema=api; fi
    grants="$grants
$db $schema ${db}_app write"
done
logins="$owners"
while read -r db schema role access; do
    case "$access" in
        report) continue ;;
        own|read|write) ;;
        *) echo >&2 'Invalid product grant mode'; exit 1 ;;
    esac
    case " $logins " in
        *" $role "*) ;;
        *) logins="$logins $role" ;;
    esac
done <<EOF
$grants
EOF

sql() {
    psql -X -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" "$@"
}

# One psql process and one catalog query per database. Schema catalogs are
# database-local. Do not connect once for every grant, or use service passwords.
ready_sql() {
    cat <<'SQL'
WITH expected AS (
  SELECT unnest(string_to_array(:'roles', ' ')) AS name
)
SELECT NOT EXISTS (
  SELECT FROM expected e LEFT JOIN pg_roles r ON r.rolname=e.name
  WHERE r.oid IS NULL OR r.rolcanlogin <> (e.name <> 'kadr_reports')
     OR r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls
     OR (r.rolcanlogin AND (r.rolconnlimit=0 OR r.rolvaliduntil <= now()))
     OR shobj_description(r.oid,'pg_authid') IS DISTINCT FROM 'resana-product-bootstrap-v1'
     OR EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
) AND NOT EXISTS (
  SELECT FROM unnest(string_to_array(:'owners', ' ')) AS o(name)
  LEFT JOIN pg_database d ON d.datname=o.name
  WHERE d.oid IS NULL OR NOT d.datallowconn OR d.datconnlimit=0
     OR pg_get_userbyid(d.datdba)<>o.name OR NOT has_database_privilege(d.datdba,d.oid,'CONNECT')
     OR EXISTS (SELECT FROM aclexplode(coalesce(d.datacl,acldefault('d',d.datdba)))
                WHERE grantee=0 AND privilege_type='CONNECT')
) AS valid \gset
\if :valid
\else
\warn 'Product database or managed role is not ready'
\quit
\endif
SQL
    for db in $owners; do
        # Niroo and Fori run under the owner login, with no separate app grants.
        case "$db" in niroo|fori) continue ;; esac
        printf '\\connect %s\n' "$db"
        cat <<'SQL'
WITH expected AS (
  SELECT split_part(line,' ',2) AS schema_name, split_part(line,' ',3) AS principal,
         split_part(line,' ',4) AS mode
  FROM string_to_table(:'grants', E'\n') AS lines(line)
  WHERE split_part(line,' ',1)=current_database()
)
SELECT NOT EXISTS (
  SELECT FROM expected e
  LEFT JOIN pg_namespace n ON n.nspname=e.schema_name
  LEFT JOIN pg_roles r ON r.rolname=e.principal
  WHERE n.oid IS NULL OR r.oid IS NULL
     OR (e.mode<>'report' AND NOT has_database_privilege(r.oid,current_database(),'CONNECT'))
     OR NOT has_schema_privilege(r.oid,n.oid,'USAGE')
     OR (e.mode='own' AND (
          n.nspowner<>r.oid OR NOT has_schema_privilege(r.oid,n.oid,'CREATE')
          OR NOT has_database_privilege(r.oid,current_database(),'CREATE')))
     -- The default public schema also grants USAGE to PUBLIC. Require the
     -- explicit grant, so losing it cannot go unnoticed until hardening.
     OR (e.mode<>'own' AND NOT EXISTS (
          SELECT FROM aclexplode(n.nspacl) WHERE grantee=r.oid AND privilege_type='USAGE'))
) AS valid \gset
\if :valid
\else
\warn 'Missing service or worker privilege in' :DBNAME
\quit
\endif
SQL
    done
    printf '%s\n' '\echo ready'
}

if [ "${1:-}" = "--ready" ]; then
    export PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=3000'
    result=$(ready_sql | sql -w -d postgres -At -v roles="$logins kadr_reports" \
             -v owners="$owners" -v grants="$grants")
    [ "$result" = ready ] || exit 1
    exit 0
fi

# Only constant role identifiers above reach this expansion. Check every secret before
# creating anything. Do not pass passwords as command arguments or interpolate in SQL.
seen=" "
for role in $logins; do
    name=RESANA_DB_$(printf %s "$role" | tr 'a-z' 'A-Z')
    eval "secret=\${$name-}"
    case "$secret" in
        *[!a-fA-F0-9]*) echo >&2 "$name must contain exactly 48 hex digits"; exit 1 ;;
    esac
    [ "${#secret}" -eq 48 ] || { echo >&2 "$name must contain exactly 48 hex digits"; exit 1; }
    case "$seen" in
        *" $secret "*) echo >&2 "$name reuses another database password"; exit 1 ;;
    esac
    seen="$seen$secret "
    unset secret
done
unset seen

for role in $logins kadr_reports; do
    sql -d postgres -v r="$role" <<'SQL'
BEGIN;
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname=:'r') AS missing \gset
\if :missing
CREATE ROLE :"r" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
COMMENT ON ROLE :"r" IS 'resana-product-bootstrap-v1';
\else
SELECT EXISTS (
  SELECT FROM pg_roles r WHERE rolname=:'r'
    AND shobj_description(oid,'pg_authid')='resana-product-bootstrap-v1'
    AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
    AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
) AS managed \gset
\if :managed
\else
\echo 'Refusing unmanaged or privileged role' :r
DO $$ BEGIN RAISE EXCEPTION 'Unmanaged or privileged database role'; END; $$;
\endif
\endif
COMMIT;
SQL
    if [ "$role" = kadr_reports ]; then
        sql -d postgres -c 'ALTER ROLE kadr_reports NOLOGIN'
        continue
    fi
    name=RESANA_DB_$(printf %s "$role" | tr 'a-z' 'A-Z')
    eval "secret=\${$name-}"
    # psql hashes locally. Suppress statement logging for the verifier as well.
    printf '%s\n%s\n' "$secret" "$secret" | sql -d postgres \
        -w \
        -c "SET log_statement='none'; SET log_min_duration_statement=-1; SET log_min_duration_sample=-1; SET log_min_error_statement=panic; SET password_encryption='scram-sha-256'" \
        -c "\\password $role" -c "ALTER ROLE $role LOGIN"
    unset secret
done

sql -d postgres -c 'REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC'
for db in $owners; do
    sql -d postgres -v db="$db" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'db')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname=:'db') \gexec
SELECT pg_get_userbyid(datdba)=:'db' AS owned FROM pg_database WHERE datname=:'db' \gset
\if :owned
\else
\echo 'Refusing database with mismatched owner' :db
DO $$ BEGIN RAISE EXCEPTION 'Database owner mismatch'; END; $$;
\endif
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO :"db";
SQL
    sql -d "$db" <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- Alembic creates its version table alongside application tables. Keep it private
-- even when a migration grants privileges on every table in the schema.
CREATE SCHEMA IF NOT EXISTS resana_admin AUTHORIZATION CURRENT_USER;
REVOKE ALL ON SCHEMA resana_admin FROM PUBLIC;
CREATE OR REPLACE FUNCTION resana_admin.guard_migrations() RETURNS event_trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $body$
DECLARE item record;
BEGIN
  IF current_user <> current_database() THEN RETURN; END IF;
  FOR item IN
    SELECT DISTINCT n.nspname, r.rolname
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN LATERAL aclexplode(c.relacl) a JOIN pg_roles r ON r.oid=a.grantee
    WHERE c.relname='alembic_version' AND c.relkind='r'
      AND c.relowner<>a.grantee AND pg_get_userbyid(c.relowner)=current_user
  LOOP
    EXECUTE format('REVOKE ALL ON TABLE %I.alembic_version FROM %I',item.nspname,item.rolname);
  END LOOP;
END
$body$;
REVOKE ALL ON FUNCTION resana_admin.guard_migrations() FROM PUBLIC;
BEGIN;
DROP EVENT TRIGGER IF EXISTS resana_guard_migrations;
CREATE EVENT TRIGGER resana_guard_migrations ON ddl_command_end
  WHEN TAG IN ('CREATE TABLE','GRANT') EXECUTE FUNCTION resana_admin.guard_migrations();
COMMIT;
SQL
    case "$db" in
        kadr|shafaf|masir|jaryan) sql -d "$db" -c 'CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public' ;;
        niroo|vaght) sql -d "$db" -c 'CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public' ;;
    esac
done

# All application objects must be created by the named migration owner.
grant_schema() {
    sql -d "$1" -v owner="$1" -v s="$2" -v r="$3" <<'SQL'
BEGIN;
GRANT CONNECT ON DATABASE :"owner" TO :"r";
SET LOCAL ROLE :"owner";
CREATE SCHEMA IF NOT EXISTS :"s" AUTHORIZATION :"owner";
GRANT USAGE ON SCHEMA :"s" TO :"r";
-- Preserve administrator-owned objects and avoid granting access to migration state.
SELECT format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %s TO %I',
              string_agg(c.oid::regclass::text, ', '), :'r')
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname=:'s' AND pg_get_userbyid(c.relowner)=current_user
  AND c.relkind IN ('r','p','v','f') AND c.relname <> 'alembic_version'
HAVING count(*) > 0 \gexec
SELECT format('GRANT USAGE, SELECT ON SEQUENCE %s TO %I',
              string_agg(c.oid::regclass::text, ', '), :'r')
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname=:'s' AND pg_get_userbyid(c.relowner)=current_user AND c.relkind='S'
HAVING count(*) > 0 \gexec
ALTER DEFAULT PRIVILEGES IN SCHEMA :"s" GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"r";
ALTER DEFAULT PRIVILEGES IN SCHEMA :"s" GRANT USAGE, SELECT ON SEQUENCES TO :"r";
COMMIT;
SQL
}

while read -r db schema role access; do
    case "$access" in
        write) grant_schema "$db" "$schema" "$role" ;;
        own)
            sql -d "$db" -v db="$db" -v s="$schema" -v r="$role" <<'SQL'
BEGIN;
GRANT CONNECT, CREATE ON DATABASE :"db" TO :"r";
CREATE SCHEMA IF NOT EXISTS :"s" AUTHORIZATION :"r";
SELECT pg_get_userbyid(nspowner)=:'r' AS owned FROM pg_namespace WHERE nspname=:'s' \gset
\if :owned
\else
DO $$ BEGIN RAISE EXCEPTION 'Worker schema owner mismatch'; END; $$;
\endif
GRANT USAGE, CREATE ON SCHEMA :"s" TO :"r";
COMMIT;
SQL
            ;;
        report)
            sql -d "$db" -v s="$schema" -v r="$role" <<'SQL'
GRANT USAGE ON SCHEMA :"s" TO :"r";
SQL
            ;;
        read)
            sql -d "$db" -v db="$db" -v s="$schema" -v r="$role" <<'SQL'
BEGIN;
GRANT CONNECT ON DATABASE :"db" TO :"r";
SET LOCAL ROLE :"db";
GRANT USAGE ON SCHEMA :"s" TO :"r";
SELECT format('GRANT SELECT ON TABLE %s TO %I', string_agg(c.oid::regclass::text, ', '), :'r')
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname=:'s' AND pg_get_userbyid(c.relowner)=current_user
  AND c.relkind IN ('r','p','v','f') AND c.relname <> 'alembic_version'
HAVING count(*) > 0 \gexec
ALTER DEFAULT PRIVILEGES IN SCHEMA :"s" GRANT SELECT ON TABLES TO :"r";
COMMIT;
SQL
            ;;
    esac
done <<EOF
$grants
EOF
echo 'Resana product databases and service roles are ready.'
