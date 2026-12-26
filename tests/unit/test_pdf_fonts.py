"""A rendered document carries Core's own fonts; without them Persian falls back to DejaVu."""

import io

import pytest
from pypdf import PdfReader

from resana_core.services import documents


def _fonts(pdf: bytes) -> set[str]:
    found: set[str] = set()
    for page in PdfReader(io.BytesIO(pdf)).pages:
        for font in (page["/Resources"].get("/Font") or {}).values():
            found.add(str(font.get_object()["/BaseFont"]).split("+")[-1])
    return found


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text", "family"),
    [("مهندس نرم‌افزار در اصفهان", "Vazirmatn"), ("Software engineer", "Sora")],
)
async def test_documents_embed_our_own_fonts(text: str, family: str) -> None:
    fonts = _fonts(await documents.render_pdf(f"<html><body><p>{text}</p></body></html>"))
    assert any(name.startswith(family) for name in fonts), fonts
    assert not any("DejaVu" in name for name in fonts), fonts
