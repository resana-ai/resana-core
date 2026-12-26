"""The stand-in Bot API speaks what Core's own client expects. It says nothing about the real
Telegram or Bale."""

import base64
import importlib.util
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest

from resana_core.providers.messengers import BotApi, EitaaApi, MessengerError

pytestmark = pytest.mark.anyio


@pytest.fixture
def base() -> Iterator[str]:
    path = Path(__file__).parents[1] / "stand_in_bot_api.py"
    spec = importlib.util.spec_from_file_location("stand_in_bot_api", path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["stand_in_bot_api"] = module  # dataclasses look the module up
    spec.loader.exec_module(module)
    server = module.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@pytest.mark.parametrize("provider", ["telegram", "bale"])
async def test_messages_updates_and_presses(
    base: str, http: httpx.AsyncClient, provider: str
) -> None:
    bot = BotApi(http, provider, f"{base}/{provider}", "1:one")
    other = BotApi(http, provider, f"{base}/{provider}", "2:two")
    assert (await bot.me()).username != (await other.me()).username
    named = {"provider": provider, "token": "1:one"}

    sent = await bot.send("4242", "سلام", buttons=[[{"text": "بله", "data": "yes"}]])
    await bot.edit("4242", sent, "سلام دوباره", button=None)
    kept = (await http.get(f"{base}/_sent", params={**named, "chat_id": "4242"})).json()["result"]
    assert [m["text"] for m in kept] == ["سلام دوباره"]
    assert (await http.get(f"{base}/_sent", params={**named, "token": "2:two"})).json()[
        "result"
    ] == []

    message = {"message": {"chat": {"id": 4242, "type": "private"}, "text": "/jobs"}}
    posted = await http.post(f"{base}/_update", json={**named, "update": message})
    [update] = await bot.get_updates(0, hold=0)
    assert update["update_id"] == posted.json()["update_id"]
    assert await other.get_updates(0, hold=0) == []
    assert await bot.get_updates(update["update_id"] + 1, hold=0) == []  # confirmed

    await bot.answer_callback("press-1", text="ok", show_alert=False, cache_time=0)
    answers = (await http.get(f"{base}/_answers", params=named)).json()["result"]
    assert answers[0]["callback_query_id"] == "press-1"


async def test_refusals_look_like_the_real_ones(base: str, http: httpx.AsyncClient) -> None:
    bot = BotApi(http, "telegram", f"{base}/telegram", "1:one")
    named = {"provider": "telegram", "token": "1:one"}
    await http.post(f"{base}/_block", json={**named, "chat_id": 7})
    with pytest.raises(MessengerError) as blocked:
        await bot.send("7", "hello")
    assert (blocked.value.code, blocked.value.permanent) == ("bot_not_allowed", True)
    with pytest.raises(MessengerError) as gone:
        await BotApi(http, "telegram", f"{base}/telegram", "1:revoked").me()
    assert gone.value.code == "invalid_token"
    with pytest.raises(MessengerError) as long:
        await bot.send("8", "x", buttons=None, params={"text": "x" * 4097})
    assert long.value.code == "bad_request"
    await bot.set_webhook("http://127.0.0.1:9/none", secret_token="s")
    with pytest.raises(MessengerError):
        await bot.get_updates(0, hold=0)


async def test_files_and_eitaa(base: str, http: httpx.AsyncClient) -> None:
    named = {"provider": "telegram", "token": "1:one"}
    data = base64.b64encode(b"voice").decode()
    made = await http.post(f"{base}/_file", json={**named, "name": "note.ogg", "base64": data})
    found = await http.post(
        f"{base}/telegram/bot1:one/getFile", json={"file_id": made.json()["file_id"]}
    )
    path = found.json()["result"]["file_path"]
    assert (await http.get(f"{base}/telegram/file/bot1:one/{path}")).content == b"voice"
    assert (await http.get(f"{base}/telegram/file/bot2:two/{path}")).status_code == 404
    eitaa = EitaaApi(http, f"{base}/eitaa", "3:three")
    posted = await eitaa.post("@channel", "سلام", username="channel", button=None)
    assert posted.remote_id == "1"
