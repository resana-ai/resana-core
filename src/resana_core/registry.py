"""Product registry: the manifests of the products Core serves.

A product is registered by a manifest (``deploy/products/<id>.yaml`` in Core, ``deploy/resana/
product.yaml`` in the product's own repository): OIDC clients, scopes, the event types it publishes
and consumes, its MCP endpoint and the class of each MCP tool. Core loads every manifest from
``CORE_PRODUCT_MANIFESTS`` at start-up and a product may refresh its own entry with
``PUT /platform/v1/products/{id}``. The registry is the source of truth for the launcher, the event
router, the OAuth client table and the MCP gateway.
"""

import fnmatch
import hashlib
import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import structlog
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.crypto import token_hash
from resana_core.kit.events import topic_for
from resana_core.models import OAuthClient, Plan, Product
from resana_core.scopes import CORE_SCOPES, STAFF_ONLY
from resana_core.settings import Settings

log = structlog.get_logger(__name__)

APP_ROOT = Path(__file__).resolve().parent.parent.parent
PRODUCT_ID = re.compile(r"^[a-z][a-z0-9_]{1,38}$")
_VAR = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")

ToolClass = Literal["read", "write", "outward", "critical"]
GRANT_TYPES = frozenset({"authorization_code", "refresh_token", "client_credentials"})
BASE_SCOPES = frozenset({"openid", "profile", "email", "offline_access", "platform"})


class ManifestError(ValueError):
    pass


class Localized(BaseModel):
    model_config = ConfigDict(extra="forbid")

    en: str
    fa: str


class ScopeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: Localized | None = None
    staff_only: bool = False
    agent: bool = False  # Resana's own assistant may use it for a person, through Core's gateway
    # with ``agent``: an outside MCP app may also ask the person for it on the consent page
    outside: bool = True
    # Products whose service clients may get this scope with client_credentials, in a token whose
    # audience is this product (cross-product calls, e.g. Fori -> kadr.transfers:write). The
    # calling client must also list the scope in its own manifest `scopes`.
    accepts_from: list[str] = Field(default_factory=list)


class OidcClientSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{1,79}$")
    name: str | None = None
    type: Literal["public", "confidential"] = "confidential"
    grant_types: list[str] = Field(default_factory=lambda: ["authorization_code", "refresh_token"])
    redirect_uris: list[str] = Field(default_factory=list)
    post_logout_redirect_uris: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)
    audience: list[str] = Field(default_factory=list)
    secret_env: str | None = None
    dev_secret: str | None = Field(
        default=None, description="secret used in dev, test and e2e when secret_env is unset"
    )
    first_party: bool = True
    actor: Literal["service", "agent"] = "service"

    @field_validator("grant_types")
    @classmethod
    def _grants(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - GRANT_TYPES)
        if unknown:
            raise ValueError(f"unsupported grant types {unknown}")
        return value

    @field_validator("scopes")
    @classmethod
    def _core_scopes(cls, value: list[str]) -> list[str]:
        # Core's scopes are listed one by one, by a name Core knows (resana_core.scopes)
        unknown = sorted(s for s in value if s.startswith("core.") and s not in CORE_SCOPES)
        if unknown:
            raise ValueError(f"unknown core scopes {unknown}")
        return value

    @model_validator(mode="after")
    def _shape(self) -> OidcClientSpec:
        if self.type == "public" and "client_credentials" in self.grant_types:
            raise ValueError("a public client cannot use client_credentials")
        if "authorization_code" in self.grant_types and not self.redirect_uris:
            raise ValueError(f"client {self.client_id} needs redirect_uris")
        return self

    @property
    def kind(self) -> str:
        if self.type == "public":
            return "public"
        if "authorization_code" in self.grant_types:
            return "web"
        return "service"

    def secret_variable(self) -> str:
        return self.secret_env or "CORE_CLIENT_SECRET_" + re.sub(
            r"[^A-Z0-9]", "_", self.client_id.upper()
        )


class McpSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    audience: str | None = None
    transport: Literal["streamable-http"] = "streamable-http"


