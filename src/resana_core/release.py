"""Read-only production configuration checks. Never print credentials or configuration values."""

import os
from urllib.parse import urlsplit

from pydantic import ValidationError
from pydantic_settings import SettingsError
from yaml import YAMLError

from resana_core import registry
from resana_core.agents.definitions import load_builtin
from resana_core.agents.guidance import BY_AGENT
from resana_core.approved_access import unapproved
from resana_core.settings import Settings, get_settings
from resana_core.web.core import HIRE, SHARED, TALENT


def _origin(value: str, *, public: bool, prefix: str = "") -> bool:
    try:
        parts = urlsplit(value)
        host = parts.hostname
        return bool(
            host
            and host not in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
            and not host.endswith(".localhost")
            and parts.scheme in ({"https"} if public else {"https", "http"})
            and parts.username is None
            and parts.port != 0
            and not parts.query
            and not parts.fragment
            and parts.path == prefix
        )
    except ValueError:
        return False


def release_issues(
    settings: Settings, products: list[registry.ProductManifest], *, all_products: bool
) -> list[str]:
    issues: list[str] = []
    if settings.env != "production":
        issues.append("Set CORE_ENV to production.")
    if settings.directory_only:
        issues.append("Directory mode is enabled. Account and hiring operations are closed.")
    if not _origin(settings.public_url, public=True) or settings.issuer != settings.public_url:
        issues.append("Set matching public HTTPS origins for CORE_PUBLIC_URL and CORE_ISSUER.")
    if settings.allow_dynamic_registration:
        issues.append("Disable dynamic client registration for this installation.")
    if not settings.metrics_token:
        issues.append("Set CORE_METRICS_TOKEN.")
    if not settings.redis_url or not settings.kafka_bootstrap:
        issues.append("Configure Redis and the Kafka event broker.")
    if not settings.smtp_host or settings.smtp_host in {
        "mailpit",
        "resana-mail",
        "localhost",
        "127.0.0.1",
    }:
        issues.append("Replace the development email receiver.")
    if not settings.require_malware_scan or not settings.clamd_host:
        issues.append("Configure document scanning and require it for hiring uploads.")
    if not settings.openrouter_key().strip():
        issues.append("Configure a server-side OpenRouter key.")
    if not settings.ai_free_models_only or settings.ai_openrouter_data_collection != "deny":
        issues.append("Use free models only and disable provider data collection.")
    if settings.ai_trace_content:
        issues.append("Disable AI content tracing for applicant data.")
    if os.getenv("FORWARDED_ALLOW_IPS", "").strip() == "*":
        issues.append("Limit proxy trust to the deployment ingress.")
    by_id = {product.id: product for product in products}
    if not by_id:
        issues.append("No product manifests found.")
    if all_products:
        issues.extend(
            f"{missing} manifest missing."
            for missing in sorted(set(HIRE + SHARED + TALENT) - by_id.keys())
        )
    if waiting := unapproved(products, settings):
        issues.append(
            "Review these additional permission requests before production: " + ", ".join(waiting)
        )
    used: set[str] = {settings.secret_key.get_secret_value()}
    endpoints: set[str] = set()
    for p in products:
        if not _origin(p.public_url or "", public=True):
            issues.append(f"{p.id} needs a public HTTPS origin.")
        prefix = "/api" if p.id == "niroo" and (p.api_url or "").endswith("/api") else ""
        if not _origin(p.api_url or "", public=False, prefix=prefix) or p.api_url in endpoints:
            issues.append(f"{p.id} needs a distinct, reachable API origin.")
        endpoints.add(p.api_url or "")
        if not p.mcp or p.mcp.url.rstrip("/") != f"{p.api_url}/mcp" or p.mcp.audience != p.id:
            issues.append(f"{p.id} MCP path or audience mismatch.")
        if not any("client_credentials" in c.grant_types for c in p.oidc_clients):
            issues.append(f"{p.id} service client missing.")
        if not any("authorization_code" in c.grant_types for c in p.oidc_clients):
            issues.append(f"{p.id} browser client missing.")
        for c in p.oidc_clients:
            if "authorization_code" in c.grant_types and not registry.browser_uris(
                c.redirect_uris, settings
            ):
                issues.append(f"{c.client_id} lacks an HTTPS sign-in callback.")
            if c.type == "public":
                continue
            secret = os.getenv(c.secret_variable(), "")
            if (
                not secret.strip()
                or secret == c.dev_secret
                or secret == f"{c.client_id}-dev-secret"
            ):
                issues.append(f"Configure {c.secret_variable()} for {c.client_id}.")
            elif secret in used:
                issues.append(f"Use a separate value for {c.secret_variable()}.")
            else:
                used.add(secret)
    builtin = load_builtin()
    for name, topic in sorted((a, t) for a, topics in BY_AGENT.items() for t in topics):
        copilot = builtin[name]
        play = copilot.playbook(topic)
        if not play or not play.steps:
            issues.append(f"Missing guided workflow {topic}.")
            continue
        for step in play.steps:
            product, _, tool = step.tool.partition(".")
            if product == "core" or product not in by_id:
                continue
            if by_id[product].tools.get(tool) != "read" or not copilot.allows_tool(step.tool):
                issues.append(f"{topic} requires enabled read tool {step.tool}.")
    return issues


def check_release(all_products: bool) -> int:
    try:
        settings = get_settings()
        products = registry.load_dir(registry.manifest_dir(settings))
        issues = release_issues(settings, products, all_products=all_products)
    except ValidationError, SettingsError, ValueError, OSError, YAMLError:
        print("Invalid settings or product manifests. Check server configuration.")
        return 2
    if issues:
        for item in issues:
            print(f"- {item}")
        return 1
    print(
        f"Configuration checked for {len(products)} products. Live connections still require verification."
    )
    return 0
