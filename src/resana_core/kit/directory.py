"""Expose public product documentation during an initial rollout with no outbound mail."""

from starlette.responses import HTMLResponse, JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

READ_PATHS = frozenset(
    {
        "/",
        "/products",
        "/guide",
        "/docs",
        "/openapi.json",
        "/.well-known/openid-configuration",
        "/.well-known/jwks.json",
        "/healthz",
        "/readyz",
        "/livez",
        "/metrics",
    }
)


class DirectoryOnly:
    """An explicit allowlist at the ASGI boundary, including mounted apps and WebSockets."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1013})
            return
        if scope["type"] == "http":
            path = scope["path"]
            if scope["method"] not in {"GET", "HEAD"} or not (
                path in READ_PATHS or path.startswith(("/static/", "/products/"))
            ):
                headers = {"Cache-Control": "no-store"}
                if (
                    b"text/html" in dict(scope["headers"]).get(b"accept", b"")
                    and scope["method"] == "GET"
                ):
                    response = HTMLResponse(
                        '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">'
                        '<meta name=color-scheme content="dark light"><title>Resana</title>'
                        "<main><h1>Resana</h1><p dir=rtl lang=fa>در حال حاضر فقط راهنمای محصولات در دسترس است. "
                        '<a href="/guide?lang=fa">راهنمای محصولات</a></p>'
                        "<p>Account access is closed while setup is in progress. "
                        '<a href="/guide?lang=en">Browse the product guides</a></p></main>',
                        status_code=503,
                        headers=headers,
                    )
                    await response(scope, receive, send)
                    return
                await JSONResponse({"error": "directory_only"}, status_code=503, headers=headers)(
                    scope, receive, send
                )
                return
            # Do not resolve a previous session while accounts are closed.
            scope = {**scope, "headers": [(k, v) for k, v in scope["headers"] if k != b"cookie"]}
        await self.app(scope, receive, send)
