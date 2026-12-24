"""Write .env.example: every variable Core reads, without values.

    uv run python scripts/env_example.py

tests/unit/test_env_example.py compares the file with this output, so a new setting shows up there.
"""

import re
from pathlib import Path

from pydantic import AliasChoices

from resana_core import registry
from resana_core.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
NEEDED = (
    "env", "secret_key", "public_url", "issuer", "secure_cookies", "database_url", "redis_url",
    "kafka_bootstrap", "smtp_host", "mail_from", "metrics_token", "allow_dynamic_registration",
    "clamd_host", "require_malware_scan",
)  # fmt: skip
OUTSIDE = ("OPENROUTER_API_KEY", "FORWARDED_ALLOW_IPS", "SSL_CERT_FILE")


def names(field: str) -> list[str]:
    alias = Settings.model_fields[field].validation_alias
    if isinstance(alias, AliasChoices):
        found = [str(a) for a in alias.choices]
        return [n for n in found if n.isupper()] or [f"CORE_{field.upper()}"]
    return [alias if isinstance(alias, str) else f"CORE_{field.upper()}"]


def product_names() -> list[str]:
    found: set[str] = set()
    for path in sorted((ROOT / "deploy" / "products").glob("*.yaml")):
        found |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", path.read_text(encoding="utf-8")))
        found |= {
            c.secret_variable()
            for c in registry.load_file(path, {}).oidc_clients
            if c.type == "confidential"
        }
    return sorted(found)


def text() -> str:
    rest = sorted(f for f in Settings.model_fields if f not in NEEDED)
    out = [
        "# Every variable Resana Core reads. Written by scripts/env_example.py; do not edit by hand.",
        "# README.md (Configuration) explains them. Keep real values in the secret store, never here.",
        "",
        "# Needed in production",
        *(f"{n}=" for f in NEEDED for n in names(f)),
        "",
        "# Read by other names, or by the web server itself",
        *(f"{n}=" for n in OUTSIDE),
        "",
        "# Optional: an unset one keeps its default (src/resana_core/settings.py, ai/config.py).",
        "# A nested setting may also be written as CORE_NAME__FIELD.",
        *(f"# {n}=" for f in rest for n in names(f)),
        "",
        "# Products: their addresses, and the secret each one signs in with",
        *(f"# {n}=" for n in product_names()),
    ]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    (ROOT / ".env.example").write_text(text(), encoding="utf-8")
