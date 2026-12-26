import hashlib
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from resana_core.settings import Settings


def test_production_settings_refuse_unsafe_values() -> None:
    strong = "a-synthetic-key-of-more-than-32-characters"
    with pytest.raises(ValidationError, match="at least 32"):
        Settings(env="production", secret_key=SecretStr("short"), _env_file=None)
    with pytest.raises(ValidationError, match="SECURE_COOKIES"):
        Settings(env="production", secret_key=SecretStr(strong), _env_file=None)
    with pytest.raises(ValidationError, match="SMTP_HOST"):
        Settings(
            env="production", secret_key=SecretStr(strong), secure_cookies=True, _env_file=None
        )
    with pytest.raises(ValidationError, match="CLAMD_HOST"):
        Settings(
            env="production",
            secret_key=SecretStr(strong),
            secure_cookies=True,
            smtp_host="smtp.example.com",
            require_malware_scan=True,
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="must be set"):
        Settings(env="dev", secret_key=SecretStr(""), _env_file=None)
    ok = Settings(
        env="production",
        secret_key=SecretStr(strong),
        secure_cookies=True,
        smtp_host="smtp.example.com",
        public_url="https://core.example.org",
        issuer="https://core.example.org",
        database_url="postgresql://core:synthetic-password@db/core",
        _env_file=None,
    )
    assert ok.is_dev is False
    assert Settings(env="test", secret_key=SecretStr(strong), _env_file=None).is_dev is True


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ({"database_url": "postgresql://core:core@db/core"}, "CORE_DATABASE_URL"),
        ({"database_direct_url": "postgresql://core:Postgres@db/core"}, "CORE_DATABASE_DIRECT_URL"),
        ({"s3_secret_key": SecretStr("minioadmin")}, "CORE_S3_SECRET_KEY"),
        ({"secret_key": SecretStr("k" * 48)}, "CORE_SECRET_KEY"),
        ({"smtp_password": SecretStr("changeme")}, "CORE_SMTP_PASSWORD"),
        (
            {"realtime": {"livekit_api_secret": "secret"}},
            "CORE_REALTIME (livekit_api_secret)",
        ),
        ({"issuer": "http://core.example.org"}, "CORE_ISSUER"),
        ({"public_url": "https://localhost"}, "CORE_PUBLIC_URL"),
        ({"log_level": "debug"}, "CORE_LOG_LEVEL"),
        ({"sms_provider": "smtp"}, "CORE_SMS_PROVIDER"),
        (
            {"clients": [{"id": "app", "name": "App", "kind": "web", "secret": "app-dev-secret"}]},
            "CORE_CLIENTS (app)",
        ),
    ],
)
def test_production_refuses_development_values_by_name(changed: dict[str, Any], named: str) -> None:
    safe: dict[str, Any] = {
        "env": "production",
        "secret_key": SecretStr("a-synthetic-key-of-more-than-32-characters"),
        "secure_cookies": True,
        "smtp_host": "smtp.example.com",
        "public_url": "https://core.example.org",
        "issuer": "https://core.example.org",
        "database_url": "postgresql://core:synthetic-password@db/core",
    }
    Settings(_env_file=None, **safe)
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, **safe | changed)
    said = str(caught.value)
    assert f"refused here: {named}" in said
    for value in ("core:core", "Postgres@", "minioadmin", "kkkk", "app-dev-secret"):
        assert value not in said


def test_production_refuses_the_key_of_a_test_installation(monkeypatch: pytest.MonkeyPatch) -> None:
    key = "another-synthetic-key-with-many-different-characters-0123456789"
    known = frozenset({hashlib.sha256(key.encode()).hexdigest()})
    monkeypatch.setattr("resana_core.settings.TEST_KEYS", known)
    safe: dict[str, Any] = {
        "secret_key": SecretStr(key),
        "secure_cookies": True,
        "smtp_host": "smtp.example.com",
        "public_url": "https://core.example.org",
        "issuer": "https://core.example.org",
        "database_url": "postgresql://core:synthetic-password@db/core",
    }
    for env in ("staging", "production"):
        with pytest.raises(ValidationError, match="refused here: CORE_SECRET_KEY") as caught:
            Settings(_env_file=None, env=env, **safe)
        assert key not in str(caught.value)
    Settings(_env_file=None, env="dev", **safe)


