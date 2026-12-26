"""Exercise the operator's complete environment and each role's Compose contract."""

import re
from pathlib import Path
from typing import cast

import pytest
import yaml
from alembic import command
from alembic.config import Config
from fastapi import Request
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import approved_access, cli, registry, release
from resana_core.scopes import ASSISTANT_PAGES
from resana_core.settings import Settings
from resana_core.web.core import client_ip

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def product_environment() -> dict[str, str]:
    environment: dict[str, str] = {}
    for path in (DEPLOY / "products").glob("*.yaml"):
        for key in re.findall(r"\$\{([A-Z_]+_URL):", path.read_text()):
            environment[key] = f"https://{key.lower().replace('_', '-')}.example.org"
        for client in registry.load_file(path, {}).oidc_clients:
            if client.type == "confidential":
                environment[client.secret_variable()] = (
                    f"unique-test-only-secret-for-{client.client_id}"
                )
    return environment


def deployment() -> Settings:
    return Settings(
        env="production",
        public_url="https://core.example.org",
        issuer="https://core.example.org",
        database_url="postgresql://core:synthetic-password@db/core",
        secret_key=SecretStr("example-key-for-testing-releases-only"),
        secure_cookies=True,
        smtp_host="mail.example.org",
        require_malware_scan=True,
        clamd_host="scan",
        redis_url="redis://cache:6379",
        kafka_bootstrap="events:9092",
        allow_dynamic_registration=False,
        metrics_token=SecretStr("test-only"),
        ai_openrouter_api_key=SecretStr("test-only"),
    )


def test_every_compose_role_receives_the_operator_environment() -> None:
    services = yaml.safe_load((DEPLOY / "compose/core.yaml").read_text())["services"]
    expected = product_environment()
    for role in ("core", "core-worker", "core-scheduler", "core-agents", "core-migrate"):
        env = services[role]["environment"]
        assert expected.keys() <= env.keys()
        assert {key: registry.expand(env[key], expected) for key in expected} == expected
        assert env["CORE_AI_FREE_MODELS_ONLY"] == "true"
        assert env["CORE_AI_OPENROUTER_DATA_COLLECTION"] == "deny"


def test_release_and_single_product(monkeypatch: pytest.MonkeyPatch) -> None:
    overrides = product_environment()
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    settings = deployment()
    products = registry.load_dir(DEPLOY / "products", overrides)
    assert not release.release_issues(settings, products, all_products=True)
    assert not release.release_issues(settings, products[:1], all_products=False)
    missing = release.release_issues(settings, products[:1], all_products=True)
    assert len(missing) == 16
    monkeypatch.setenv("CORE_CLIENT_SECRET_KADR", "")
    monkeypatch.setenv("CORE_CLIENT_SECRET_FORI_API", overrides["CORE_CLIENT_SECRET_TIK"])
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    settings.ai_free_models_only = False
    products[0].api_url = "http://localhost:8000"
    problems = " ".join(release.release_issues(settings, products, all_products=True))
    assert "CORE_CLIENT_SECRET_KADR" in problems
    assert "separate value" in problems
    assert "free models" in problems
    assert "proxy" in problems
    assert "API origin" in problems
    assert not any(value in problems for value in overrides.values())


@pytest.mark.anyio
async def test_new_access_still_requires_production_review() -> None:
    products = registry.load_dir(DEPLOY / "products", {})
    settings = deployment()
    assert not settings.approved_access
    assert approved_access.unapproved(products, settings) == []
    settings.copilot_client_id = "another-copilot"
    waiting = sorted(f"another-copilot={scope}" for scope in ASSISTANT_PAGES)
    assert approved_access.unapproved(products, settings) == waiting
    problems = release.release_issues(settings, products, all_products=True)
    assert any(all(entry in problem for entry in waiting) for problem in problems)
    settings.product_manifests = str(DEPLOY / "products")
    with pytest.raises(registry.ManifestError) as caught:
        await registry.sync_files(cast(AsyncSession, None), settings)
    assert all(entry in str(caught.value) for entry in waiting)
    settings.approved_access = waiting
    assert not approved_access.unapproved(products, settings)


