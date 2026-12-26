"""Exercise the router's speech boundary without an external provider."""

import httpx
import pytest

from resana_core.ai.catalog import Catalog
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.router import AiInvalidOutputError, ModelRouter
from resana_core.ai.state import MemoryState

pytestmark = pytest.mark.anyio


async def _speech(body: bytes) -> str:
    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/transcriptions"
        assert b"voice.wav" in request.content
        assert b"whisper-small" in request.content
        return httpx.Response(200, content=body)

    settings = AiLayerSettings(
        ai_transcription_url="http://speech.test/v1", ai_transcription_model="whisper-small"
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
        router = ModelRouter(settings, http, MemoryState(), Catalog.seed())
        text, model, _ = await router.transcribe(
            b"test",
            filename="voice.wav",
            content_type="audio/wav",
            language="fa",
            hint=None,
            product="tajrobe",
            org_id=None,
        )
        assert model == "whisper-small"
        return text


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b"<html>unavailable</html>",
        b"[]",
        b'{"text":null}',
        b'{"text":"   "}',
        b'{"text":42}',
        b'{"text":["private"]}',
        b'{"text":"..."}',
    ],
)
async def test_empty_and_malformed_transcripts_are_unavailable(body: bytes) -> None:
    with pytest.raises(AiInvalidOutputError):
        await _speech(body)


async def test_preserves_spoken_persian() -> None:
    assert await _speech('{"text":"  پرسش امروز چیست؟ "}'.encode()) == "پرسش امروز چیست؟"