class MessengerSpec(BaseModel):
    """Where Core posts the updates of Telegram and Bale bots the product connects (see
    :mod:`resana_core.services.bot_updates`), signed with a Core JWT whose ``aud`` is the
    product."""

    model_config = ConfigDict(extra="forbid")

    hook_url: str

    @model_validator(mode="after")
    def _absolute(self) -> MessengerSpec:
        if not self.hook_url.startswith(("https://", "http://")):
            raise ValueError("messenger.hook_url must be an absolute http(s) URL")
        return self


class EventsSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    publishes: list[str] = Field(default_factory=list)
    consumes: list[str] = Field(default_factory=list)
    public_data: list[str] = Field(
        default_factory=list,
        description="published types whose data may carry personal fields (public adverts)",
    )


class NotificationTemplate(BaseModel):
    """Copy for ``POST /notifications`` with ``template``; ``{{ name }}`` reads the call's data."""

    model_config = ConfigDict(extra="forbid")

    kind: str | None = None
    title: Localized | None = None
    body: Localized | None = None
    link: str | None = None


class DocumentTemplate(BaseModel):
    """A sandboxed, autoescaped Jinja HTML template for ``POST /documents/render``."""

    model_config = ConfigDict(extra="forbid")

    title: Localized | None = None
    html: str


