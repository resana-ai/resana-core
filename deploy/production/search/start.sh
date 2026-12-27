#!/bin/sh
set -eu
case "${SEARCH_PASSWORD:-}" in
  ""|*[!0123456789abcdefABCDEF]*) echo "SEARCH_PASSWORD must be 48 hex characters" >&2; exit 1 ;;
esac
if [ "${#SEARCH_PASSWORD}" -ne 48 ]; then
  echo "SEARCH_PASSWORD must be 48 hex characters" >&2
  exit 1
fi
exec haproxy -db -f /usr/local/etc/haproxy/haproxy.cfg
