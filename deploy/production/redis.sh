#!/bin/sh
set -eu
umask 077
: "${REDISCLI_AUTH:?required}"
printf 'requirepass %s\n' "$REDISCLI_AUTH" > /dev/shm/resana.conf
exec docker-entrypoint.sh redis-server /dev/shm/resana.conf --appendonly yes --maxmemory 192mb --maxmemory-policy noeviction