def _whole_number(value: object, *, bits: int = 64) -> bool:
    """Retain legacy decimal strings without rounding a rate or treating true as 1."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        value = int(value)
    return type(value) is int and 0 <= value < 2 ** (bits - 1)


def validate_plan(plan: dict[str, Any]) -> None:
    for field_name in ("default", "public"):
        if field_name in plan and not isinstance(plan[field_name], bool):
            raise ValueError(f"plan {field_name} must be a boolean")
    for price in ("price_month_irr", "price_year_irr", "price_once_irr"):
        if price in plan and not _whole_number(plan[price]):
            raise ValueError(f"plan {price} must be a nonnegative whole rial amount")
    if "min_seats" in plan and (
        not _whole_number(plan["min_seats"], bits=32) or int(plan["min_seats"]) < 1
    ):
        raise ValueError("min_seats must be a positive integer")
    if "checkout_item" in plan:
        item = plan["checkout_item"]
        if not isinstance(item, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", item):
            raise ValueError("invalid checkout item")
        one_off = int(plan.get("price_once_irr", 0))
        monthly = int(plan.get("price_month_irr", 0))
        if (
            bool(one_off) == bool(monthly)
            or plan.get("min_seats")
            or plan.get("default")
            or int(plan.get("price_year_irr", 0))
        ):
            raise ValueError("an item requires exactly one fixed purchase or monthly price")
    elif int(plan.get("price_once_irr", 0)):
        raise ValueError("one-off prices require an item")
    if "position" in plan and not _whole_number(plan["position"], bits=32):
        raise ValueError("plan position must be a nonnegative integer")
    limits = plan.get("limits", {})
    if not isinstance(limits, dict) or any(
        not isinstance(name, str)
        or not name.strip()
        or (amount is not None and not _whole_number(amount))
        for name, amount in limits.items()
    ):
        raise ValueError("plan limits must map names to nonnegative integers or null")
    features = plan.get("features", [])
    if not isinstance(features, list) or any(
        not isinstance(name, str) or not name.strip() for name in features
    ):
        raise ValueError("plan features must be a list of names")


class ProductManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: Localized
    summary: Localized | None = None
    public_url: str | None = None
    api_url: str | None = None
    mcp: McpSpec | None = None
    messenger: MessengerSpec | None = None
    oidc_clients: list[OidcClientSpec] = Field(default_factory=list)
    scopes: list[str | ScopeSpec] = Field(default_factory=list)
    agent_scopes: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    events: EventsSpec = Field(default_factory=EventsSpec)
    webhook_events: list[str] | None = None
    tools: dict[str, ToolClass] = Field(default_factory=dict)
    agents: list[dict[str, Any]] = Field(default_factory=list)
    status_map: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, dict[str, Any]] = Field(default_factory=dict)
    plans: list[dict[str, Any]] = Field(default_factory=list)
    unlimited_limit: int | None = Field(
        default=None,
        description="how GET /entitlements writes a count without a cap (null, or e.g. -1)",
    )
    handoff_url: str | None = Field(
        default=None,
        description="where a hand-off lands, e.g. {public_url}/import/{id} (also {purpose})",
    )
    notifications: dict[str, NotificationTemplate] = Field(default_factory=dict)
    documents: dict[str, DocumentTemplate] = Field(default_factory=dict)
    dsr: bool = True

    @model_validator(mode="after")
    def _namespaced(self) -> ProductManifest:
        if not PRODUCT_ID.match(self.id) or self.id == "core":
            raise ValueError(f"product id {self.id!r} is not allowed")
        prefix = f"{self.id}."
        for scope in self.scope_specs():
            if not scope.name.startswith(prefix):
                raise ValueError(f"scope {scope.name} must start with {prefix}")
            for source in scope.accepts_from:
                if not PRODUCT_ID.match(source) or source == self.id:
                    raise ValueError(f"scope {scope.name}: accepts_from names another product")
        names = {s.name for s in self.scope_specs()}
        unknown = sorted(set(self.agent_scopes) - names)
        if unknown:
            raise ValueError(f"agent_scopes {unknown} are not declared scopes")
        for event_type in self.events.publishes:
            if not event_type.startswith(prefix):
                raise ValueError(f"published event {event_type} must start with {prefix}")
            topic_for(event_type)
        plan_ids: set[str] = set()
        for plan in self.plans:
            plan_id = str(plan.get("id", ""))
            if not plan_id.startswith(f"{self.id}-"):
                raise ValueError(f"plan ids must start with {self.id}-")
            if plan_id in plan_ids:
                raise ValueError("plan ids must be unique")
            plan_ids.add(plan_id)
            validate_plan(plan)
        items = [p["checkout_item"] for p in self.plans if "checkout_item" in p]
        if len(items) != len(set(items)):
            raise ValueError("checkout items must be unique within each product")
        if sum(1 for plan in self.plans if plan.get("default")) > 1:
            raise ValueError("a product may declare at most one default plan")
        ids = [c.client_id for c in self.oidc_clients]
        if len(ids) != len(set(ids)):
            raise ValueError("client ids must be unique")
        return self

    def scope_specs(self) -> list[ScopeSpec]:
        out = []
        for item in self.scopes:
            spec = ScopeSpec(name=item) if isinstance(item, str) else item
            if spec.name in self.agent_scopes:
                spec = spec.model_copy(update={"agent": True})
            out.append(spec)
        return out

    def scope_names(self) -> list[str]:
        return [s.name for s in self.scope_specs()]

    def published_webhook_events(self) -> list[str]:
        if self.webhook_events is not None:
            return list(self.webhook_events)
        return list(self.events.publishes)

    def topics(self) -> list[str]:
        return sorted({topic_for(t) for t in self.events.publishes})

    def digest(self) -> str:
        raw = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()


def expand(text: str, env: dict[str, str] | None = None) -> str:
    """Expand ``${VAR}`` and ``${VAR:-default}``; an unset variable without default is an error."""
    source = os.environ if env is None else env
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name, default = match.group(1), match.group(2)
        value = source.get(name)
        if value:
            return value
        if default is not None:
            return default
        missing.append(name)
        return ""

    out = _VAR.sub(replace, text)
    if missing:
        raise ManifestError(f"unset variables: {', '.join(sorted(set(missing)))}")
    return out


def parse_manifest(raw: dict[str, Any]) -> ProductManifest:
    try:
        return ProductManifest.model_validate(raw)
    except ValidationError as exc:
        raise ManifestError(f"invalid product manifest: {exc}") from exc


def load_file(path: Path, env: dict[str, str] | None = None) -> ProductManifest:
    data = yaml.safe_load(expand(path.read_text(encoding="utf-8"), env))
    if not isinstance(data, dict):
        raise ManifestError(f"{path.name} must contain a mapping")
    manifest = parse_manifest(data)
    if path.stem not in (manifest.id, "product"):
        raise ManifestError(f"{path.name} declares product {manifest.id}")
    return manifest


def over_grants(manifest: ProductManifest) -> list[str]:
    """Core scopes a manifest's clients list that no call of theirs can use: a read beside the
    write that includes it, a staff-only scope on a service client, and a person's own scopes
    (``core.me``) on a service client, which acts for no person. Which routes a product calls only
    the product knows, so its own tests check the rest against Core's route table."""
    problems: list[str] = []
    for client in manifest.oidc_clients:
        listed = {s for s in client.scopes if s in CORE_SCOPES}
        where = f"{manifest.id}/{client.client_id}"
        for scope in sorted(listed):
            head, _, action = scope.rpartition(":")
            if action == "read" and f"{head}:write" in listed:
                problems.append(f"{where}: {scope} is included in {head}:write")
            if client.kind == "service" and scope in STAFF_ONLY:
                problems.append(f"{where}: {scope} is for staff, never a service")
            if client.kind == "service" and head == "core.me":
                problems.append(f"{where}: {scope} acts for a person; a service has none")
    return problems


