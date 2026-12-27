#!/bin/sh
set -eu
: "${CORE_METRICS_TOKEN:?CORE_METRICS_TOKEN is required at runtime}"
umask 077
# Keep the bearer token out of the image, process arguments, TSDB and config API.
# Prometheus resolves credentials_file relative to its configuration file.
runtime=$(mktemp -d /dev/shm/resana-monitor.XXXXXX)
cp /etc/prometheus/prometheus.yml "$runtime/prometheus.yml"
cp /etc/prometheus/alerts.yml "$runtime/alerts.yml"
# Rules are always visible locally. Delivery requires a provisioned private receiver.
case "${RESANA_ALERTMANAGER_ENABLED:-false}" in
    false) ;;
    true)
        cat >> "$runtime/prometheus.yml" <<'YAML'

alerting:
  alertmanagers:
    - static_configs:
        - targets: ["resana-alertmanager:9093"]
YAML
        ;;
    *) echo >&2 "Invalid RESANA_ALERTMANAGER_ENABLED"; exit 1 ;;
esac
printf '%s' "$CORE_METRICS_TOKEN" > "$runtime/core.bearer"
unset CORE_METRICS_TOKEN
exec /bin/prometheus \
    --config.file="$runtime/prometheus.yml" \
    --storage.tsdb.path=/prometheus \
    --storage.tsdb.retention.time=15d \
    --web.listen-address=0.0.0.0:9090 "$@"
