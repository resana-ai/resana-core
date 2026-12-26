"""A malformed contract layer is never used as a source of money or working hours."""

import io
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfWriter

from resana_core.services import documents

BROKEN = "داردرارق ۸۱ ﺣﻘﻮﻕ\x00" * 5
CORRECT = "حقوق ماهانه ۱۸ میلیون تومان است.\nساعت کار هفتگی ۴۰ ساعت است."
PDF = "application/pdf"


def _runtime() -> Any:
    return SimpleNamespace(
        settings=SimpleNamespace(ocr_command="test-ocr", ocr_languages="fas+eng")
    )


@pytest.mark.parametrize("invalid", [BROKEN, "A" * 90 + "\ufffd"])
def test_contract_damaged_layer_only(monkeypatch: pytest.MonkeyPatch, invalid: str) -> None:
    before, after = "A. Monthly pay 123", "C. Signatures"
    monkeypatch.setattr(documents, "_pdf_text", lambda _: [before, invalid, after])
    monkeypatch.setattr(documents, "ocr_available", lambda _: True)

    def recover(data: bytes, index: int, command: str, languages: str) -> str:
        assert (data, index, command, languages) == (b"PDF", 1, "test-ocr", "fas+eng")
        return CORRECT

    monkeypatch.setattr(documents, "_contract_page", recover)
    assert documents.extract_pages(_runtime(), b"PDF", PDF, kind="contract") == (
        [before, CORRECT, after],
        "ocr",
    )


@pytest.mark.parametrize("fallback", [None, "", " \n", BROKEN, "\ufffd"])
def test_refuse_unrecoverable_contract(
    monkeypatch: pytest.MonkeyPatch, fallback: str | None
) -> None:
    monkeypatch.setattr(documents, "_pdf_text", lambda _: ["Valid cover", BROKEN])
    monkeypatch.setattr(documents, "ocr_available", lambda _: fallback is not None)

    def recover(*_: Any) -> str:
        assert fallback is not None
        return fallback

    monkeypatch.setattr(documents, "_contract_page", recover)
    assert documents.extract_pages(_runtime(), b"PDF", PDF, kind="contract") == ([], "failed")


def test_cap_damaged_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(documents, "_pdf_text", lambda _: [BROKEN] * 9)
    monkeypatch.setattr(documents, "ocr_available", lambda _: True)
    assert documents.extract_pages(_runtime(), b"PDF", PDF, kind="contract") == ([], "failed")


@pytest.mark.parametrize("kind", ["resume", "cv", None])
def test_resume_path_unchanged(monkeypatch: pytest.MonkeyPatch, kind: str | None) -> None:
    monkeypatch.setattr(documents, "_pdf_text", lambda _: [BROKEN])
    assert documents.extract_pages(_runtime(), b"PDF", PDF, kind=kind) == ([BROKEN], "text")


def test_normal_farsi_contract_uses_native_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(documents, "_pdf_text", lambda _: [CORRECT])
    assert documents.extract_pages(_runtime(), b"PDF", PDF, kind="contract") == ([CORRECT], "text")


@pytest.mark.parametrize("failed", [True, False])
def test_ocr_keeps_row_order_and_uses_one_local_process(
    monkeypatch: pytest.MonkeyPatch, failed: bool
) -> None:
    page = Image.new("L", (200, 180), "white")
    page.paste(0, (20, 20, 160, 40))
    page.paste(0, (50, 110, 160, 130))
    stream = io.BytesIO()
    page.save(stream, format="PDF")
    manifests = []

    def batch(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        assert cmd[0] == "test-ocr"
        assert cmd[2:] == ["stdout", "-l", "fas+eng", "--psm", "13"]
        assert kwargs["timeout"] == 120
        manifests.append(Path(cmd[1]))
        first, second = manifests[0].read_text().splitlines()
        with Image.open(first) as a, Image.open(second) as b:
            assert a.width > b.width
        return SimpleNamespace(returncode=int(failed), stdout=CORRECT.replace("\n", "\f").encode())

    monkeypatch.setattr(subprocess, "run", batch)
    actual = documents._contract_page(stream.getvalue(), 0, "test-ocr", "fas+eng")
    assert actual == ("" if failed else CORRECT)
    assert len(manifests) == 1
    assert not manifests[0].exists()


def test_oversized_contract_page_skips_render() -> None:
    pdf = PdfWriter()
    pdf.add_blank_page(width=2401, height=10)
    stream = io.BytesIO()
    pdf.write(stream)
    assert documents._contract_page(stream.getvalue(), 0, "test-ocr", "fas+eng") == ""
