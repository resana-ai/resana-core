import hmac
from dataclasses import dataclass, field
from typing import Annotated, Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.crypto import random_token
from resana_core.deps import Db, Rt
from resana_core.errors import ProblemError
from resana_core.i18n import Translator, pick
from resana_core.kit.csp import csp, form_source
from resana_core.models import BrowserSession, OAuthClient, User
from resana_core.runtime import Runtime
from resana_core.services import accounts, federation, oauth
from resana_core.services.accounts import avatar_color
from resana_core.templating import web_env

HIRE = ("kadr", "niroo", "fori", "ahanroba", "moaref", "pazira")
SHARED = ("vaght", "tavan", "sohbat", "tik", "shafaf")
TALENT = ("jaryan", "vitrin", "separ", "jooya", "masir", "tajrobe")
GROUPS = (("hire", HIRE), ("shared", SHARED), ("talent", TALENT))
LOCALE_COOKIE = "resana_locale"
CSRF_COOKIE = "resana_csrf"
AUTHORIZE_PATH = "/oauth/authorize"


@dataclass(slots=True)
class Visitor:
    request: Request
    rt: Runtime
    session: AsyncSession
    t: Translator
    csrf: str
    new_csrf: bool
    browser: BrowserSession | None
    user: User | None
    form_action: list[str] = field(default_factory=list)

    @property
    def signed_in(self) -> bool:
        return self.user is not None

    @property
    def me(self) -> User:
        if self.user is None:
            raise SignInRequiredError(self.request.url.path)
        return self.user

    @property
    def current(self) -> BrowserSession:
        if self.browser is None:
            raise SignInRequiredError(self.request.url.path)
        return self.browser

    def allow_form_target(self, uri: str) -> None:
        """A form on this page may end in a redirect to ``uri``; form-action has to allow it."""
        source = form_source(uri)
        if source is not None:
            self.form_action.append(source)

    async def allow_return_to_client(self, next_url: str | None) -> None:
        """A sign-in, sign-up, code or new-organization form whose ``next`` resumes an
        authorization request ends, after Core's own redirects, at that client's redirect_uri.
        Only a redirect_uri the client registered is allowed; anything else is left out."""
        if not next_url or not next_url.startswith(f"{AUTHORIZE_PATH}?"):
            return
        params = dict(parse_qsl(urlsplit(next_url).query))
        client = await self.session.get(OAuthClient, params.get("client_id", ""))
        uri = params.get("redirect_uri", "")
        if (
            client is not None
            and client.disabled_at is None
            and oauth.redirect_allowed(client, uri)
        ):
            self.allow_form_target(uri)
            # A registered client can suggest a language for this round trip.
            # The sign-in forms carry the validated authorization request in
            # 'next'. A suggestion never writes the person's Core preference.
            query = self.request.query_params
            locale = pick(
                query.get("lang"), query.get("ui_locales"), params.get("ui_locales"), self.t.locale
            )
            self.t = Translator(locale)

    async def rollback(self, *rows: object) -> None:
        await self.session.rollback()
        for row in (self.user, self.browser, *rows):
            if row is not None:
                await self.session.refresh(row)


def locale_for(request: Request, user: User | None = None) -> str:
    return pick(
        request.query_params.get("lang"),
        request.query_params.get("ui_locales"),
        request.cookies.get(LOCALE_COOKIE),
        user.locale if user else None,
    )


async def visitor(request: Request, rt: Rt, session: Db) -> Visitor:
    found = await accounts.session_user(session, request.cookies.get(rt.settings.session_cookie))
    browser, user = found if found else (None, None)
    csrf = request.cookies.get(CSRF_COOKIE) or ""
    fresh = not csrf
    if fresh:
        csrf = random_token(24)
    v = Visitor(
        request, rt, session, Translator(locale_for(request, user)), csrf, fresh, browser, user
    )
    next_url = request.query_params.get("next")
    if request.method == "POST" and request.headers.get("content-type", "").startswith(
        "application/x-www-form-urlencoded"
    ):
        # FastAPI has parsed the form already for the route's Form() fields; this reads its cache
        posted = (await request.form()).get("next")
        next_url = posted if isinstance(posted, str) and posted else next_url
    await v.allow_return_to_client(next_url)
    return v


Visit = Annotated[Visitor, Depends(visitor)]


