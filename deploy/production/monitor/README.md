# Private Core monitoring

Build these two images from the repository root. The [monitoring Compose file](../../../compose.coolify.monitor.yaml) attaches both to the existing private production network. Leave both services without public routes or host port mappings.

| Component | Required runtime settings | Storage | Probe |
| --- | --- | --- | --- |
| `Prometheus.Dockerfile` based on `prom/prometheus:v3.11.0` | The same `CORE_METRICS_TOKEN` used by the Core API | `/prometheus` writable by `nobody`, 15 days of samples | `http://resana-prometheus:9090/-/ready` |
| `Grafana.Dockerfile` based on `grafana/grafana:13.2.0` | `GF_SECURITY_ADMIN_PASSWORD` with at least 16 characters and a stable `GF_SECURITY_SECRET_KEY` with at least 32 characters | `/var/lib/grafana` writable by UID 472 | `http://resana-grafana:3000/api/health` |

Generate unrelated random secrets and inject them at runtime using the deployment secret manager. Keep the Grafana encryption key with the encrypted database backups. The administrator password initializes a new Grafana database. For an existing volume, rotate the password through Grafana's administration controls. Restrict Grafana to authorized operators through private access such as an authenticated tunnel. Anonymous sign-in and self-registration are disabled. Prometheus itself has no login, so only trusted services should share its network.

## Scraping and access

The Core API must resolve as `resana-core:8080` from Prometheus. It receives `GET /metrics` every 15 seconds with a bearer credential. Redirects are disabled. HTTP carries that credential on the private network. Restrict network membership and use an encrypted tunnel or equivalent protection if the traffic crosses untrusted hosts.

The Prometheus startup script writes the credential in an isolated directory under `/dev/shm` using a restrictive umask. Keep that memory-backed filesystem writable. The config refers to the file with a relative path. The script removes the token from the environment before starting Prometheus. Do not pass the token as a build argument, Grafana setting or CLI option. When rotating the token, update both Core and Prometheus and recreate the containers. A mismatched token causes the scrape to fail.

Grafana's provisioned `prometheus` data source connects to `http://resana-prometheus:9090` through the server. The dashboards live under `/etc/grafana/resana-dashboards` so a fresh or restored data volume does not cover the JSON files. The Operations dashboard is the default home page. Changes to either dashboard should ship with a new image.

## Reading the dashboards

- **Operations** shows API scrape status, requests per second, 5xx percentage, p95 time to first byte, traffic by status, slow routes, errors by route, scrape duration, resident memory and CPU. A successful scrape does not establish database readiness. Check Core's `/readyz` separately.
- **AI layer** uses the [repository's existing AI panels](../../observability/grafana/dashboards/ai-layer.json) with the API labels, plus token rates and MCP product availability. The Tempo panel is excluded because this stack provisions only Prometheus. Worker-only samples require an embedded worker or a separate scrape configuration for worker processes. No samples means the selected time range lacks observations. The MCP gauge reflects the last observed tool discovery.

After startup, sign in to Grafana, open **Resana Core** and verify both dashboards. Query `up{job="resana-core",role="api"}` in Explore. Expect a value of one. Request a normal Core page and check `core_http_requests_total{job="resana-core"}` after the next scrape. Health and metrics probes are excluded from request counts. If the target is down, inspect private DNS, token consistency and the configured path before enabling any public-facing applications.

## Sandbox evidence

OpenSandbox ran Prometheus 3.11.0 and Grafana 13.2.0 with disposable runtime credentials, the upstream Grafana startup script, the provisioned dashboards and a real Core FastAPI metrics handler. The test used local DNS aliases and disabled Core's application lifespan to isolate HTTP instrumentation from production databases and workers. Promtool accepted the generated config. Missing required secrets prevented startup. Core rejected absent and invalid bearer tokens with HTTP 401. Grafana rejected anonymous dashboard searches. Authenticated Grafana queries returned a healthy data source, both dashboards, a scrape value of one and observed request counts. All 20 panel expressions ran in Prometheus using a two-minute rate interval. These checks did not generate model traffic or verify real worker samples. Registry checks confirmed the image tags and health probe binaries. The sandbox ran the component binaries without building Docker layers.

## Product health

The private, unprivileged `resana-probes` service evaluates a fixed inventory every 30 seconds. Grafana's Operations dashboard shows `resana_dependency_up` by service, including product and Core readiness, the current Core scrape in Prometheus, the search authentication challenge, and the database, cache and broker TCP listeners. TCP success does not prove credential validity. The collector's own readiness detects a stalled observer. Scrape `up{job="resana-probes"}` must also be one. Logs report only service status, available system memory and free space on the container filesystem. Compare with actual provider capacity and persistent volume telemetry. The observer does not inspect credentials, container sockets, request payloads, customer data or external URLs.

## Incident routing

The private Prometheus instance loads eight rules from `alerts.yml`. The Operations dashboard shows firing alerts. An absent time series can mean that the collector is down. Check the API and probe scrape panels before interpreting a quiet dashboard.

| Condition | Window before the alert fires |
| --- | --- |
| Core scrape unavailable or missing | 2 minutes |
| Probe collector down or missing its Core series | 2 minutes |
| Dependency readiness fails | 3 minutes |
| Server error ratio above 5% with at least 20 requests per five minutes | 5 minutes |
| HTTP p95 over one second | 10 minutes |
| Product MCP endpoint unavailable | 5 minutes |
| Registered tools differ from the product | 15 minutes |
| Free space below 2 GiB on the probe filesystem | 5 minutes |

Run `promtool check rules alerts.yml` and `promtool test rules alerts.test.yml` from this directory with the pinned Prometheus release. Run the config check against the runtime copy, where the bearer credential file is present. The disk gauge measures the probe filesystem. Verify database and object store volume capacity separately.

Leave `RESANA_ALERTMANAGER_ENABLED=false` for dashboard-only operation. For notifications, first provision a private Alertmanager on the products network at `resana-alertmanager:9093`. Have the operations owner verify the recipient, escalation policy and receiver credentials. Set the flag to `true` on Prometheus and redeploy that service. Confirm the target under the Prometheus status page, then rehearse one authorized incident and its recovery in staging. Disabling the flag stops forwarding and leaves evaluation active. The Compose project ships no recipient, webhook URL or messaging secret.
