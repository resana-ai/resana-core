"""A stand-in for the Telegram, Bale and Eitaa Bot APIs, for tests and the shared test Core.

It is not Telegram or Bale: it keeps what was sent, checks the limits Core relies on and hands out
the updates a test posts. Nothing leaves this machine. Results got with it are "stand-in" results.

    python3 tests/stand_in_bot_api.py --port 8039

Bots:   {base}/telegram/bot<token>/<method>, {base}/bale/bot<token>/<method>, {base}/eitaa/<token>/<method>
        (set CORE_TELEGRAM_API_URL={base}/telegram and so on). Any token is a bot of its own; one
        that contains "revoked" answers 401.
Hooks:  {base}/slack/services/T/B/X and {base}/discord/<id>/<token> take a post to one channel
        (CORE_SLACK_HOOKS_URL={base}/slack, CORE_DISCORD_API_URL={base}/discord); their token for
        _sent is the path after the provider. "silent" in it closes the connection unanswered.
Tests:  POST {base}/_update {provider, token, update}      a person wrote or pressed a button
                                                          (update_id is given when it is left out)
        POST {base}/_file   {provider, token, name, base64} a file a person sent; answers file_id
        GET  {base}/_sent?provider=&token=&chat_id=       every message sent, oldest first
        GET  {base}/_answers?provider=&token=             every answered button press
        POST {base}/_block  {provider, token, chat_id, blocked} the person blocked this bot
        POST {base}/_reset  {provider, token}             forget one bot (never the others)
"""

import argparse
import base64
import hashlib
import json
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

PROVIDERS = ("telegram", "bale", "eitaa", "slack", "discord")
MAX_BODY = 40 * 1024 * 1024
KEEP = 5000  # messages and updates kept for each bot


@dataclass
class Bot:
    provider: str
    token: str
    sent: list[dict[str, Any]] = field(default_factory=list)
    answers: list[dict[str, Any]] = field(default_factory=list)
    updates: list[dict[str, Any]] = field(default_factory=list)
    files: dict[str, tuple[str, bytes]] = field(default_factory=dict)
    blocked: set[str] = field(default_factory=set)
    webhook: tuple[str, str] | None = None
    next_message: int = 1
    next_update: int = 1

    @property
    def me(self) -> dict[str, Any]:
        mark = hashlib.sha256(f"{self.provider}:{self.token}".encode()).hexdigest()
        return {
            "id": int(mark[:8], 16),
            "is_bot": True,
            "first_name": "Resana stand-in",
            "username": f"resana_stand_in_{mark[:10]}_bot",
        }


class Refused(Exception):  # noqa: N818 (an answer of the API, not a fault)
    def __init__(self, code: int, description: str) -> None:
        super().__init__(description)
        self.code, self.description = code, description


class Store:
    def __init__(self) -> None:
        self.ready = threading.Condition()
        self.bots: dict[tuple[str, str], Bot] = {}

    def bot(self, provider: str, token: str) -> Bot:
        if provider not in PROVIDERS or not token:
            raise Refused(404, "Not Found")
        return self.bots.setdefault((provider, token), Bot(provider, token))


def _id(raw: Any) -> int | str:
    text = str(raw or "").strip()
    if not text:
        raise Refused(400, "Bad Request: chat_id is empty")
    return int(text) if text.lstrip("-").isdigit() else text


def _markup(raw: Any) -> Any:
    markup = json.loads(raw) if isinstance(raw, str) else raw
    for row in (markup or {}).get("inline_keyboard") or []:
        for button in row:
            size = len(str(button.get("callback_data") or "").encode())
            if size > 64:
                raise Refused(400, "Bad Request: BUTTON_DATA_INVALID")
            if not (button.get("callback_data") or button.get("url") or button.get("web_app")):
                raise Refused(400, "Bad Request: inline keyboard button needs an action")
    return markup


def _text(form: dict[str, Any]) -> str:
    text = str(form.get("text") or "")
    if not text.strip():
        raise Refused(400, "Bad Request: message text is empty")
    if len(text) > 4096:
        raise Refused(400, "Bad Request: message is too long")
    return text


def _message(bot: Bot, form: dict[str, Any]) -> dict[str, Any]:
    chat = _id(form.get("chat_id"))
    if str(chat) in bot.blocked:
        raise Refused(403, "Forbidden: bot was blocked by the user")
    kind = "private" if isinstance(chat, int) and chat > 0 else "channel"
    message = {
        "message_id": bot.next_message,
        "from": bot.me,
        "chat": {"id": chat, "type": kind},
        "date": int(time.time()),
        "text": _text(form),
    }
    if markup := _markup(form.get("reply_markup")):
        message["reply_markup"] = markup
    if form.get("reply_to_message_id"):
        message["reply_to_message_id"] = int(form["reply_to_message_id"])
    bot.next_message += 1
    bot.sent.append(message)
    del bot.sent[:-KEEP]
    return message


