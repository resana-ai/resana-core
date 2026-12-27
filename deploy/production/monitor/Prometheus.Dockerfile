FROM prom/prometheus:v3.11.0@sha256:dda13e28bf95a5e5ca5b8ed56852006094c1c8e8871d9c9dbeed30aa6e55271f
COPY deploy/production/monitor/prometheus.yml /etc/prometheus/prometheus.yml
COPY deploy/production/monitor/alerts.yml /etc/prometheus/alerts.yml
COPY --chmod=0555 deploy/production/monitor/start-prometheus.sh /usr/local/bin/start-prometheus
EXPOSE 9090
ENTRYPOINT ["/usr/local/bin/start-prometheus"]