def test_plain_postgres_uris_are_used_with_asyncpg_and_sessions_go_direct() -> None:
    settings = Settings(
        env="test",
        secret_key=SecretStr("s" * 40),
        database_url="postgresql://core:pw@core-pooler-rw:5432/core",
        database_direct_url="postgres://core:pw@core-pg-rw.prod:5432/core",
        _env_file=None,
    )
    assert settings.database_url == "postgresql+asyncpg://core:pw@core-pooler-rw:5432/core"
    assert settings.database_direct_url == "postgresql+asyncpg://core:pw@core-pg-rw.prod:5432/core"
    assert settings.session_dsn == "postgresql://core:pw@core-pg-rw.prod:5432/core"
    pooled_only = Settings(
        env="test",
        secret_key=SecretStr("s" * 40),
        database_url="postgresql+asyncpg://core:pw@db:5432/core",
        _env_file=None,
    )
    assert pooled_only.session_dsn == "postgresql://core:pw@db:5432/core"


def test_bot_api_urls_take_a_relay_under_the_new_and_the_old_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = Settings(_env_file=None)
    assert default.telegram_api_url == "https://api.telegram.org"
    assert default.bale_api_url == "https://tapi.bale.ai"
    monkeypatch.setenv("CORE_TELEGRAM_API_URL", "https://relay.example.ir/telegram")
    monkeypatch.setenv("CORE_BALE_API_BASE", "http://bale-bot-api:8081")
    named = Settings(_env_file=None)
    assert named.telegram_api_url == "https://relay.example.ir/telegram"
    assert named.bale_api_url == "http://bale-bot-api:8081"
    monkeypatch.delenv("CORE_TELEGRAM_API_URL")
    monkeypatch.setenv("CORE_TELEGRAM_API_BASE", "http://telegram-bot-api:8081")
    assert Settings(_env_file=None).telegram_api_url == "http://telegram-bot-api:8081"
    given = Settings(telegram_api_url="http://127.0.0.1:8081", _env_file=None)
    assert given.telegram_api_url == "http://127.0.0.1:8081"


@pytest.mark.parametrize("mode", ["direct", "environment", "custom"])
@pytest.mark.parametrize("environment", ["production", "staging"])
def test_disclosed_model_credentials_are_test_only(
    monkeypatch: pytest.MonkeyPatch, mode: str, environment: str
) -> None:
    # This is a synthetic value, independent of any provider or user.
    key = "synthetic-previously-disclosed-openrouter-test-value"
    known = frozenset({hashlib.sha256(key.encode()).hexdigest()})
    monkeypatch.setattr("resana_core.settings.DISCLOSED_MODEL_KEYS", known, raising=False)
    options: dict[str, Any] = {
        "secret_key": SecretStr("Example-private-fixture-different-characters-36"),
        "secure_cookies": True,
        "smtp_host": "smtp.example.com",
        "public_url": "https://core.example.org",
        "issuer": "https://core.example.org",
        "database_url": "postgresql://core:synthetic-password@db/core",
    }
    monkeypatch.delenv("CORE_AI_OPENROUTER_API_KEY", raising=False)
    name = "OPENROUTER_API_KEY" if mode != "custom" else "EXAMPLE_MODEL_ENV"
    options["ai_openrouter_api_key_env"] = name
    if mode == "direct":
        options["ai_openrouter_api_key"] = SecretStr(key)
        monkeypatch.setenv(name, "other-synthetic-value")
    else:
        monkeypatch.setenv(name, f" {key}\n")
    assert Settings(env="test", _env_file=None, **options).openrouter_key().strip() == key
    with pytest.raises(ValidationError) as caught:
        Settings(env=environment, _env_file=None, **options)
    assert "OPENROUTER_API_KEY" in str(caught.value)
    assert key not in str(caught.value)
    options["ai_openrouter_api_key"] = SecretStr("synthetic-replacement")
    assert (
        Settings(env=environment, _env_file=None, **options).openrouter_key()
        == "synthetic-replacement"
    )
