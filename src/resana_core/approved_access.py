"""Production decisions for specific clients and specific assistant permissions.

The owner promoted the December 23–24 test grants on December 29, 2026. The
separate Vitrin, Jooya, Tik and Vaght decisions are recorded in the same list.
Keep exact names here. A new client ID or assistant-only scope needs a new review.
Approval never installs a product, adds an OAuth scope or acts for a person.
"""

from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Final

from resana_core.scopes import ASSISTANT_PAGES
from resana_core.settings import Settings

if TYPE_CHECKING:
    from resana_core.registry import ProductManifest

ASSISTANT: Final = "assistant"

_ASSISTANT = """
masir.org:read masir.resources:write masir.settings:write
separ.cases:write separ.consultations:write
tajrobe.sessions:read tajrobe.sessions:write tajrobe.reviews:write tajrobe.safety:write
tajrobe.mentor:read tajrobe.mentor:write
vaght.event_types:write vaght.schedules:read vaght.schedules:write
tik.requests:read tik.checks:write
shafaf.contributions:read shafaf.employer:read shafaf.employer:write
tavan.badges:write tavan.items:write tavan.org:admin
vitrin.facts:read vitrin.facts:write vitrin.imports:write
jooya.applications:write jooya.settings:read jooya.settings:write
"""
_ASKS = "core.ai:use core.agents:write"
_ASKS_AND_APPROVES = f"{_ASKS} core.approvals:write"
_CLIENTS = {
    "resana-copilot": (
        "core.me:write core.notifications:read core.calendar:read core.calendar:write "
        "core.orgs:read core.orgs:write core.connections:read"
    ),
    "moaref": "core.ai:use",
    "fori": _ASKS,
    "pazira": _ASKS,
    "tik-web": _ASKS_AND_APPROVES,
    "vaght-web": _ASKS_AND_APPROVES,
    "shafaf-web": _ASKS_AND_APPROVES,
    "sohbat-web": _ASKS_AND_APPROVES,
    "tavan-web": _ASKS_AND_APPROVES,
    "jaryan-web": f"{_ASKS_AND_APPROVES} core.jobs:read",
    "jooya-web": f"{_ASKS_AND_APPROVES} core.apply:write",
    "masir-web": _ASKS_AND_APPROVES,
    "separ-web": _ASKS_AND_APPROVES,
    "tajrobe-web": _ASKS_AND_APPROVES,
    "vitrin-web": _ASKS_AND_APPROVES,
    "fori-bot": "platform core.connectors:use",
    "jaryan-api": "core.files:write core.approvals:write",
    "jooya-api": "core.grants:write core.handoffs:read",
    "kadr": "core.hires:write",
    "niroo-api": "core.hires:write",
    "masir-api": "core.grants:write core.approvals:write",
    "separ-api": "core.messages:write",
}
PRODUCTION_APPROVED: Final = frozenset(
    {f"{ASSISTANT}={scope}" for scope in _ASSISTANT.split()}
    | {f"{client}={scope}" for client, names in _CLIENTS.items() for scope in names.split()}
)

# Future experimental client entries remain subject to the same startup guard.
TEST_ONLY: Final[frozenset[str]] = frozenset()


def unapproved(manifests: Iterable[ProductManifest], settings: Settings) -> list[str]:
    """The entries these files and settings would grant without the owner's yes for production."""
    asked: set[str] = set()
    for manifest in manifests:
        for spec in manifest.scope_specs():
            key = f"{ASSISTANT}={spec.name}"
            if spec.agent and (not spec.outside or key in TEST_ONLY):
                asked.add(key)
            if spec.agent and spec.outside and key in PRODUCTION_APPROVED:
                # The assistant approval does not extend to external MCP clients.
                asked.add(f"outside={spec.name}")
        # Account editing does not imply the right to publish a network profile.
        for client in manifest.oidc_clients:
            if any(fnmatchcase("core.network_profile:write", p) for p in client.scopes):
                asked.add(f"{client.client_id}=core.network_profile:write")
        asked |= {
            f"{c.client_id}={scope}" for c in manifest.oidc_clients for scope in c.scopes
        } & TEST_ONLY
    if settings.copilot_enabled:
        asked |= {f"{settings.copilot_client_id}={scope}" for scope in ASSISTANT_PAGES}
    return sorted(asked - PRODUCTION_APPROVED - set(settings.approved_access))
