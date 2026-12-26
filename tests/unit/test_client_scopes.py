"""What every product client may ask Core for, spelled out: a manifest that gives one more fails here.

The user approved the last additions on 23 December 2026. A new scope needs a new decision first;
only then does its line change below.
"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import yaml

from resana_core import registry

PRODUCTS = Path(__file__).resolve().parents[2] / "deploy" / "products"
APPROVED = {
    "ahanroba-agent": "core.agents:write core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.connections:read core.documents:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.outreach:write core.products:write core.talent:read platform",
    "ahanroba-api": "core.agents:write core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:read core.billing:write core.connections:read core.documents:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.outreach:write core.people:read core.products:write core.talent:read platform",
    "ahanroba-import": "core.agents:write core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.connections:read core.documents:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.outreach:write core.products:write core.talent:read platform",
    "ahanroba-search": "core.agents:write core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.connections:read core.documents:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.outreach:write core.products:write core.talent:read platform",
    "ahanroba-web": "core.admin core.agents:write core.ai:use core.approvals:write core.authz:read core.billing:read core.connections:read core.documents:use core.files:write core.me:read core.notifications:read core.orgs:write core.products:read",
    "fori": "core.admin core.agents:write core.ai:use core.approvals:write core.me:write core.notifications:read core.orgs:write",
    "fori-api": "core.ai:use core.ai:write core.applications:read core.approvals:read core.authz:write core.billing:write core.connections:read core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.hires:write core.jobs:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.webhooks:write platform",
    "fori-bot": "core.connectors:use platform",
    "jaryan-api": "core.ai:use core.applications:read core.approvals:write core.audit:write core.authz:read core.billing:write core.dsr:write core.files:write core.grants:read core.jobs:read core.messages:write core.notifications:write core.orgs:read core.people:read core.reference:read platform",
    "jaryan-web": "core.agents:write core.ai:use core.approvals:write core.jobs:read core.me:read",
    "jooya-api": "core.ai:use core.applications:write core.approvals:write core.audit:write core.authz:read core.billing:write core.dsr:write core.files:write core.grants:write core.handoffs:read core.jobs:read core.notifications:write core.orgs:read core.people:read core.reference:read platform",
    "jooya-web": "core.agents:write core.ai:use core.apply:write core.approvals:write core.me:read",
    "kadr": "core.ai:use core.ai:write core.applications:write core.approvals:write core.audit:write core.authz:write core.billing:write core.connections:read core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.handoffs:read core.hires:write core.jobs:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:write core.reference:read core.webhooks:write platform",
    "kadr-intake": "core.ai:use core.applications:write core.approvals:write core.audit:write core.authz:write core.billing:write core.connections:read core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.handoffs:read core.jobs:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:write core.reference:read core.webhooks:write platform",
    "kadr-publisher": "core.ai:use core.applications:write core.approvals:write core.audit:write core.authz:write core.billing:write core.connections:read core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.handoffs:read core.jobs:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:write core.reference:read core.webhooks:write platform",
    "kadr-screening": "core.ai:use core.applications:write core.approvals:write core.audit:write core.authz:write core.billing:write core.connections:read core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.handoffs:read core.jobs:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:write core.reference:read core.webhooks:write platform",
    "kadr-web": "core.admin core.agents:write core.ai:use core.approvals:write core.audit:read core.authz:read core.billing:read core.calendar:write core.connections:write core.documents:use core.files:write core.handoffs:write core.jobs:read core.me:write core.notifications:read core.orgs:write core.people:read core.products:read core.reference:read core.sandboxes:write core.webhooks:write",
    "masir-api": "core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.dsr:write core.grants:write core.jobs:read core.messages:write core.notifications:write core.orgs:read core.people:read core.reference:read platform",
    "masir-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
    "moaref": "core.admin core.agents:write core.ai:use core.approvals:write core.connections:write core.me:write core.notifications:read core.orgs:write",
    "moaref-api": "core.agents:write core.ai:use core.ai:write core.applications:write core.approvals:write core.authz:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.jobs:read core.messages:read core.notifications:write core.orgs:read core.otp:write core.people:read core.webhooks:write platform",
    "niroo-agent": "core.agents:write core.ai:use core.ai:write core.approvals:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.jobs:read core.messages:write core.otp:write core.products:write core.reference:read core.sandboxes:write platform",
    "niroo-api": "core.agents:write core.ai:use core.ai:write core.approvals:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.hires:write core.jobs:read core.messages:write core.otp:write core.products:write core.reference:read core.sandboxes:write platform",
    "niroo-chat": "core.agents:write core.ai:use core.ai:write core.approvals:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.jobs:read core.messages:write core.otp:write core.products:write core.reference:read core.sandboxes:write platform",
    "niroo-sourcing": "core.agents:write core.ai:use core.ai:write core.approvals:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.jobs:read core.messages:write core.otp:write core.products:write core.reference:read core.sandboxes:write platform",
    "niroo-web": "core.admin core.agents:write core.ai:use core.approvals:write core.billing:read core.documents:use core.files:write core.jobs:read core.me:read core.notifications:read core.orgs:write core.products:read core.reference:read core.sandboxes:write",
    "pazira": "core.admin core.agents:write core.ai:use core.approvals:write core.me:write core.notifications:read core.orgs:write",
    "pazira-api": "core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:write core.billing:write core.connectors:use core.documents:use core.dsr:write core.files:write core.grants:write core.handoffs:write core.hires:read core.notifications:write core.orgs:read core.otp:write core.people:read core.products:read core.reference:read core.webhooks:write platform",
    "pazira-portal": "core.me:write",
    "separ-api": "core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.documents:use core.dsr:write core.files:write core.grants:write core.messages:write core.notifications:write core.orgs:read core.people:read core.reference:read platform",
    "separ-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
    "shafaf": "core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:read core.billing:write core.documents:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.reference:read platform",
    "shafaf-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
    "sohbat-api": "core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:read core.billing:write core.documents:use core.dsr:write core.files:write core.grants:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:read platform",
    "sohbat-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
    "tajrobe-api": "core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.dsr:write core.files:write core.grants:write core.messages:write core.notifications:write core.orgs:read core.people:read core.reference:read platform",
    "tajrobe-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
    "tavan-api": "core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:read core.billing:write core.dsr:write core.files:write core.grants:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.talent:read core.webhooks:write platform",
    "tavan-player": "",
    "tavan-web": "core.agents:write core.ai:use core.approvals:write core.me:read core.notifications:read core.orgs:read",
    "tik": "core.ai:use core.ai:write core.approvals:write core.audit:write core.authz:write core.billing:write core.documents:use core.dsr:write core.files:write core.grants:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.reference:read core.webhooks:write platform",
    "tik-portal": "core.me:read",
    "tik-web": "core.admin core.agents:write core.ai:use core.approvals:write core.me:read core.notifications:read core.orgs:read",
    "vaght-api": "core.approvals:write core.audit:write core.authz:read core.billing:read core.connectors:use core.dsr:write core.files:write core.messages:write core.notifications:write core.orgs:read core.otp:write core.people:read core.products:read platform",
    "vaght-web": "core.admin core.agents:write core.ai:use core.approvals:write core.connections:write core.me:write core.notifications:read core.orgs:write",
    "vitrin-api": "core.ai:use core.approvals:write core.audit:write core.authz:read core.billing:write core.documents:use core.dsr:write core.files:write core.grants:read core.handoffs:write core.notifications:write core.orgs:read core.people:read core.products:read core.reference:read platform",
    "vitrin-web": "core.agents:write core.ai:use core.approvals:write core.me:read",
}  # fmt: skip


def test_no_client_has_a_core_scope_nobody_approved() -> None:
    found = {}
    for path in PRODUCTS.glob("*.yaml"):
        for client in yaml.safe_load(path.read_text(encoding="utf-8"))["oidc_clients"]:
            names = sorted(s for s in client["scopes"] if s == "platform" or s.startswith("core."))
            assert not [s for s in names if "*" in s], client["client_id"]
            assert client["client_id"] not in found
            found[client["client_id"]] = " ".join(names)
    assert found == APPROVED


def test_the_exam_player_and_the_portals_get_no_ai() -> None:
    for client in ("tavan-player", "tik-portal", "pazira-portal"):
        assert not {"core.ai:use", "core.agents:write", "core.approvals:write"} & set(
            APPROVED[client].split()
        )


def test_a_scope_kept_for_our_assistant_is_never_offered_to_outside_apps() -> None:
    product = SimpleNamespace(
        scopes=[
            {"name": "x.read", "outside": "true"},
            {"name": "x.write", "outside": "false"},
            {"name": "x.old"},
        ],
        agent_scopes=["x.read", "x.write", "x.old"],
    )
    assert registry.outside_scopes(cast("Any", product)) == ["x.read", "x.old"]