def manifest_dir(settings: Settings) -> Path:
    if settings.product_manifests:
        return Path(settings.product_manifests)
    return APP_ROOT / "deploy" / "products"


def load_dir(directory: Path, env: dict[str, str] | None = None) -> list[ProductManifest]:
    if not directory.is_dir():
        return []
    manifests = [load_file(p, env) for p in sorted(directory.glob("*.y*ml"))]
    ids = [m.id for m in manifests]
    if len(ids) != len(set(ids)):
        raise ManifestError("two manifests declare the same product id")
    clients = [c.client_id for m in manifests for c in m.oidc_clients]
    duplicate = sorted({c for c in clients if clients.count(c) > 1})
    if duplicate:
        raise ManifestError(f"client ids used by more than one product: {duplicate}")
    return manifests


def from_legacy(product_id: str, body: dict[str, Any], current: Product | None) -> ProductManifest:
    """Accept the v1 ``PUT /products/{id}`` body (Kadr) next to the v2 manifest shape."""
    if "name" in body and isinstance(body["name"], dict):
        merged = {**(current.manifest if current is not None else {}), **body, "id": product_id}
        return parse_manifest(merged)
    base: dict[str, Any] = (
        dict(current.manifest) if current is not None and current.manifest else {}
    )
    scopes: list[Any] = []
    for item in body.get("scopes") or []:
        if isinstance(item, dict):
            scopes.append(
                {
                    "name": str(item["name"]),
                    "description": {
                        "en": str(item.get("description_en") or item["name"]),
                        "fa": str(item.get("description_fa") or item["name"]),
                    },
                    "staff_only": bool(item.get("staff_only")),
                }
            )
        else:
            scopes.append(str(item))
    events = dict(base.get("events") or {})
    if body.get("webhook_events") is not None:
        events["publishes"] = sorted(
            {*events.get("publishes", []), *(str(e) for e in body["webhook_events"])}
        )
    merged = {
        **base,
        "id": product_id,
        "name": {
            "en": str(body.get("name_en") or base.get("name", {}).get("en") or product_id),
            "fa": str(body.get("name_fa") or base.get("name", {}).get("fa") or product_id),
        },
        "public_url": body.get("app_url") or base.get("public_url"),
        "scopes": scopes or base.get("scopes", []),
        "agent_scopes": [str(s) for s in body.get("agent_scopes") or base.get("agent_scopes", [])],
        "roles": [str(r) for r in body.get("roles") or base.get("roles", [])],
        "events": events,
        "webhook_events": [str(e) for e in body["webhook_events"]]
        if body.get("webhook_events") is not None
        else base.get("webhook_events"),
        "status_map": {
            str(k): str(v)
            for k, v in (body.get("status_map") or base.get("status_map", {})).items()
        },
        "limits": body.get("limits") or base.get("limits", {}),
        "plans": body.get("plans") or base.get("plans", []),
        "unlimited_limit": body.get("unlimited_limit", base.get("unlimited_limit")),
        "handoff_url": body.get("handoff_url") or base.get("handoff_url"),
        "notifications": body.get("notifications") or base.get("notifications", {}),
        "documents": body.get("documents") or base.get("documents", {}),
        "dsr": bool(body.get("dsr", base.get("dsr", True))),
    }
    return parse_manifest(merged)