def test_every_production_decision_matches_an_exact_grant() -> None:
    products = registry.load_dir(DEPLOY / "products", {})
    specs = [s for m in products for s in m.scope_specs() if s.agent]
    granted = {f"assistant={s.name}" for s in specs}
    granted |= {f"{c.client_id}={s}" for m in products for c in m.oidc_clients for s in c.scopes}
    granted |= {f"resana-copilot={scope}" for scope in ASSISTANT_PAGES}
    ledger = approved_access.PRODUCTION_APPROVED
    assert ledger <= granted
    assert not approved_access.TEST_ONLY & ledger
    assert all("*" not in entry for entry in ledger)
    assert {f"assistant={s.name}" for s in specs if not s.outside} <= ledger
    expected = {
        "jooya.applications:write",
        "jooya.settings:read",
        "jooya.settings:write",
        "vitrin.facts:read",
        "vitrin.facts:write",
        "vitrin.imports:write",
    }
    assert expected <= {s.name for s in specs if not s.outside}
    assert {
        "tik-web=core.approvals:write",
        "vaght-web=core.approvals:write",
        "kadr=core.hires:write",
        "assistant=masir.org:read",
        "resana-copilot=core.orgs:write",
    } <= ledger
    assert not {"jooya.approvals:write", "jooya.autonomy:write", "sohbat.reviews:write"} & {
        s.name for s in specs
    }
    assert next(m for m in products if m.id == "sohbat").tools.get("search_records") == "read"


def test_network_profile_editing_is_separate_from_employer_account_access() -> None:
    from resana_core import scopes

    products = registry.load_dir(DEPLOY / "products", {})
    for method in ("PUT", "DELETE"):
        assert scopes.required(method, scopes.PREFIX + "/me/network-profile") == (
            "core.network_profile:write",
        )
    assert "core.network_profile:write" in scopes.CORE_SCOPES
    for product in products:
        if product.id in ("kadr", "fori", "vaght", "moaref", "pazira"):
            assert any("core.me:write" in c.scopes for c in product.oidc_clients)
            assert all("core.network_profile:write" not in c.scopes for c in product.oidc_clients)


def test_a_development_client_secret_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = deployment()
    kadr = registry.load_file(DEPLOY / "products" / "kadr.yaml", {})
    for spec in (c for c in kadr.oidc_clients if c.type == "confidential"):
        for value in {f"{spec.client_id}-dev-secret", spec.dev_secret or ""} - {""}:
            monkeypatch.setenv(spec.secret_variable(), value)
            with pytest.raises(registry.ManifestError) as caught:
                registry.client_secret(spec, settings)
            assert spec.secret_variable() in str(caught.value)
            assert value not in str(caught.value)
        monkeypatch.setenv(spec.secret_variable(), "a-synthetic-secret")
        assert registry.client_secret(spec, settings) == "a-synthetic-secret"
        monkeypatch.delenv(spec.secret_variable())
        assert registry.client_secret(spec, settings) is None  # the client is switched off


def test_web_redirects_and_trusted_client() -> None:
    urls = ["http://localhost:3500/api/auth/callback", "https://app.example.org/api/auth/callback"]
    settings = deployment()
    assert registry.browser_uris(urls, settings) == urls[1:]
    settings.env = "test"
    assert registry.browser_uris(urls, settings) == urls
    req = Request(
        {
            "type": "http",
            "client": ("192.0.2.2", 5050),
            "headers": [(b"x-forwarded-for", b"192.0.2.1")],
        }
    )
    assert client_ip(req) == "192.0.2.2"


def test_migrate_preserves_encoded_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = deployment()
    settings.database_direct_url = "postgresql+asyncpg://app:p%40ss%25%2F@db/core"

    def inspect(config: Config, target: str) -> None:
        assert target == "head"
        assert config.get_main_option("sqlalchemy.url") == settings.database_direct_url

    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(command, "upgrade", inspect)
    assert cli.main(["migrate"]) == 0


def test_employer_client_cannot_add_profile_publishing_without_a_new_decision() -> None:
    products = registry.load_dir(DEPLOY / "products", {})
    settings = deployment()
    client = next(c for m in products for c in m.oidc_clients if c.client_id == "kadr-web")
    client.scopes.append("core.network_profile:write")
    assert approved_access.unapproved(products, settings) == ["kadr-web=core.network_profile:write"]
