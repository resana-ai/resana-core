"""``/copilot``: start Core agents, follow their steps live and decide their approvals.

The page is an OIDC client of this Core like any product's web app: a first-party public client
(``CORE_COPILOT_CLIENT_ID``, authorization code with PKCE, redirect ``/copilot/callback``) that
calls the Platform API with the access token it gets. Core serves the page and its script; it
holds no state for the page and gives it no access a product's own page would not get.
"""

from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from resana_core import scopes
from resana_core.agents.guidance import TALENT_TOPICS, TOPICS
from resana_core.i18n import LOCALES, catalog
from resana_core.settings import ClientConfig, Settings
from resana_core.web.core import Visit, render

router = APIRouter(include_in_schema=False)

HOME = "/copilot"
CALLBACK = "/copilot/callback"
SCOPE = "openid profile email"
PREFIX = "copilot."
# the page reads a PDF or Word file the person adds to a message; no agent tool uses this scope
READS_FILES = "core.documents:use"


def copilot_client(settings: Settings) -> ClientConfig | None:
    """The Copilot page's OIDC client, registered at start-up next to ``CORE_CLIENTS``."""
    if not settings.copilot_enabled:
        return None
    base = settings.public_url.rstrip("/")
    return ClientConfig(
        id=settings.copilot_client_id,
        name="Resana Copilot",
        kind="public",
        redirect_uris=[f"{base}{CALLBACK}"],
        post_logout_redirect_uris=[f"{base}{HOME}"],
        first_party=True,
        # the page's own calls (agents, approvals, the person's orgs) and the Core tools its
        # agents use: a run can do only what the token that started it may
        scopes=[*SCOPE.split(), *sorted(scopes.AGENT), READS_FILES, *scopes.ASSISTANT_PAGES],
    )


def messages(locale: str) -> dict[str, str]:
    """The page script's strings (``copilot.*`` in the locale files), English where missing."""
    out = {k[len(PREFIX) :]: v for k, v in catalog("en").items() if k.startswith(PREFIX)}
    out |= {k[len(PREFIX) :]: v for k, v in catalog(locale).items() if k.startswith(PREFIX)}
    return out


@router.get(HOME, response_model=None)
@router.get(CALLBACK, response_model=None)
async def copilot(v: Visit) -> Response:
    settings = v.rt.settings
    if not settings.copilot_enabled:
        return render(
            v,
            "error.html",
            status=404,
            title=v.t("errors.not_found_title"),
            message=v.t("copilot.disabled"),
        )
    base = settings.public_url.rstrip("/")
    registered = (await v.rt.registry()).products
    masir = registered.get("masir")
    jooya = registered.get("jooya")
    config: dict[str, Any] = {
        "masir_url": masir.public_url if masir else None,
        "jooya_url": jooya.public_url if jooya else None,
        "client_id": settings.copilot_client_id,
        "redirect_uri": f"{base}{CALLBACK}",
        "home": HOME,
        "home_url": f"{base}{HOME}",
        "callback_path": CALLBACK,
        "authorize": "/oauth/authorize",
        "token": "/oauth/token",
        "logout": "/oauth/logout",
        "api": "/platform/v1",
        "scope": SCOPE,
        "guidance": [*TOPICS, *TALENT_TOPICS],
        "model": v.rt.ai.router.configured,
        "locale": v.t.locale,
        "default_agent": settings.copilot_default_agent,
        "messages": messages(v.t.locale),
        # Older runs store these messages in the language used when the run was started.
        "failure_messages": {
            catalog(lang)[key]: v.t(key)
            for lang in LOCALES
            for key in (
                "agents.not_configured",
                "agents.no_model",
                "agents.review_interrupted",
                "agents.no_progress",
                "agents.invalid_tool_reply",
                "agents.interrupted_response",
                "agents.partial_report",
                "agents.missing_report",
            )
        },
    }
    return render(v, "copilot/index.html", config=config)
