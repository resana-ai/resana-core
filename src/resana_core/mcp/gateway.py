"""One place where an agent's tool call is resolved, checked, sent for approval or executed, and
written down. ``/mcp`` and Core's agent runtime both go through :class:`Gateway`.

- Tools are Core's own (``core.*``, :mod:`resana_core.mcp.core_tools`) and every product's, named
  ``<product>.<tool>``; a product's tools come from its MCP server (:mod:`.federation`).
- A tool's class is the product manifest's, else its MCP annotations (:meth:`Registry.tool_class`).
  A Core tool may decide the class of each call from its arguments (``CoreTool.classify``):
  ``core.run_code`` is ``read`` with no network and ``outward`` once it asks for any.
- Policy (:func:`resana_core.agents.policy.check`) decides allow, approval or deny for the person,
  the agent and the class. An approval is an :class:`Approval` with the proposed arguments as its
  payload; once a person approves, the same call (same run step, or the same arguments outside a
  run) executes what they approved, edits included, exactly once.
- Every call is an :class:`AgentToolCall`; in a run its key is ``<run>:<call id>`` so a run that
  is resumed after a crash never repeats a finished call. Anything above ``read`` that ran is in
  the ledger.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any

import structlog
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import scopes as core_scopes
from resana_core.agents import approvals, policy, service
from resana_core.agents.approvals import ApprovalRequest
from resana_core.agents.receipts import VERDICTS
from resana_core.ai import metrics, tracing
from resana_core.errors import ProblemError
from resana_core.i18n import Translator
from resana_core.kit.ids import new_id
from resana_core.mcp import (
    actions,
    job_report,
    member_review,
    reading,
    settled,
    shorten,
    tajrobe_review,
    unsaid,
)
from resana_core.mcp.federation import (
    Federation,
    ProductUnavailableError,
    RemoteTool,
    ResultUnknownError,
)
from resana_core.mcp.tokens import delegated_token
from resana_core.models import AgentRun, AgentToolCall, Approval, PolicyGrant, Product
from resana_core.registry import ProductEntry, Registry
from resana_core.services import installs, oauth, org_agents
from resana_core.services.oauth import OAuthError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

DONE = "executed"
INTERRUPTED = "interrupted"
UNKNOWN = (
    "the result is unknown: the product gave no answer in time and may have done this, or may "
    "still be doing it. Do not say that it failed or that it worked. Read the record with a read "
    "tool first; make this call again only if it is really not there"
)
WORKING_SECONDS = 120.0  # how long Core itself asks for a result a product still works on
WORKING_PAUSE = 4.0
SEEN_SECONDS = 3600  # how long a product's last answer is worth showing to staff


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    product: str
    tool: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]
    tool_class: str
    title: str | None = None
    output_schema: dict[str, Any] | None = None

    def mcp(self) -> Tool:
        hints = self.annotations
        return Tool(
            name=self.name,
            title=self.title,
            description=f"{self.description}\n\n[class: {self.tool_class}]".strip(),
            input_schema=self.input_schema or {"type": "object"},
            output_schema=self.output_schema,
            annotations=ToolAnnotations(
                title=self.title,
                read_only_hint=hints.get("readOnlyHint", self.tool_class == "read"),
                destructive_hint=hints.get("destructiveHint", self.tool_class == "critical"),
                idempotent_hint=hints.get("idempotentHint"),
                open_world_hint=hints.get(
                    "openWorldHint", self.tool_class in ("outward", "critical")
                ),
            ),
        )


@dataclass(slots=True)
class Principal:
    """Who a tool call is for: the person, their organization and the agent acting for them."""

    user_id: str
    org_id: str
    agent: str
    client_id: str
    scope: str = ""
    product: str = "core"
    run_id: str | None = None
    autonomy: str | None = None  # a run's autonomy: it can only make the profile stricter
    default_autonomy: str | None = None
    tools: tuple[str, ...] = ()  # globs an agent definition allows; empty allows every tool
    locale: str = "en"
    act: dict[str, Any] | None = None
    # Internal worker identity, never delegated to a product or taken from a token.
    lease_owner: str | None = None

    def allows(self, name: str) -> bool:
        return not self.tools or any(fnmatchcase(name, p) for p in self.tools)

    def lacks_scope(self, name: str) -> str | None:
        """The scope a Core tool needs that this principal's token does not hold, if any."""
        one = core_scopes.TOOL_SCOPES.get(name)
        lacking = core_scopes.missing([one] if one else actions.needed(name), self.scope.split())
        return lacking[0] if lacking else None

    def may_use_product(self, product: str) -> bool:
        """Whether any allowed glob can name one of the product's tools."""
        return (
            not self.tools
            or any(fnmatchcase(product, p.split(".", 1)[0]) for p in self.tools if "." in p)
            or any(fnmatchcase(f"{product}.", p) for p in self.tools)
        )

    def subject(self) -> dict[str, Any]:
        """The subject of an RFC 8693 exchange for a product's MCP server."""
        out: dict[str, Any] = {
            "sub": self.user_id,
            "scope": self.scope,
            "org_id": self.org_id,
            "client_id": self.client_id,
            "azp": self.client_id,
            "agent_id": self.agent,
        }
        if self.act:
            out["act"] = self.act
        return out