def _limits(raw: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    out = {}
    for key, spec in raw.items():
        if not isinstance(spec, dict) or spec.get("kind", "count") not in ("count", "flag"):
            raise ManifestError(f"limit {key} needs fa/en labels and a kind of count or flag")
        out[str(key)] = {
            "fa": str(spec.get("fa") or key),
            "en": str(spec.get("en") or key),
            "kind": str(spec.get("kind", "count")),
            "unit": str(spec.get("unit") or ""),
        }
    return out


def client_secret(spec: OidcClientSpec, settings: Settings) -> str | None:
    if spec.type == "public":
        return None
    value = os.environ.get(spec.secret_variable(), "")
    if value:
        if not settings.is_dev and value in (spec.dev_secret, f"{spec.client_id}-dev-secret"):
            raise ManifestError(f"{spec.secret_variable()} still holds its development value")
        return value
    if settings.is_dev:
        return spec.dev_secret or f"{spec.client_id}-dev-secret"
    return None


def _operator_scopes(
    registered: ProductManifest, operator: ProductManifest | None
) -> list[ScopeSpec]:
    """A refresh can update the copy. Only an operator can delegate to a client."""
    configured = {s.name: s for s in operator.scope_specs()} if operator else {}
    result: list[ScopeSpec] = []
    for spec in registered.scope_specs():
        rule = configured.pop(spec.name, None)
        if rule:
            spec = rule.model_copy(update={"description": spec.description or rule.description})
        else:
            spec = spec.model_copy(update={"agent": False, "outside": False, "accepts_from": []})
        result.append(spec)
    # Older registration payloads can omit scopes added in a newer file.
    result.extend(configured.values())
    return result


def _catalogue(registered: ProductManifest, operator: ProductManifest | None) -> ProductManifest:
    # These products publish the same commercial contract in Core and in the
    # product. An older API must not silently replace its prices or metering units.
    if operator and operator.id in {"kadr", "niroo", "ahanroba"} and operator.plans:
        return operator
    return registered


async def apply(
    session: AsyncSession,
    manifest: ProductManifest,
    settings: Settings,
    *,
    source: str,
    sync_clients: bool = True,
) -> Product:
    """Upsert one product, its plans and (from files) its OAuth clients."""
    # Serialize refreshes of this product, even when one repeats the stored manifest.
    product = await session.get(
        Product, manifest.id, with_for_update={"key_share": True}, populate_existing=True
    )
    service_client = next(
        (c.client_id for c in manifest.oidc_clients if "client_credentials" in c.grant_types),
        f"{manifest.id}-api",
    )
    registration_source = source
    if product is None:
        product = Product(
            id=manifest.id,
            service_client_id=service_client,
            name_fa=manifest.name.fa,
            name_en=manifest.name.en,
        )
        session.add(product)
    elif product.manifest and source == "file" and product.source == "api":
        # Keep the origin of the registration across restarts. Otherwise the next
        # file sync discards metering units and silently removes reservation caps.
        # Still take URLs, clients and cross-product policy from the current file.
        registration_source = product.source
        stored = parse_manifest(product.manifest)
        catalogue = _catalogue(stored, manifest)
        manifest = manifest.model_copy(
            update={
                "scopes": _operator_scopes(stored, manifest),
                # Fold the legacy allow-list into the per-scope flags exactly once.
                "agent_scopes": [],
                "roles": stored.roles or manifest.roles,
                "status_map": stored.status_map or manifest.status_map,
                "limits": catalogue.limits or manifest.limits,
                "plans": catalogue.plans or manifest.plans,
            }
        )
    if source == "api":
        configured = parse_manifest(product.manifest) if product.manifest else None
        catalogue = _catalogue(manifest, configured)
        manifest = manifest.model_copy(
            update={
                "scopes": _operator_scopes(manifest, configured),
                "agent_scopes": [],
                # Keep the reviewed personal tools and their approval classes in
                # lockstep with the operator file. Live discovery can still omit
                # an unavailable handler or one the signed-in person cannot use.
                "tools": (
                    configured.tools
                    if configured and configured.id in {"vitrin", "jooya"}
                    else manifest.tools
                ),
                "limits": catalogue.limits,
                "plans": catalogue.plans,
            }
        )
    product.name_fa = manifest.name.fa
    product.name_en = manifest.name.en
    product.summary = manifest.summary.model_dump() if manifest.summary else {}
    product.app_url = manifest.public_url
    product.api_url = manifest.api_url
    product.mcp = manifest.mcp.model_dump() if manifest.mcp else {}
    product.service_client_id = service_client
    product.scopes = [
        {
            "name": s.name,
            "description_fa": s.description.fa if s.description else s.name,
            "description_en": s.description.en if s.description else s.name,
            "staff_only": "true" if s.staff_only else "false",
            "outside": "true" if s.outside else "false",
            "accepts_from": list(s.accepts_from),
        }
        for s in manifest.scope_specs()
    ]
    product.agent_scopes = [s.name for s in manifest.scope_specs() if s.agent]
    product.roles = list(manifest.roles)
    product.webhook_events = manifest.published_webhook_events()
    product.event_topics = manifest.topics()
    product.events = manifest.events.model_dump()
    product.tools = dict(manifest.tools)
    product.agents = list(manifest.agents)
    product.status_map = dict(manifest.status_map)
    product.limits = _limits(manifest.limits)
    for spec in manifest.plans:
        for feature in spec.get("features") or []:
            product.limits.setdefault(
                str(feature), {"fa": str(feature), "en": str(feature), "kind": "flag", "unit": ""}
            )
    product.dsr = manifest.dsr
    product.manifest = manifest.model_dump(mode="json")
    product.manifest_digest = manifest.digest()
    product.source = registration_source
    await session.flush()
    await _apply_plans(session, manifest)
    if sync_clients:
        await _apply_clients(session, manifest, settings)
    return product


async def _apply_plans(session: AsyncSession, manifest: ProductManifest) -> None:
    from resana_core.services import billing

    # A former default may have disappeared from the new catalog. Keep the plan
    # and all subscriptions to it, but do not assign it to any more organisations.
    replacement = next((p["id"] for p in manifest.plans if p.get("default")), None)
    if replacement is not None:
        await session.execute(
            update(Plan)
            .where(Plan.product == manifest.id, Plan.is_default.is_(True), Plan.id != replacement)
            .values(is_default=False)
        )
    for position, spec in enumerate(manifest.plans):
        plan_id = str(spec["id"])
        plan = await session.get(Plan, plan_id)
        if plan is None:
            plan = Plan(id=plan_id, product=manifest.id)
            session.add(plan)
        plan.name_fa = str(spec.get("name_fa") or plan_id)
        plan.name_en = str(spec.get("name_en") or plan_id)
        plan.description_fa = spec.get("description_fa")
        plan.description_en = spec.get("description_en")
        plan.min_seats = int(spec["min_seats"]) if "min_seats" in spec else None
        plan.checkout_item = spec.get("checkout_item")
        plan.price_once_irr = int(spec.get("price_once_irr") or 0)
        plan.price_month_irr = int(spec.get("price_month_irr") or 0)
        plan.price_year_irr = int(spec.get("price_year_irr") or 0)
        plan.limits = {
            str(k): (None if v is None else int(v)) for k, v in (spec.get("limits") or {}).items()
        }
        for feature in spec.get("features") or []:
            plan.limits.setdefault(str(feature), 1)
        plan.position = int(spec.get("position", position))
        plan.is_default = bool(spec.get("default"))
        plan.public = bool(spec.get("public", True))
    await session.flush()
    if manifest.plans:
        await billing.seed_product_subscriptions(session, manifest.id)


def browser_uris(uris: list[str], settings: Settings) -> list[str]:
    """Drop development callbacks when a web product is deployed behind TLS."""
    if settings.is_dev:
        return uris.copy()
    result = []
    for uri in uris:
        parsed = urlsplit(uri)
        if (
            parsed.scheme == "https"
            and parsed.hostname
            and parsed.username is None
            and not parsed.fragment
            and parsed.hostname not in ("localhost", "127.0.0.1", "::1")
        ):
            result.append(uri)
    return result


async def _apply_clients(
    session: AsyncSession, manifest: ProductManifest, settings: Settings
) -> None:
    for spec in manifest.oidc_clients:
        client = await session.get(OAuthClient, spec.client_id)
        if client is None:
            client = OAuthClient(
                id=spec.client_id, name=spec.name or spec.client_id, kind=spec.kind
            )
            session.add(client)
        elif client.product not in (None, manifest.id):
            raise ManifestError(f"client {spec.client_id} belongs to product {client.product}")
        secret = client_secret(spec, settings)
        client.name = spec.name or f"{manifest.name.en} ({spec.client_id})"
        client.kind = spec.kind
        client.product = manifest.id
        client.first_party = spec.first_party
        client.redirect_uris = browser_uris(spec.redirect_uris, settings)
        client.post_logout_redirect_uris = browser_uris(spec.post_logout_redirect_uris, settings)
        client.allowed_scopes = list(spec.scopes)
        client.grant_types = list(spec.grant_types)
        client.audiences = list(spec.audience)
        client.actor = spec.actor
        client.secret_hash = token_hash(secret) if secret else None
        if "authorization_code" in spec.grant_types and not client.redirect_uris:
            client.disabled_at = client.disabled_at or _now()
            log.warning("registry.no_secure_redirect", client_id=spec.client_id)
        elif spec.type == "confidential" and secret is None:
            client.disabled_at = client.disabled_at or _now()
            log.error(
                "registry.client_secret_missing",
                client_id=spec.client_id,
                variable=spec.secret_variable(),
            )
        else:
            client.disabled_at = None
    await session.flush()


def _now() -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC)