def _find(bot: Bot, form: dict[str, Any]) -> dict[str, Any]:
    wanted = (str(_id(form.get("chat_id"))), int(form.get("message_id") or 0))
    for message in bot.sent:
        if (str(message["chat"]["id"]), message["message_id"]) == wanted:
            return message
    raise Refused(400, "Bad Request: message not found")


def call(store: Store, bot: Bot, method: str, form: dict[str, Any]) -> Any:
    """One Bot API method. The caller holds ``store.ready``."""
    if "revoked" in bot.token:
        raise Refused(401, "Unauthorized")
    if method == "getMe":
        return bot.me
    if method == "getChat":
        chat = _id(form.get("chat_id"))
        name = str(chat).lstrip("@")
        return {"id": chat, "title": name, "username": name, "type": "channel"}
    if method == "getChatMember":
        return {"status": "administrator", "can_post_messages": True, "user": bot.me}
    if method == "sendMessage":
        return _message(bot, form)
    if method == "editMessageText":
        message = _find(bot, form)
        message["text"], message["edit_date"] = _text(form), int(time.time())
        message.pop("reply_markup", None)
        if markup := _markup(form.get("reply_markup")):
            message["reply_markup"] = markup
        return message
    if method == "deleteMessage":
        bot.sent.remove(_find(bot, form))
        return True
    if method == "answerCallbackQuery":
        bot.answers.append(dict(form))
        return True
    if method == "setWebhook":
        bot.webhook = (str(form.get("url") or ""), str(form.get("secret_token") or ""))
        return True
    if method == "deleteWebhook":
        bot.webhook = None
        return True
    if method == "getUpdates":
        if bot.webhook:
            raise Refused(409, "Conflict: can't use getUpdates method while webhook is active")
        offset = int(form.get("offset") or 0)
        if offset > 0:
            bot.updates = [u for u in bot.updates if u["update_id"] >= offset]
        if not bot.updates and (hold := min(float(form.get("timeout") or 0), 50)):
            store.ready.wait_for(lambda: bool(bot.updates), timeout=hold)
        return bot.updates[:100]
    if method == "getFile":
        found = bot.files.get(str(form.get("file_id") or ""))
        if found is None:
            raise Refused(400, "Bad Request: invalid file_id")
        name, data = found
        return {
            "file_id": form["file_id"],
            "file_unique_id": hashlib.sha256(data).hexdigest()[:16],
            "file_size": len(data),
            "file_path": f"files/{form['file_id']}/{name}",
        }
    raise Refused(404, f"Not Found: the stand-in has no {method}")


def hook(store: Store, provider: str, path: list[str], method: str, form: dict[str, Any]) -> Any:
    """An incoming webhook of Slack or Discord: (status, body). The caller holds the lock."""
    token = "/".join(path)
    slack = provider == "slack"
    if "revoked" in token:
        return (
            (404, "no_service") if slack else (404, {"message": "Unknown Webhook", "code": 10015})
        )
    bot = store.bot(provider, "/".join(path[:4] if slack else path[:2]))
    if slack:
        if not str(form.get("text") or "").strip():
            return 400, "no_text"
        bot.sent.append({"chat": {"id": 0}, "text": str(form["text"])})
        return 200, "ok"
    if method == "GET":
        return 200, {"id": path[0], "name": "Resana stand-in", "channel_id": "4711"}
    if method == "DELETE":
        bot.sent = [m for m in bot.sent if m["id"] != path[-1]]
        return 204, ""
    text = str(form.get("content") or "")
    if not text or len(text) > 2000:
        return 400, {"code": 50006, "message": "Cannot send an empty or too long message"}
    if form.get("allowed_mentions") != {"parse": []}:
        return 400, {"message": "the stand-in wants mentions switched off"}
    bot.sent.append({"chat": {"id": 4711}, "id": str(bot.next_message), "text": text})
    bot.next_message += 1
    return 200, bot.sent[-1]


def _press_webhook(hook: tuple[str, str], update: dict[str, Any]) -> None:
    url, secret = hook
    if urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        return  # the stand-in never calls another machine
    request = urllib.request.Request(  # noqa: S310 (this machine only, checked above)
        url,
        data=json.dumps(update).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Telegram-Bot-Api-Secret-Token": secret,
        },
    )
    try:
        urllib.request.urlopen(request, timeout=10).close()  # noqa: S310
    except OSError as exc:
        print(f"webhook: {type(exc).__name__}", flush=True)