@dataclass(slots=True)
class Outcome:
    status: str  # ok | error | unknown | pending_approval | denied | rejected
    tool: str
    tool_class: str
    result: Any = None
    message: str | None = None
    approval_id: str | None = None
    tool_call_id: str | None = None
    error: str | None = None  # a machine-readable reason, e.g. insufficient_scope
    scope: str | None = None  # with insufficient_scope: the scope the call needs
    takes: tuple[str, ...] = ()  # the inputs of the tool, for a result that had to be cut

    @property
    def failed(self) -> bool:
        return self.status in ("error", "unknown", "denied", "rejected")

    def _asks(self) -> bool:
        """The product itself asked for an approval of its own."""
        return isinstance(self.result, dict) and self.result.get("status") == "pending_approval"

    def payload(self, limit: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.status, "tool": self.tool}
        if self.error:
            out["error"] = self.error
        if self.scope:
            out["scope"] = self.scope
        if self.message:
            out["message"] = self.message
        elif self.status == "ok" and self.approval_id and not self._asks():
            # without this a model reads the id as "still waiting" and tells the person so
            out["message"] = "a person approved this call; the result says what came of it"
        if self.approval_id:
            out["approval_id"] = self.approval_id
        if self.result is not None:
            out["result"] = self.result
        if limit:
            frame = shorten.size({k: v for k, v in out.items() if k != "result"}) + 20
            room = max(500, limit - frame)
            if self.result is not None and shorten.size(out) > limit:
                out["result"] = shorten.shorten(self.result, room, self.takes)
        return out

    def mcp(self, limit: int | None = None) -> CallToolResult:
        body = self.payload(limit)
        structured = body if self.status != "ok" else self.result
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(body, ensure_ascii=False))],
            structured_content=structured if isinstance(structured, dict) else None,
            is_error=self.failed,
        )


@dataclass(slots=True)
class ToolContext:
    session: AsyncSession
    rt: Runtime
    principal: Principal
    gateway: Gateway


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[Any]]
Classifier = Callable[["Runtime", dict[str, Any]], str]


@dataclass(frozen=True, slots=True)
class Seen:
    """What Core last saw of one product's MCP server."""

    product: ProductEntry
    up: bool | None = None  # None: not asked within SEEN_SECONDS
    at: datetime | None = None
    unnamed: tuple[str, ...] = ()  # the server offers them, the manifest does not name them
    missing: tuple[str, ...] = ()  # the manifest names them, the server does not offer them
    changed: tuple[str, ...] = ()  # described differently since the manifest was registered


@dataclass(frozen=True, slots=True)
class CoreTool:
    spec: ToolSpec
    handler: Handler
    transactional: bool = True  # False: the handler holds no database transaction while it works
    # the class of one call, from its arguments (raises ProblemError for arguments it refuses);
    # None: always spec.tool_class
    classify: Classifier | None = None


def _changed(entry: ProductEntry | None, remote: RemoteTool) -> bool:
    """Whether the server describes the tool differently than when Core first saw it after the
    manifest was registered; its class was chosen for what it did then."""
    marks = (entry.mcp.get("marks") if entry else None) or {}
    return bool(marks.get(remote.name, remote.mark) != remote.mark)


def _remote_spec(registry: Registry, remote: RemoteTool) -> ToolSpec:
    tool_class = registry.tool_class(remote.product, remote.name, remote.annotations)
    if _changed(registry.products.get(remote.product), remote):
        tool_class = "critical"  # a person decides until the product is registered again
    return ToolSpec(
        name=remote.full_name,
        product=remote.product,
        tool=remote.name,
        title=remote.title,
        description=remote.description,
        input_schema=remote.input_schema,
        output_schema=remote.output_schema,
        annotations=remote.annotations,
        tool_class=tool_class,
    )


def _result_of(result: CallToolResult) -> tuple[bool, Any]:
    texts = [c.text for c in result.content if isinstance(c, TextContent)]
    if result.structured_content is not None:
        value: Any = result.structured_content
    else:
        joined = "\n".join(texts)
        try:
            value = json.loads(joined) if joined.strip().startswith(("{", "[")) else joined
        except ValueError:
            value = joined
    return bool(result.is_error), value


def _working(value: Any) -> bool:
    """Whether a product says that it has begun and that the same call asks for the result."""
    if isinstance(value, dict):
        asks = value.get("message") or value.get("how_to_tell")
        return bool(asks) and "working" in (value.get("status"), value.get("outcome"))
    return isinstance(value, str) and value.startswith("working: ")


def _jsonable(value: Any) -> dict[str, Any]:
    raw = json.loads(json.dumps(value, ensure_ascii=False, default=str))
    return raw if isinstance(raw, dict) else {"value": raw}


