"""Which files an AI model may read: a résumé, and nothing else a product sends to be parsed."""

from types import SimpleNamespace
from typing import Any

import pytest

from resana_core.services import documents

TEXT = b"Agreement between the parties. Write to legal@example.com about clause 4."


async def _parse(monkeypatch: pytest.MonkeyPatch, kind: str | None) -> tuple[dict[str, Any], int]:
    calls: list[Any] = []

    async def read(*_: Any) -> bytes:
        return TEXT

    async def nothing(*_: Any, **__: Any) -> None:
        return None

    async def prompt(*args: Any, **kw: Any) -> dict[str, Any]:
        calls.append(kw)
        name = {"value": "Sara Moradi", "confidence": 0.9}
        return {"output": {"name": name}, "model_version": "stand-in"}

    monkeypatch.setattr(documents.files, "read", read)
    monkeypatch.setattr(documents.outbox, "emit", nothing)
    monkeypatch.setattr(documents.ai, "run_prompt", prompt)
    stored: Any = SimpleNamespace(
        id="file_1",
        org_id="org_1",
        scan_status="clean",
        content_type="text/plain",
        source_encoding=None,
    )
    rt: Any = SimpleNamespace(llm=SimpleNamespace(configured=True), settings=SimpleNamespace())
    more = {} if kind is None else {"kind": kind}
    parsed = await documents.parse(None, rt, stored, product="separ", **more)  # type: ignore[arg-type]
    return parsed, len(calls)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind", ["contract", "payslip", "national_card", "degree", "job", "something-new", ""]
)
async def test_other_documents_make_no_model_call(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    parsed, calls = await _parse(monkeypatch, kind)
    assert calls == 0
    assert parsed["status"] == "parsed"
    assert "clause 4" in parsed["pages"][0]
    assert parsed["fields"]["email"]["value"] == "legal@example.com"
    assert "name" not in parsed["fields"]


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["resume", "cv", None])
async def test_a_resume_is_still_read_by_the_model(
    monkeypatch: pytest.MonkeyPatch, kind: str | None
) -> None:
    parsed, calls = await _parse(monkeypatch, kind)
    assert calls == 1
    assert parsed["fields"]["name"]["value"] == "Sara Moradi"
