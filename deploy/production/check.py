"""Internal Coolify health check. Test the production visibility boundary as well as readiness."""

import os

import httpx

closed = os.getenv("CORE_DIRECTORY_ONLY", "true").lower() in {"1", "true", "yes", "on"}
checks = {
    "/readyz": '"status":"ok"',
    "/.well-known/openid-configuration": os.environ["CORE_ISSUER"],
    "/.well-known/jwks.json": '"keys"',
    "/products?lang=fa": 'dir="rtl"',
    "/guide?lang=en": 'data-guide="vaght',
    "/static/reference/index.html": "reference.js",
    "/static/section-art.js": "art-zoom",
}
PRODUCTS = (
    "kadr",
    "niroo",
    "fori",
    "ahanroba",
    "moaref",
    "pazira",
    "vaght",
    "tavan",
    "sohbat",
    "tik",
    "shafaf",
    "jaryan",
    "vitrin",
    "separ",
    "jooya",
    "masir",
    "tajrobe",
)
for product in PRODUCTS:
    checks[f"/products/{product}"] = 'class="guide-article"'
with httpx.Client(
    base_url=os.environ.get("PROBE_URL", "http://127.0.0.1:8080"), timeout=5, trust_env=False
) as client:
    for path, expected in checks.items():
        response = client.get(path)
        response.raise_for_status()
        if expected not in response.text:
            raise RuntimeError(f"Missing page content at {path}")
    signup = client.get("/signup")
    if closed:
        if signup.status_code != 503 or signup.json().get("error") != "directory_only":
            raise RuntimeError("Account access is open during directory mode")
    elif signup.status_code != 200 or 'name="csrf"' not in signup.text:
        raise RuntimeError("Registration form unavailable")
print(f"{len(checks) + 1} production checks passed. Directory only: {closed}")