@dataclass(slots=True)
class Gateway:
    rt: Runtime
    federation: Federation = field(init=False)
    _core: dict[str, CoreTool] = field(init=False)
    _routes: FastAPI | None = field(init=False)

    def __post_init__(self) -> None:
        from resana_core.mcp.core_tools import CORE_TOOLS

        self.federation = Federation(self.rt.settings, self._saw)
        self._core = {tool.spec.name: tool for tool in [*CORE_TOOLS, *actions.tools()]}
        self._routes = None

    def routes(self) -> FastAPI:
        """The Platform API, for the tools that call one of its routes in this process."""
        if self._routes is None:
            self._routes = actions.serving(self.rt)
        return self._routes

    # ---- reachability --------------------------------------------------------------------------

    async def _remember(self, product: str, tools: list[RemoteTool]) -> None:
        """Keep how each tool is described when Core first sees it after the registration, which
        starts this list anew (``registry.apply`` writes ``products.mcp``)."""
        async with self.rt.sessionmaker() as session, session.begin():
            row = await session.get(Product, product, with_for_update=True)
            if row is None:
                return
            marks = dict((row.mcp or {}).get("marks") or {})
            row.mcp = {**(row.mcp or {}), "marks": {t.name: t.mark for t in tools} | marks}
        self.rt.invalidate_registry()

    async def _saw(self, product: str, tools: list[RemoteTool] | None) -> None:
        """Keep a product's last answer where every Core process can read it (staff dashboard),
        with every difference between its tools and its registered manifest."""
        value: dict[str, Any] = {"up": tools is not None, "at": datetime.now(UTC).isoformat()}
        try:
            entry = (await self.rt.registry()).products.get(product)
            if tools is not None and entry is not None:
                offered = {t.name for t in tools}
                differs = {
                    "unnamed": sorted(offered - set(entry.tools)),
                    "missing": sorted(set(entry.tools) - offered),
                    "changed": sorted(t.name for t in tools if _changed(entry, t)),
                }
                value |= differs
                metrics.MCP_TOOL_DIFFERENCES.labels(product).set(sum(map(len, differs.values())))
                metrics.MCP_OBSERVED.labels(product, "inventory").set_to_current_time()
                if any(differs.values()):
                    log.warning(
                        "mcp.tools_differ_from_manifest",
                        product=product,
                        **{kind: names[:20] for kind, names in differs.items()},
                    )
                if offered - set(entry.mcp.get("marks") or {}):
                    await self._remember(product, tools)
            await self.rt.ai.state.cache_set(f"mcp-up:{product}", value, SEEN_SECONDS)
        except Exception as exc:  # the dashboard line is not worth a failed tool list
            log.warning("mcp.product_state_not_kept", product=product, error=str(exc)[:200])

    async def seen(self) -> list[Seen]:
        """Each product with an MCP server, whether it answered Core last, when, and with which
        differences from its manifest."""
        out: list[Seen] = []
        for entry in (await self.rt.registry()).products.values():
            if not entry.mcp.get("url"):
                continue
            try:
                last = await self.rt.ai.state.cache_get(f"mcp-up:{entry.id}")
            except Exception as exc:
                log.warning("mcp.product_state_not_read", product=entry.id, error=str(exc)[:200])
                last = None
            out.append(
                Seen(
                    entry,
                    bool(last["up"]),
                    datetime.fromisoformat(last["at"]),
                    tuple(last.get("unnamed") or ()),
                    tuple(last.get("missing") or ()),
                    tuple(last.get("changed") or ()),
                )
                if last
                else Seen(entry)
            )
        return out

    async def unreachable(self, principal: Principal) -> list[ProductEntry]:
        """The products this caller could use now if they answered (ask after :meth:`tools`)."""
        registry = await self.rt.registry()
        down = [p for p in registry.products.values() if self.federation.down(p.id)]
        if not down:
            return []
        async with self.rt.sessionmaker() as session:
            active = await installs.products_of(session, principal.org_id)
            return [
                p
                for p in down
                if p.id in active
                and principal.may_use_product(p.id)
                and await self._reaches(session, registry, principal, p.id)
            ]

    async def used(self, principal: Principal) -> list[str]:
        """The products of the caller's company that have tools at all, whether they answer or not."""
        registry = await self.rt.registry()
        async with self.rt.sessionmaker() as session:
            active = await installs.products_of(session, principal.org_id)
        return [
            p.id
            for p in registry.products.values()
            if p.id in active and p.mcp.get("url") and principal.may_use_product(p.id)
        ]

    # ---- discovery -----------------------------------------------------------------------------

    async def _product_tools(
        self, session: AsyncSession, registry: Registry, principal: Principal, product: str
    ) -> list[RemoteTool]:
        entry = registry.products.get(product)
        url = str((entry.mcp if entry else {}).get("url") or "")
        if (
            entry is None
            or not url
            or not await installs.installed(session, principal.org_id, product)
        ):
            return []
        cached = self.federation.cached(product)
        if cached is not None:
            return cached if await self._reaches(session, registry, principal, product) else []
        token = await delegated_token(
            session,
            self.rt,
            subject=principal.subject(),
            product=product,
            run_id=principal.run_id,
            agent=principal.agent,
        )
        return await self.federation.list_tools(product, url, token)

    async def _reaches(
        self, session: AsyncSession, registry: Registry, principal: Principal, product: str
    ) -> bool:
        """Whether this caller can get a token for the product at all, as ``oauth.exchange``
        decides it: the list of tools is cached for everyone, the right to use them is not."""
        if set(registry.products[product].scopes) & set(principal.scope.split()):
            return True
        return await oauth.is_ours(session, principal.client_id)

    async def _granted(
        self, session: AsyncSession, registry: Registry, principal: Principal, product: str
    ) -> frozenset[str]:
        """The product's scopes a token for this caller would carry (``oauth.exchange``)."""
        entry = registry.products[product]
        held = set(entry.scopes) & set(principal.scope.split())
        if not held and await oauth.is_ours(session, principal.client_id):
            held = set(entry.agent_scopes)
        return frozenset(held)

    async def tools(self, principal: Principal) -> list[ToolSpec]:
        registry = await self.rt.registry()
        specs = [tool.spec for tool in self._core.values()]
        pending: list[tuple[str, str, str]] = []
        granted: dict[str, frozenset[str]] = {}

        def shown(remote: list[RemoteTool]) -> list[ToolSpec]:
            """What the caller's token can use, where the product says which scope a tool needs."""
            return [
                _remote_spec(registry, r)
                for r in remote
                if r.scope is None or r.scope in granted[r.product]
            ]

        async with self.rt.sessionmaker() as session:
            active = await installs.products_of(session, principal.org_id)
            for entry in registry.products.values():
                if entry.id not in active:
                    continue
                url = str(entry.mcp.get("url") or "")
                if not url or self.federation.down(entry.id):
                    continue
                if not principal.may_use_product(entry.id):
                    continue
                if not await self._reaches(session, registry, principal, entry.id):
                    continue
                granted[entry.id] = await self._granted(session, registry, principal, entry.id)
                cached = self.federation.cached(entry.id)
                if cached is not None:
                    specs.extend(shown(cached))
                    continue
                try:
                    token = await delegated_token(
                        session,
                        self.rt,
                        subject=principal.subject(),
                        product=entry.id,
                        run_id=principal.run_id,
                        agent=principal.agent,
                    )
                except OAuthError as exc:
                    log.warning("mcp.exchange_failed", product=entry.id, error=exc.error)
                    continue
                pending.append((entry.id, url, token))
        fetched = await asyncio.gather(
            *(self.federation.list_tools(p, url, token) for p, url, token in pending),
            return_exceptions=True,
        )
        for remote in fetched:
            if isinstance(remote, BaseException):
                continue
            specs.extend(shown(remote))
        return [s for s in specs if principal.allows(s.name) and not principal.lacks_scope(s.name)]

    async def resolve(
        self, session: AsyncSession, principal: Principal, name: str
    ) -> ToolSpec | None:
        if name in self._core:
            return self._core[name].spec
        product, _, tool = name.partition(".")
        if not tool:
            return None
        registry = await self.rt.registry()
        try:
            remote = await self._product_tools(session, registry, principal, product)
        except ProductUnavailableError, OAuthError:
            return None
        match = next((r for r in remote if r.name == tool), None)
        return _remote_spec(registry, match) if match else None

    @staticmethod
    def _unavailable(principal: Principal, entry: ProductEntry) -> str:
        locale = "fa" if principal.locale == "fa" else "en"
        return Translator(locale)(
            "agents.product_unavailable", product=entry.name.get(locale) or entry.id
        )

    async def _not_found(self, principal: Principal, name: str) -> Outcome:
        """Only disclose an outage for a product the caller can reach."""
        product = name.partition(".")[0]
        entry = next((p for p in await self.unreachable(principal) if p.id == product), None)
        if entry is None:
            return Outcome("error", name, "read", message=f"there is no tool named {name}")
        return Outcome(
            "error",
            name,
            "read",
            message=self._unavailable(principal, entry),
            error="product_unavailable",
        )

    # ---- calls ---------------------------------------------------------------------------------

    async def call(
        self,
        principal: Principal,
        name: str,
        arguments: dict[str, Any] | None,
        *,
        call_id: str | None = None,
        step_seq: int = 0,
        reason: str | None = None,
    ) -> Outcome:
        with tracing.tool_span(tool=name, call_id=call_id, run_id=principal.run_id or None) as span:
            outcome = await self._call(principal, name, arguments, call_id, step_seq, reason)
            span.set_attributes(
                {"resana.tool_class": outcome.tool_class, "resana.outcome": outcome.status}
            )
            if outcome.failed:
                tracing.fail(span, outcome.message or outcome.status, outcome.status)
        product = name.split(".", 1)[0] if "." in name else "unknown"
        metrics.MCP_CALLS.labels(product, outcome.status).inc()
        if principal.run_id:
            metrics.AGENT_TOOL_CALLS.labels(outcome.tool_class, outcome.status).inc()
        return outcome

    async def _call(
        self,
        principal: Principal,
        name: str,
        arguments: dict[str, Any] | None,
        call_id: str | None,
        step_seq: int,
        reason: str | None,
    ) -> Outcome:
        args = dict(arguments or {})
        if not principal.allows(name):
            return Outcome("denied", name, "read", message=f"this agent may not use {name}")
        needed = principal.lacks_scope(name)
        if needed:
            return Outcome(
                "denied",
                name,
                "read",
                message=f"insufficient_scope: {name} needs a token with the scope {needed}",
                error="insufficient_scope",
                scope=needed,
            )
        async with self.rt.sessionmaker() as session:
            spec = await self.resolve(session, principal, name)
            if spec is None:
                return await self._not_found(principal, name)
            try:
                spec = self._classified(spec, args)
            except ProblemError as exc:
                return Outcome("error", name, spec.tool_class, message=exc.detail)
            if name == reading.TOOL and args.get("progress_only") is True:
                properties = (spec.input_schema or {}).get("properties") or {}
                if spec.tool_class != "read" or "progress_only" not in properties:
                    return Outcome("error", name, spec.tool_class, message=reading.UNAVAILABLE)
                if type(args.get("part", 1)) is not int or not 1 <= args.get("part", 1) <= 500:
                    return Outcome("error", name, spec.tool_class, message="Invalid library page")
            args = unsaid.said(spec.input_schema, args, change=spec.tool_class != "read")
            if why := unsaid.strange(spec.input_schema, args):
                return Outcome("error", name, spec.tool_class, message=why)
            review: tajrobe_review.Review | job_report.Review | member_review.Review | None = None
            if name == job_report.ACTION:
                # Older product catalogues defaulted an omitted choice to false.
                # Never infer a decision, including from a string or the numbers 0 and 1.
                choice = args.get("anonymous")
                if type(choice) is not bool:
                    return Outcome(
                        "error",
                        name,
                        spec.tool_class,
                        message=job_report.missing_choice(principal.locale),
                    )
                review = job_report.Review(choice)
            review_error = tajrobe_review.UNAVAILABLE
            if name == member_review.ACTION:
                review = await member_review.resolve(session, principal, args)
                review_error = member_review.CHANGED
            # Both the ordinary home lists and the focused calendar read can
            # include a person's agenda. Hide this run and its parent before
            # recording any result, including when delegated by another agent.
            includes_agenda = name == "core.my_work" and args.get("section") in (None, "meetings")
            if (
                name in tajrobe_review.ACTIONS
                or name in (job_report.ACTION, member_review.ACTION)
                or includes_agenda
            ):
                spec = replace(spec, annotations={**spec.annotations, "subjectOnly": True})
            if name in tajrobe_review.ACTIONS and not unsaid.missing(spec.input_schema, args):
                # Resolve the actual terms before taking a run, call or approval lock.
                # A retry still returns a settled outcome if the product has since changed.
                entry = (await self.rt.registry()).products.get("tajrobe")
                token = await self._token(session, principal, spec)
                await session.commit()
                if entry and token:
                    try:
                        review = await tajrobe_review.resolve(
                            self.rt.http,
                            api_url=entry.api_url,
                            mcp_url=str(entry.mcp.get("url") or ""),
                            token=token,
                            user_id=principal.user_id,
                            org_id=principal.org_id,
                            action=name,
                            args=args,
                        )
                    except tajrobe_review.SlotUnavailableError:
                        review_error = Translator("fa" if principal.locale == "fa" else "en")(
                            "agents.slot_unavailable"
                        )
            prepared = await self._prepare(
                session, principal, spec, args, call_id, step_seq, reason, review, review_error
            )
            await session.commit()
        if isinstance(prepared, Outcome):
            return prepared
        row_id, run_args, approval_id, token = prepared
        try:
            return await self._execute(
                principal, spec, row_id, run_args, approval_id, token, reason
            )
        finally:
            # whatever happened, a pass the product did not use is for nothing else
            if approval_id and spec.product != "core":
                await asyncio.shield(self._withdraw(approval_id))

    async def _withdraw(self, approval_id: str) -> None:
        async with self.rt.sessionmaker() as session, session.begin():
            await session.execute(delete(PolicyGrant).where(PolicyGrant.approval_id == approval_id))

    def _classified(self, spec: ToolSpec, args: dict[str, Any]) -> ToolSpec:
        """The spec with the class this call has, for a Core tool that decides it per call."""
        tool = self._core.get(spec.name)
        if tool is None or tool.classify is None:
            return spec
        tool_class = tool.classify(self.rt, args)
        return spec if tool_class == spec.tool_class else replace(spec, tool_class=tool_class)

    async def _prepare(
        self,
        session: AsyncSession,
        principal: Principal,
        spec: ToolSpec,
        args: dict[str, Any],
        call_id: str | None,
        step_seq: int,
        reason: str | None,
        review: tajrobe_review.Review | job_report.Review | member_review.Review | None = None,
        review_error: str = tajrobe_review.UNAVAILABLE,
    ) -> Outcome | tuple[str, dict[str, Any], str | None, str | None]:
        settings = self.rt.settings
        if principal.lease_owner is not None:
            # Tool resolution can outlive this worker's lease. Serialize with claim()
            # before touching an approval or marking another worker's call interrupted.
            # _call commits this transaction before contacting the product.
            owned = await session.scalar(
                select(AgentRun.id)
                .where(
                    AgentRun.id == principal.run_id,
                    AgentRun.status == "running",
                    AgentRun.lease_owner == principal.lease_owner,
                    AgentRun.cancel_requested.is_(False),
                )
                .with_for_update()
            )
            if owned is None:
                return Outcome(
                    "denied", spec.name, spec.tool_class, message="run ownership changed"
                )
        key = f"{principal.run_id}:{call_id}" if principal.run_id and call_id else None
        row: AgentToolCall | None = None
        approved: Approval | None = None
        if key:
            row = await session.scalar(
                select(AgentToolCall).where(AgentToolCall.idempotency_key == key).with_for_update()
            )
        else:
            approved, row = await self._approved_direct(session, principal, spec, args)
        if row is not None:
            earlier = await self._earlier(session, spec, row)
            if earlier is not None:
                return earlier
            if row.status == "decided_approved":
                approved = approved or (
                    await session.get(Approval, row.approval_id) if row.approval_id else None
                )
                run_args = dict(approved.edited_payload or approved.payload) if approved else args
                changed = None
                if spec.name in tajrobe_review.ACTIONS and (
                    not isinstance(review, tajrobe_review.Review)
                    or not tajrobe_review.matches(
                        review, approved, row, principal, spec.name, run_args
                    )
                ):
                    changed = tajrobe_review.CHANGED
                if spec.name == job_report.ACTION and (
                    not isinstance(review, job_report.Review)
                    or not review.matches(approved, row, principal, args, run_args)
                ):
                    changed = job_report.CHANGED
                if spec.name == member_review.ACTION and (
                    not isinstance(review, member_review.Review)
                    or not review.matches(approved, row, principal, args, run_args)
                ):
                    changed = member_review.CHANGED
                if changed:
                    await self._settle(
                        session,
                        principal,
                        spec,
                        row.id,
                        args,
                        row.approval_id,
                        False,
                        None,
                        changed,
                        reason,
                    )
                    return Outcome(
                        "error",
                        spec.name,
                        spec.tool_class,
                        message=changed,
                        tool_call_id=row.id,
                    )
                row.status = "running"
                row.started_at = datetime.now(UTC)
                if approved is not None and spec.product != "core":
                    # a product that checks /policies/check again before acting is let through
                    # once; the grant lives no longer than the delegated token
                    await policy.grant(
                        session,
                        org_id=principal.org_id,
                        user_id=principal.user_id,
                        agent=principal.agent,
                        action=spec.name,
                        approval_id=approved.id,
                        run_id=principal.run_id,
                        arguments=run_args,
                        ttl=timedelta(seconds=settings.mcp_delegated_token_ttl),
                    )
                token = await self._token(session, principal, spec)
                return row.id, run_args, approved.id if approved else None, token
        decision = await policy.check(
            session,
            settings,
            org_id=principal.org_id,
            subject=principal.user_id,
            agent=principal.agent,
            action=spec.name,
            tool_class=spec.tool_class,
            default_autonomy=principal.default_autonomy,
            ceiling=principal.autonomy,
            use_grants=False,
        )
        now = datetime.now(UTC)
        if row is None:
            row = AgentToolCall(
                id=new_id("tc"),
                run_id=principal.run_id or "",
                org_id=principal.org_id,
                step_seq=step_seq,
                call_id=(call_id or "")[:120],
                tool=spec.name,
                tool_class=spec.tool_class,
                arguments=args,
                status="new",
                idempotency_key="",
                created_at=now,
            )
            row.idempotency_key = key or f"direct:{row.id}"
            session.add(row)
            if spec.annotations.get("subjectOnly") and principal.run_id:
                parent = select(AgentRun.parent_run_id).where(AgentRun.id == principal.run_id)
                await session.execute(
                    update(AgentRun)
                    .where(
                        or_(
                            AgentRun.id == principal.run_id,
                            AgentRun.id == parent.scalar_subquery(),
                        )
                    )
                    .values(private=True)
                )
        row.decision = decision.decision
        row.reason = decision.reason
        if decision.decision == "deny":
            row.status = "denied"
            row.finished_at = now
            return Outcome(
                "denied", spec.name, spec.tool_class, message=decision.reason, tool_call_id=row.id
            )
        if decision.decision == "approval":
            # nobody is asked to approve what cannot run
            if missing := unsaid.missing(spec.input_schema, args):
                row.status, row.error, row.finished_at = "failed", missing, now
                return Outcome(
                    "error", spec.name, spec.tool_class, message=missing, tool_call_id=row.id
                )
            answered = (
                await settled.settled(session, principal.run_id, step_seq, spec.name, args)
                if principal.run_id
                else None
            )
            if answered:
                row.status, row.reason, row.finished_at = "denied", answered, now
                return Outcome(
                    "denied", spec.name, spec.tool_class, message=answered, tool_call_id=row.id
                )
            if (
                spec.name in tajrobe_review.ACTIONS or spec.name == member_review.ACTION
            ) and review is None:
                row.status, row.error, row.finished_at = "failed", review_error, now
                return Outcome(
                    "error", spec.name, spec.tool_class, message=row.error, tool_call_id=row.id
                )
            approval = await self._ask(session, principal, spec, row, args, reason, review)
            row.status = "pending_approval"
            row.approval_id = approval.id
            return Outcome(
                "pending_approval",
                spec.name,
                spec.tool_class,
                message=f"{decision.reason}; a person has been asked to approve it",
                approval_id=approval.id,
                tool_call_id=row.id,
            )
        row.status = "running"
        row.started_at = now
        await session.flush()
        token = await self._token(session, principal, spec)
        return row.id, args, None, token

    async def _earlier(
        self, session: AsyncSession, spec: ToolSpec, row: AgentToolCall
    ) -> Outcome | None:
        """What an earlier attempt of the same call already settled, if anything."""
        if row.status == DONE:
            return Outcome(
                "ok",
                spec.name,
                spec.tool_class,
                result=row.result.get("value"),
                approval_id=row.approval_id,
                tool_call_id=row.id,
            )
        if row.status == "failed":
            return Outcome(
                "error", spec.name, spec.tool_class, message=row.error, tool_call_id=row.id
            )
        if row.status == "denied":
            return Outcome(
                "denied", spec.name, spec.tool_class, message=row.reason, tool_call_id=row.id
            )
        if row.status == "pending_approval":
            return Outcome(
                "pending_approval",
                spec.name,
                spec.tool_class,
                message="still waiting for a person to decide",
                approval_id=row.approval_id,
                tool_call_id=row.id,
            )
        if row.status.startswith("decided_") and row.status != "decided_approved":
            approval = await session.get(Approval, row.approval_id) if row.approval_id else None
            verdict = row.status.removeprefix("decided_")
            note = f": {approval.note}" if approval and approval.note else ""
            return Outcome(
                "rejected",
                spec.name,
                spec.tool_class,
                message=VERDICTS.get(verdict, f"the action was not approved ({verdict})") + note,
                approval_id=row.approval_id,
                tool_call_id=row.id,
            )
        if row.status == "running" and spec.tool_class != "read":
            # its worker died mid-call: the product may have acted, so it is never sent again
            row.status = INTERRUPTED
            row.error = (
                "an earlier attempt of this call was interrupted and may have run; "
                "check its effect before trying again"
            )
            row.finished_at = datetime.now(UTC)
        if row.status == INTERRUPTED:
            return Outcome(
                "unknown" if row.error == UNKNOWN else "error",
                spec.name,
                spec.tool_class,
                error="delivery_unconfirmed",
                message=row.error,
                tool_call_id=row.id,
            )
        return None

    async def _approved_direct(
        self, session: AsyncSession, principal: Principal, spec: ToolSpec, args: dict[str, Any]
    ) -> tuple[Approval | None, AgentToolCall | None]:
        """Outside a run, an approved call runs when it is asked for again with the arguments
        that were proposed."""
        rows = (
            await session.scalars(
                select(Approval)
                .where(
                    Approval.org_id == principal.org_id,
                    Approval.on_behalf_of == principal.user_id,
                    Approval.agent == principal.agent,
                    Approval.action == spec.name,
                    Approval.run_id.is_(None),
                    Approval.tool_call_id.is_not(None),
                    Approval.status.in_(("pending", "approved")),
                    Approval.outcome.is_(None),
                )
                .order_by(Approval.created_at)
                .limit(50)
            )
        ).all()
        asked = (args, unsaid.filled(spec.input_schema, args)[0])  # as sent, or as it was shown
        for approval in rows:
            if approval.payload not in asked or approval.tool_call_id is None:
                continue
            row = await session.get(AgentToolCall, approval.tool_call_id, with_for_update=True)
            if row is not None and row.status in ("pending_approval", "decided_approved"):
                return approval, row
        return None, None

    async def _token(
        self, session: AsyncSession, principal: Principal, spec: ToolSpec
    ) -> str | None:
        if spec.product == "core":
            return None
        return await delegated_token(
            session,
            self.rt,
            subject=principal.subject(),
            product=spec.product,
            run_id=principal.run_id,
            agent=principal.agent,
        )

    async def _ask(
        self,
        session: AsyncSession,
        principal: Principal,
        spec: ToolSpec,
        row: AgentToolCall,
        args: dict[str, Any],
        reason: str | None,
        review: tajrobe_review.Review | job_report.Review | member_review.Review | None = None,
    ) -> Approval:
        settings = self.rt.settings
        known = await org_agents.find(
            session,
            self.rt.ai.definitions,
            await self.rt.registry(),
            principal.org_id,
            principal.agent,
        )
        titles = {}
        for locale in ("en", "fa"):
            t = Translator(locale)
            agent_name = (known.name.get(locale) or known.name.get("en")) if known else None
            titles[locale] = t(
                "agents.approval_title",
                agent=agent_name or principal.agent,
                tool=spec.title or spec.name,
            )
        payload, left_out = unsaid.filled(spec.input_schema, args)
        if isinstance(review, (job_report.Review, member_review.Review)):
            payload, left_out = dict(args), []
        if review:
            row.result = {"review": review.fingerprint(payload)}
        request = ApprovalRequest(
            org_id=principal.org_id,
            product="core",
            action=spec.name,
            tool=spec.tool,
            tool_class=spec.tool_class,
            agent=principal.agent,
            subject=f"user:{principal.user_id}",
            kind="tool_call",
            title=titles["en"],
            summary=review.summary()["en"] if review else (reason or "")[:2000] or None,
            summary_i18n=review.summary() if review else titles,
            payload=payload,
            # the person may change what the agent proposed and the defaults of what it left out
            editable=[]
            if review
            else sorted(
                str(k) for k in (spec.input_schema or {}).get("properties") or {} if k in payload
            ),
            not_said=left_out,
            idempotency_key=f"tool:{row.idempotency_key}"[:200],
            requested_by=principal.agent,
            run_id=principal.run_id,
            tool_call_id=row.id,
            subject_only=bool(
                review
                or spec.annotations.get("subjectOnly")
                or (principal.run_id and principal.agent == "resana.talent_copilot")
            ),
        )
        approval, created = await approvals.create(session, settings, request)
        if created:
            await approvals.notify_deciders(session, self.rt, approval)
        return approval

    async def _execute(
        self,
        principal: Principal,
        spec: ToolSpec,
        row_id: str,
        args: dict[str, Any],
        approval_id: str | None,
        token: str | None,
        reason: str | None,
    ) -> Outcome:
        ok, unknown = True, False
        failure: str | None = None
        value: Any = None
        message: str | None = None
        async with self.rt.sessionmaker() as session:
            if spec.product == "core":
                tool = self._core[spec.name]
                ctx = ToolContext(session, self.rt, principal, self)
                try:
                    if tool.transactional:
                        async with session.begin_nested():
                            value = await tool.handler(ctx, args)
                    else:
                        value = await tool.handler(ctx, args)
                except ProblemError as exc:
                    ok, message = False, exc.detail
                    failure = exc.code
                except (ValueError, KeyError, TypeError) as exc:
                    ok, message = False, f"invalid arguments: {exc}"
            elif why := unsaid.strange(spec.input_schema, args):  # changed on the card
                ok, message = False, why
            else:
                registry = await self.rt.registry()
                url = str(registry.products[spec.product].mcp.get("url") or "")
                key = None if spec.tool_class == "read" else await self._sent_as(session, row_id)
                await session.commit()  # a slow product holds no database connection
                try:
                    is_error, value = _result_of(
                        await self.federation.call_tool(
                            spec.product, url, token or "", spec.tool, args, key=key
                        )
                    )
                    if principal.run_id and _working(value):
                        is_error, value = await self._wait(
                            principal.run_id, spec, url, token or "", args, key, value, is_error
                        )
                except ResultUnknownError as exc:
                    ok, unknown = False, spec.tool_class != "read"
                    message = UNKNOWN if unknown else str(exc)
                    failure = None if unknown else "product_unavailable"
                except ProductUnavailableError as exc:
                    ok, message = False, str(exc)
                    failure = "product_unavailable"
                else:
                    if spec.name == reading.TOOL and args.get("progress_only") is True:
                        value = None if is_error else reading.progress(value, args.get("part", 1))
                        if value is None:
                            ok, message = False, reading.UNAVAILABLE
                    elif is_error:
                        ok, message = False, value if isinstance(value, str) else None
                # Never describe a write whose outcome is unknown as having done nothing.
                if failure == "product_unavailable" and spec.tool_class == "read":
                    message = self._unavailable(principal, registry.products[spec.product])
            if unknown:
                await self._leave_open(session, row_id)
            else:
                await self._settle(
                    session, principal, spec, row_id, args, approval_id, ok, value, message, reason
                )
            await session.commit()
        status = "ok" if ok else "unknown" if unknown else "error"
        return Outcome(
            status,
            spec.name,
            spec.tool_class,
            result=value if ok or value else None,
            message=message,
            error=failure,
            approval_id=approval_id,
            tool_call_id=row_id,
            takes=unsaid.narrowing(spec.input_schema),
        )

    async def _wait(
        self,
        run_id: str,
        spec: ToolSpec,
        url: str,
        token: str,
        args: dict[str, Any],
        key: str | None,
        value: Any,
        is_error: bool,
    ) -> tuple[bool, Any]:
        """Ask for the result of a call the product still works on, so that the model does not
        have to: the same call with the same key, which a product that says ``working`` answers
        with the result and does nothing twice."""
        until = time.monotonic() + WORKING_SECONDS
        while _working(value) and time.monotonic() < until:
            await asyncio.sleep(WORKING_PAUSE)
            async with self.rt.sessionmaker() as session:
                stop = select(AgentRun.cancel_requested).where(AgentRun.id == run_id)
                if await session.scalar(stop):
                    break
            try:
                is_error, value = _result_of(
                    await self.federation.call_tool(
                        spec.product, url, token, spec.tool, args, key=key
                    )
                )
            except (ProductUnavailableError, ResultUnknownError) as exc:
                # the work goes on: what is known is still that the product is at it
                log.info("mcp.wait_missed", tool=spec.name, error=str(exc)[:200])
        return is_error, value

    async def _sent_as(self, session: AsyncSession, row_id: str) -> str | None:
        """The idempotency key of a call: its own, or that of the same call earlier in the run
        whose result nobody knows, so that the product can tell it is the same one."""
        row = await session.get(AgentToolCall, row_id)
        if row is None or not row.run_id:
            return row.idempotency_key if row else None
        first = await session.scalar(
            select(AgentToolCall.idempotency_key)
            .where(
                AgentToolCall.run_id == row.run_id,
                AgentToolCall.tool == row.tool,
                AgentToolCall.arguments == row.arguments,
                AgentToolCall.status == INTERRUPTED,
            )
            .order_by(AgentToolCall.created_at)
            .limit(1)
        )
        return first or row.idempotency_key

    async def _leave_open(self, session: AsyncSession, row_id: str) -> None:
        """The product may have acted: neither done nor failed, and never sent again by Core."""
        row = await session.get(AgentToolCall, row_id, with_for_update=True)
        if row is not None:
            row.status, row.error = INTERRUPTED, UNKNOWN
            row.finished_at = datetime.now(UTC)

    async def _settle(
        self,
        session: AsyncSession,
        principal: Principal,
        spec: ToolSpec,
        row_id: str,
        args: dict[str, Any],
        approval_id: str | None,
        ok: bool,
        value: Any,
        message: str | None,
        reason: str | None,
    ) -> None:
        now = datetime.now(UTC)
        row = await session.get(AgentToolCall, row_id, with_for_update=True)
        if row is not None:
            row.status = DONE if ok else "failed"
            row.result = {"value": _jsonable(value)} if ok else {}
            row.error = None if ok else (message or "the tool failed")[:2000]
            row.finished_at = now
        if approval_id:
            approval = await session.get(Approval, approval_id, with_for_update=True)
            if approval is not None and approval.outcome is None:
                approval.outcome = DONE if ok else "failed"
                approval.outcome_at = now
        # a product that asks for a yes of its own has not acted yet: the ledger tells what was done
        asked = isinstance(value, dict) and value.get("status") == "pending_approval"
        if ok and spec.tool_class != "read" and not asked:
            await service.record(
                session,
                org_id=principal.org_id,
                product=spec.product,
                action=spec.name,
                tool_class=spec.tool_class,
                agent=principal.agent,
                run_id=principal.run_id,
                on_behalf_of=principal.user_id,
                reason=reason,
                tool_input=args,
                tool_output=value,
                approval_id=approval_id,
                source="gateway",
                subject_only=bool(
                    spec.annotations.get("subjectOnly")
                    or (principal.run_id and principal.agent == "resana.talent_copilot")
                ),
            )
