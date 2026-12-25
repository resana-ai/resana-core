"""``POST /documents/text``: the chat page reads a PDF or Word file and Core keeps nothing of it."""

import io
import secrets
import zipfile
from typing import Any

import pytest
from docx import Document
from harness import Core, new_org, sign_up
from sqlalchemy import func, select

from resana_core.models import StoredFile
from resana_core.services import documents, files

PATH = "/platform/v1/documents/text"


def word(text: str) -> bytes:
    paper = Document()
    paper.add_paragraph(text)
    buffer = io.BytesIO()
    paper.save(buffer)
    return buffer.getvalue()


async def _sender(core: Core) -> dict[str, str]:
    person = await sign_up(core, "Reader")
    org = await new_org(core, person, f"Readers {secrets.token_hex(3)}")
    return dict(person.auth(org))


async def _send(core: Core, headers: dict[str, str], data: bytes, name: str = "a.docx") -> Any:
    return await core.http.post(
        PATH, files={"file": (name, data, "application/octet-stream")}, headers=headers
    )


async def test_a_word_file_is_read_and_not_kept(core: Core) -> None:
    headers = await _sender(core)
    async with core.rt.sessionmaker() as session:
        before = await session.scalar(select(func.count()).select_from(StoredFile))
    res = await _send(core, headers, word("طراح ارشد محصول"))
    assert res.status_code == 200, res.text
    assert res.json() == {"text": "طراح ارشد محصول", "pages": 1, "truncated": False}
    long = await _send(core, headers, word("a" * 13_000))
    assert long.json()["truncated"] is True
    assert len(long.json()["text"]) == 12_000
    async with core.rt.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(StoredFile)) == before


async def test_what_cannot_be_read_is_refused(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    headers = await _sender(core)
    assert (await core.http.post(PATH, files={"file": ("a.docx", word("x"))})).status_code == 401
    # what the file holds decides, not its name
    assert (await _send(core, headers, b"plain text")).status_code == 415
    assert (await _send(core, headers, b"%PDF-1.7 broken", "a.pdf")).status_code == 422
    assert (await _send(core, headers, b"%PDF-" + b"0" * 5_000_000, "a.pdf")).status_code == 413

    monkeypatch.setattr(documents, "UNPACKED", 1000)
    assert (await _send(core, headers, word("x"))).status_code == 422
    monkeypatch.undo()

    async def infected(*_: Any) -> dict[str, Any]:
        return {"verdict": "infected", "signature": "Test", "engine": "test"}

    monkeypatch.setattr(files, "scan_bytes", infected)
    assert (await _send(core, headers, word("x"))).status_code == 422


async def test_one_person_cannot_send_files_without_end(core: Core) -> None:
    headers = await _sender(core)
    codes = [(await _send(core, headers, b"plain")).status_code for _ in range(13)]
    assert codes == [415] * 12 + [429]


def test_a_word_file_made_to_unpack_without_end_is_not_opened() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as box:
        box.writestr("word/document.xml", b"0" * (documents.UNPACKED + 1))
    with pytest.raises(ValueError, match="too large"):
        documents._readable(buffer.getvalue(), files.DOCX)
