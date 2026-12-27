FROM grafana/grafana:13.2.0@sha256:3fd54ae1214669f8355f065ec9f6445d5279a3d77095ab048ca045685272429b
ENV GF_AUTH_ANONYMOUS_ENABLED=false \
    GF_USERS_ALLOW_SIGN_UP=false \
    GF_ANALYTICS_REPORTING_ENABLED=false \
    GF_ANALYTICS_CHECK_FOR_UPDATES=false \
    GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false \
    GF_PLUGINS_PREINSTALL_DISABLED=true \
    GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/etc/grafana/resana-dashboards/operations.json
COPY deploy/production/monitor/provisioning/ /etc/grafana/provisioning/
COPY deploy/production/monitor/dashboards/ /etc/grafana/resana-dashboards/
COPY --chmod=0555 deploy/production/monitor/start-grafana.sh /usr/local/bin/start-grafana
EXPOSE 3000
ENTRYPOINT ["/usr/local/bin/start-grafana"]
