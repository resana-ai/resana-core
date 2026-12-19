"""A short public job preview. No user uploads, shell commands or remote speech provider."""

import asyncio
import io
import re
import shutil
import subprocess
import wave

_slots = asyncio.Semaphore(2)


def available() -> bool:
    return shutil.which("espeak-ng") is not None


def _render(text: str, language: str) -> bytes:
    # Plain stdin only. Strip controls and phoneme escapes, and bound the audio duration.
    plain = re.sub(r"[\[\]<>\x00-\x1f]", " ", text[:500])
    binary = shutil.which("espeak-ng")
    if not binary:
        raise FileNotFoundError("espeak-ng")
    result = subprocess.run(  # noqa: S603 - text travels only on stdin
        [binary, "-v", "fa" if language == "fa" else "en", "-s", "155", "--stdin", "--stdout"],
        input=plain.encode(),
        capture_output=True,
        check=True,
        timeout=6,
    )
    # The streaming WAV header declares a placeholder length. Rebuild it for seeking.
    with wave.open(io.BytesIO(result.stdout)) as src:
        output = io.BytesIO()
        with wave.open(output, "wb") as dest:
            dest.setnchannels(src.getnchannels())
            dest.setsampwidth(src.getsampwidth())
            dest.setframerate(src.getframerate())
            dest.writeframes(src.readframes(src.getframerate() * 60))
    return output.getvalue()


async def preview(text: str, language: str) -> bytes | None:
    if _slots.locked() or not text.strip():
        return None
    async with _slots:
        try:
            return await asyncio.to_thread(_render, text, language)
        except subprocess.SubprocessError, OSError, wave.Error, EOFError:
            return None
