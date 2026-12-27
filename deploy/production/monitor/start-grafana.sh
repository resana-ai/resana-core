#!/bin/sh
set -eu
: "${GF_SECURITY_ADMIN_PASSWORD:?Set a private Grafana administrator password at runtime}"
: "${GF_SECURITY_SECRET_KEY:?Set a persistent Grafana encryption key at runtime}"
if [ "${#GF_SECURITY_ADMIN_PASSWORD}" -lt 16 ] || [ "${#GF_SECURITY_SECRET_KEY}" -lt 32 ]; then
    echo 'Grafana requires an administrator password of at least 16 characters and an encryption key of at least 32 characters.' >&2
    exit 1
fi
exec /run.sh "$@"
