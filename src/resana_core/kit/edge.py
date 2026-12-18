"""What every HTTP answer and request has in common: basic security headers, and the largest body
Core reads. Pages and file downloads set stricter headers of their own; those stay. Whether an
answer may be framed is theirs to say too: a product may show a file of Core in a frame."""

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from resana_core.errors import ProblemError

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
YEAR = 31_536_000


class _TooLargeError(Exception):
    pass


class Edge:
    def __init__(self, app: ASGIApp, *, max_body: int, https: bool) -> None:
        self.app = app
        self.max_body = max_body
        self.headers = HEADERS | ({"Strict-Transport-Security": f"max-age={YEAR}"} if https else {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = over = False
        read = 0

        async def answer(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers.setdefault(name, value)
            await send(message)

        async def capped() -> Message:
            nonlocal read, over
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > self.max_body:
                    over = True
                    raise _TooLargeError
            return message

        async def unless_over(message: Message) -> None:
            # a form reader turns the error above into its own 400; the answer below says why
            if started or not over:
                await answer(message)

        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if declared.isdigit() and int(declared) > self.max_body:
            over = True
        else:
            try:
                await self.app(scope, capped, unless_over)
            except Exception:
                if not over:
                    raise
        if over and not started:
            problem = ProblemError(
                413, "too_large", "the request body is too large", max_bytes=self.max_body
            )
            await JSONResponse(
                problem.body(), 413, {"Connection": "close"}, "application/problem+json"
            )(scope, receive, answer)