async def sync_files(session: AsyncSession, settings: Settings) -> list[str]:
    from resana_core.approved_access import unapproved

    manifests = load_dir(manifest_dir(settings))
    # in directory mode nobody signs in and no token is given out
    guarded = settings.env == "production" and not settings.directory_only
    if guarded and (waiting := unapproved(manifests, settings)):
        raise ManifestError(
            "permission requests pending owner approval for production, "
            f"then name it in CORE_APPROVED_ACCESS: {', '.join(waiting)}"
        )
    for manifest in manifests:
        await apply(session, manifest, settings, source="file")
    if manifests:
        log.info("registry.synced", products=[m.id for m in manifests])
    return [m.id for m in manifests]


def scope_allowed(scope: str, patterns: Iterable[str]) -> bool:
    return any(scope == p or fnmatch.fnmatchcase(scope, p) for p in patterns)


def outside_scopes(product: Product) -> list[str]:
    """The product's agent scopes that an outside app may ask a person for."""
    ours = {str(s["name"]) for s in product.scopes if s.get("outside") == "false"}
    return [s for s in product.agent_scopes or [] if s not in ours]


@dataclass(slots=True)
class ProductEntry:
    id: str
    name: dict[str, str]
    public_url: str | None
    api_url: str | None
    mcp: dict[str, Any]
    scopes: list[str]
    publishes: list[str]
    consumes: list[str]
    public_data: list[str]
    tools: dict[str, str]
    agents: list[dict[str, Any]]
    agent_scopes: list[str] = field(default_factory=list)  # scopes agents may be delegated
    outside_scopes: list[str] = field(default_factory=list)  # those an outside app may ask for
    roles: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Registry:
    products: dict[str, ProductEntry] = field(default_factory=dict)

    @classmethod
    async def load(cls, session: AsyncSession) -> Registry:
        out = cls()
        for row in (await session.scalars(select(Product).order_by(Product.id))).all():
            events = row.events or {}
            out.products[row.id] = ProductEntry(
                id=row.id,
                name={"en": row.name_en, "fa": row.name_fa},
                public_url=row.app_url,
                api_url=row.api_url,
                mcp=dict(row.mcp or {}),
                scopes=[str(s["name"]) for s in row.scopes],
                publishes=list(events.get("publishes") or row.webhook_events),
                consumes=list(events.get("consumes") or []),
                public_data=list(events.get("public_data") or []),
                tools=dict(row.tools or {}),
                agents=list(row.agents or []),
                agent_scopes=list(row.agent_scopes or []),
                outside_scopes=outside_scopes(row),
                roles=list(row.roles or []),
            )
        return out

    def owner_of(self, event_type: str) -> ProductEntry | None:
        product = self.products.get(event_type.split(".", 1)[0])
        if product is not None and event_type in product.publishes:
            return product
        return None

    def consumers_of(self, event_type: str) -> list[str]:
        return sorted(
            p.id
            for p in self.products.values()
            if any(fnmatch.fnmatchcase(event_type, pattern) for pattern in p.consumes)
        )

    def tool_class(self, product: str, tool: str, annotations: dict[str, Any] | None = None) -> str:
        entry = self.products.get(product)
        if entry is not None and tool in entry.tools:
            return entry.tools[tool]
        hints = annotations or {}
        if hints.get("readOnlyHint"):
            return "read"
        if hints.get("destructiveHint"):
            return "critical"
        if hints.get("openWorldHint"):
            return "outward"
        # nobody said what this tool does: a person decides, however free the agent is
        return "critical"
