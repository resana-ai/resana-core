#!/bin/sh
# Restores a dump into a database of its own and compares it with the source, table by table.
#   DB=core_live scripts/restore_rehearsal.sh        (as a role that may create databases)
# It only reads the source, and it drops the copy at the end.
set -eu
DB=${DB:?name the database to rehearse}
COPY="${DB}_rehearsal_$$"
DUMP=$(mktemp)
trap 'dropdb --if-exists "$COPY"; rm -f "$DUMP" "$DUMP.a" "$DUMP.b"' EXIT
counts() {
  psql -Atqd "$1" -c "select format('select %L, count(*) from %I.%I;', schemaname || '.' || tablename, schemaname, tablename)
    from pg_tables where schemaname not in ('pg_catalog', 'information_schema') order by 1" | psql -Atqd "$1" | sort
}
start=$(date +%s)
counts "$DB" > "$DUMP.a"
pg_dump -Fc "$DB" > "$DUMP"
createdb "$COPY"
pg_restore --no-owner --exit-on-error -d "$COPY" "$DUMP"
counts "$COPY" > "$DUMP.b"
echo "tables: $(wc -l < "$DUMP.a" | tr -d ' '), dump: $(wc -c < "$DUMP" | tr -d ' ') bytes, seconds: $(($(date +%s) - start))"
if cmp -s "$DUMP.a" "$DUMP.b"; then
  echo "RESTORE OK: every table has the same number of rows"
else
  echo "DIFFERENT (rows written meanwhile count too):"
  diff "$DUMP.a" "$DUMP.b" || true
  exit 1
fi