def safe_next(value: str | None, default: str = "/account") -> str:
    if not value:
        return default
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or not value.startswith("/") or value.startswith("//"):
        return default
    return value


def _finish[R: (HTMLResponse, RedirectResponse)](v: Visitor, response: R) -> R:
    secure = v.rt.settings.secure_cookies
    if v.new_csrf:
        response.set_cookie(
            CSRF_COOKIE, v.csrf, httponly=True, samesite="lax", secure=secure, max_age=86400 * 30
        )
    lang = v.request.query_params.get("lang")
    if lang in ("fa", "en"):
        response.set_cookie(LOCALE_COOKIE, lang, samesite="lax", secure=secure, max_age=86400 * 365)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = csp(v.form_action)
    return response


def lang_url(request: Request, lang: str) -> str:
    params = dict(request.query_params)
    params["lang"] = lang
    target = params.get("next", "")
    if target.startswith(f"{AUTHORIZE_PATH}?"):
        # Subsequent forms post the inner URL. Keep the user's own selection
        # there as well, preserving the client's other parameters and values.
        nested = parse_qsl(urlsplit(target).query, keep_blank_values=True)
        if any(k == "ui_locales" for k, _ in nested):
            changed = [(k, lang if k == "ui_locales" else value) for k, value in nested]
            params["next"] = f"{AUTHORIZE_PATH}?{urlencode(changed)}"
    return f"{request.url.path}?{urlencode(params)}"


def render(v: Visitor, template: str, *, status: int = 200, **context: Any) -> HTMLResponse:
    settings = v.rt.settings
    brand = settings.brand_name_fa if v.t.locale == "fa" else settings.brand_name_en
    # The current organization comes from the authenticated route. Public company
    # profiles, invitation pages and URL query parameters never supply it.
    header_copilot = ""
    if settings.copilot_enabled and not settings.directory_only:
        params = {"lang": v.t.locale}
        org_id = getattr(context.get("org"), "id", None)
        if v.user and org_id and context.get("role"):
            base = f"/orgs/{org_id}"
            path = v.request.url.path
            if path == base or path.startswith(base + "/"):
                params["org"] = str(org_id)
        header_copilot = "/copilot?" + urlencode(params)
    html = web_env.get_template(template).render(
        header_copilot=header_copilot,
        t=v.t,
        lang=v.t.locale,
        dir=v.t.dir,
        user=v.user,
        avatar=avatar_color(v.user.id) if v.user else None,
        csrf=v.csrf,
        brand=brand,
        suite_products=(*HIRE, *SHARED, *TALENT),
        path=v.request.url.path,
        lang_fa=lang_url(v.request, "fa"),
        lang_en=lang_url(v.request, "en"),
        is_dev=settings.is_dev,
        directory_only=settings.directory_only,
        upload_most=settings.max_upload_bytes,
        login_providers=federation.buttons(settings),
        **context,
    )
    response = HTMLResponse(html, status_code=status)
    return _finish(v, response)


def redirect(v: Visitor, url: str, *, status: int = 303) -> RedirectResponse:
    response = RedirectResponse(url, status_code=status)
    return _finish(v, response)


def check_csrf(v: Visitor, token: str | None) -> None:
    cookie = v.request.cookies.get(CSRF_COOKIE) or ""
    if not cookie or not token or not hmac.compare_digest(cookie, token):
        raise ProblemError(403, "csrf", "the form expired; reload the page and try again")


def set_session_cookie(v: Visitor, response: RedirectResponse | HTMLResponse, token: str) -> None:
    response.set_cookie(
        v.rt.settings.session_cookie,
        token,
        httponly=True,
        samesite="lax",
        secure=v.rt.settings.secure_cookies,
        max_age=86400 * v.rt.settings.session_days,
        path="/",
    )


def clear_session_cookie(v: Visitor, response: RedirectResponse | HTMLResponse) -> None:
    response.delete_cookie(v.rt.settings.session_cookie, path="/")


def client_ip(request: Request) -> str:
    # Uvicorn has already resolved the client through trusted proxies, if configured.
    return (request.client.host if request.client else "unknown")[:64]


def require_user(v: Visitor) -> User:
    if v.user is None:
        raise SignInRequiredError(
            v.request.url.path + (f"?{v.request.url.query}" if v.request.url.query else "")
        )
    return v.user


class SignInRequiredError(Exception):
    def __init__(self, next_url: str) -> None:
        super().__init__(next_url)
        self.next_url = next_url