def control(store: Store, what: str, body: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    """What a test asks of the stand-in itself; also returns a webhook call to make, if any."""
    bot = store.bot(str(body.get("provider") or "telegram"), str(body.get("token") or ""))
    if what == "_update":
        update = dict(body.get("update") or {})
        update_id = int(update.get("update_id") or bot.next_update)
        update = {"update_id": update_id, **update}
        bot.next_update = max(bot.next_update, update_id + 1)
        if bot.webhook:
            return {"ok": True, "update_id": update_id, "to": "webhook"}, (bot.webhook, update)
        bot.updates.append(update)
        del bot.updates[:-KEEP]
        store.ready.notify_all()
        return {"ok": True, "update_id": update_id, "to": "getUpdates"}, None
    if what == "_file":
        data = base64.b64decode(str(body.get("base64") or ""), validate=True)
        name = str(body.get("name") or "file").replace("/", "_")
        mark = hashlib.sha256(name.encode() + data).hexdigest()[:24]
        bot.files[f"file_{mark}"] = (name, data)
        return {"ok": True, "file_id": f"file_{mark}", "file_size": len(data)}, None
    if what == "_block":
        chat = str(_id(body.get("chat_id")))
        (bot.blocked.add if body.get("blocked", True) else bot.blocked.discard)(chat)
        return {"ok": True}, None
    if what == "_reset":
        store.bots.pop((bot.provider, bot.token), None)
        return {"ok": True}, None
    raise Refused(404, "Not Found")


class Handler(BaseHTTPRequestHandler):
    store: Store
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        """Say nothing: a request line holds the bot's token."""

    def _answer(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: Any) -> None:
        self._answer(status, json.dumps(value, ensure_ascii=False).encode())

    def _form(self) -> dict[str, Any]:
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_BODY:
            raise Refused(413, "Request Entity Too Large")
        raw = self.rfile.read(size) if size else b""
        if not raw:
            return {}
        if "json" in (self.headers.get("Content-Type") or ""):
            found = json.loads(raw)
            return found if isinstance(found, dict) else {}
        return dict(parse_qsl(raw.decode()))

    def _serve(self) -> None:
        parts = urlsplit(self.path)
        path = [p for p in parts.path.split("/") if p]
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        later = None
        try:
            form = {**query, **self._form()}
            if path in ([], ["_health"]):
                return self._json(200, {"ok": True, "stand_in": True})
            if path[0] in ("_sent", "_answers"):
                with self.store.ready:
                    bot = self.store.bot(form.get("provider") or "telegram", form.get("token", ""))
                    rows = bot.sent if path[0] == "_sent" else bot.answers
                    if form.get("chat_id"):
                        rows = [m for m in rows if str(m["chat"]["id"]) == form["chat_id"]]
                    return self._json(200, {"ok": True, "result": list(rows)})
            if path[0].startswith("_"):
                with self.store.ready:
                    answer, later = control(self.store, path[0], form)
                self._json(200, answer)
                if later:
                    _press_webhook(*later)
                return None
            provider = path.pop(0) if path[0] in PROVIDERS else "telegram"
            if provider in ("slack", "discord"):
                with self.store.ready:
                    status, said = hook(self.store, provider, path, self.command, form)
                if any("silent" in part for part in path):
                    self.close_connection = True
                    return None
                body = said if isinstance(said, str) else json.dumps(said)
                return self._answer(status, body.encode())
            if path[:1] == ["file"] and len(path) == 5:  # file/bot<token>/files/<id>/<name>
                with self.store.ready:
                    bot = self.store.bot(provider, path[1].removeprefix("bot"))
                    found = bot.files.get(path[3])
                if found is None:
                    return self._json(404, {"ok": False, "description": "Not Found"})
                return self._answer(200, found[1], "application/octet-stream")
            if len(path) != 2:
                return self._json(404, {"ok": False, "description": "Not Found"})
            token = path[0] if provider == "eitaa" else path[0].removeprefix("bot")
            with self.store.ready:
                result = call(self.store, self.store.bot(provider, token), path[1], form)
            return self._json(200, {"ok": True, "result": result})
        except Refused as exc:
            return self._json(
                exc.code, {"ok": False, "error_code": exc.code, "description": exc.description}
            )
        except (ValueError, TypeError, KeyError) as exc:
            text = f"Bad Request: {type(exc).__name__}"
            return self._json(400, {"ok": False, "error_code": 400, "description": text})

    do_GET = do_POST = do_PATCH = do_DELETE = _serve  # noqa: N815 (the names http.server looks for)


def serve(port: int) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"store": Store()})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    options = argparse.ArgumentParser(description="Stand-in Bot API (tests only)")
    options.add_argument("--port", type=int, default=8039)
    chosen = options.parse_args()
    print(f"stand-in Bot API on http://127.0.0.1:{chosen.port}", flush=True)
    serve(chosen.port).serve_forever()
