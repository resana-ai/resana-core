"""Read-only staging check. Fail if a page has become a sign-in redirect or a generic error."""

import os

import httpx

CHECKS = (
    ("/readyz", '"status":"ok"'),
    ("/.well-known/openid-configuration", '"authorization_endpoint"'),
    ("/products?lang=fa", 'dir="rtl"'),
    ("/products?lang=en", 'data-scene="kadr"'),
    ("/guide", 'data-guide="vaght'),
    ("/products/pazira", 'class="guide-article"'),
    ("/jobs", 'role="search"'),
    ("/discover", "source=jobvision"),
    ("/signup", 'name="csrf"'),
    ("/static/hire.css", ".studio"),
    ("/static/section-art.css", ".art-key"),
    ("/static/iso.js", "data-iso"),
    ("/static/section-art.js", "art-zoom"),
    ("/products/sohbat?lang=fa", 'data-device="meeting"'),
    ("/products/shafaf?lang=en", 'data-device="billing"'),
    ("/static/reference/index.html", "reference.js"),
    ("/static/reference/core.js", "ResanaReference"),
    ("/static/reference/tavan.js", "list_assessments"),
    ("/copilot?lang=fa", 'id="cp-brief"'),
    ("/static/copilot.js", "cp-mode"),
    ("/static/studio-team.js", "cp-evidence"),
    ("/static/studio.css", "#cp-canvas"),
    ("/static/destinations.js", "adapter-filter"),
    ("/static/reference/niroo.js", "get_hire_summary"),
)
with httpx.Client(
    base_url=os.getenv("PROBE_URL", "http://127.0.0.1:8080"), timeout=3, trust_env=False
) as client:
    for url, mark in CHECKS:
        response = client.get(url)
        response.raise_for_status()
        if mark not in response.text:
            raise RuntimeError(f"Missing expected content at {url}")
print(f"Core ready, {len(CHECKS)} HTTP checks passed")
