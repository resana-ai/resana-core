import asyncio
import codecs
import contextlib
import io
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Any

import structlog
from docx import Document
from jinja2 import TemplateError
from jinja2.sandbox import SandboxedEnvironment
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import outbox
from resana_core.errors import ProblemError
from resana_core.kit.text import normalize_email, normalize_phone, to_ascii_digits
from resana_core.models import Product, StoredFile
from resana_core.runtime import Runtime
from resana_core.services import ai, files
from resana_core.templating import web_env

log = structlog.get_logger(__name__)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Keep the entire country code and number. RTL text layers sometimes put
# the plus sign at the right edge. Never take ten digits out of a longer ID.
PHONE = re.compile(
    r"(?<![\w@+])(?P<dial>(?:\+98|0098|98)[ \t-]?|0)?"
    r"(?P<mobile>9\d{2}[ \t-]?\d{3}[ \t-]?\d{4})(?P<trailing>[ \t]*\+)?(?![\w@+])"
)
LINK = re.compile(
    r"https?://[^\s)>\]]+|(?:www\.)?(?:linkedin\.com|github\.com|gitlab\.com)/[^\s)>\]]+",
    re.IGNORECASE,
)
PERSIAN = re.compile(r"[؀-ۿ]")
FONTS = Path(__file__).resolve().parent.parent / "web" / "static" / "fonts"
# Only these go to an AI model; a contract, a payslip or an ID card is read here and stays here.
RESUME_KINDS = frozenset({"resume", "cv"})
RESUME_PROMPT = "prompts/core/resume_fields"
MIN_TEXT = 40
_PDFIUM = threading.Lock()


def _pdf_text(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data))
    return [(page.extract_text() or "").strip() for page in reader.pages[:30]]


def _docx_text(data: bytes) -> list[str]:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(dict.fromkeys(cells)))
    return ["\n".join(parts)]


RTF_TOKEN = re.compile(
    r"\\([a-z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)",
    re.IGNORECASE | re.DOTALL,
)
RTF_SKIPPED = frozenset(
    {
        "colortbl",
        "datastore",
        "filetbl",
        "fonttbl",
        "footer",
        "footerf",
        "footerl",
        "footerr",
        "generator",
        "header",
        "headerf",
        "headerl",
        "headerr",
        "info",
        "latentstyles",
        "listoverridetable",
        "listtable",
        "object",
        "pict",
        "revtbl",
        "rsidtbl",
        "stylesheet",
        "themedata",
        "xmlnstbl",
    }
)
RTF_TEXT = {
    "par": "\n",
    "line": "\n",
    "sect": "\n\n",
    "page": "\n\n",
    "tab": "\t",
    "emdash": "\u2014",
    "endash": "\u2013",
    "bullet": "\u2022",
    "lquote": "\u2018",
    "rquote": "\u2019",
    "ldblquote": "\u201c",
    "rdblquote": "\u201d",
}


def _codec(name: str) -> str:
    try:
        return codecs.lookup(name).name
    except LookupError:
        return "cp1252"


def _rtf_text(data: bytes) -> list[str]:
    out: list[str] = []
    groups: list[tuple[int, bool]] = []
    ignorable, unicode_skip, skip, codepage = False, 1, 0, "cp1252"
    for match in RTF_TOKEN.finditer(data.decode("latin-1")):
        word, arg, hexcode, symbol, brace, char = match.groups()
        if brace:
            skip = 0
            if brace == "{":
                groups.append((unicode_skip, ignorable))
            elif groups:
                unicode_skip, ignorable = groups.pop()
        elif symbol:
            skip = 0
            if symbol == "*":
                ignorable = True
            elif not ignorable and symbol in "{}\\~":
                out.append("\xa0" if symbol == "~" else symbol)
        elif word:
            skip = 0
            name = word.lower()
            if name in RTF_SKIPPED:
                ignorable = True
            elif name == "ansicpg" and arg:
                codepage = _codec(f"cp{arg}")
            elif ignorable:
                continue
            elif name in RTF_TEXT:
                out.append(RTF_TEXT[name])
            elif name == "uc" and arg:
                unicode_skip = int(arg)
            elif name == "u" and arg:
                out.append(chr(int(arg) % 65536))
                skip = unicode_skip
        elif hexcode or char:
            if skip:
                skip -= 1
            elif not ignorable:
                out.append(
                    bytes([int(hexcode, 16)]).decode(codepage, "replace") if hexcode else char
                )
    return ["".join(out).strip()]


def _ocr_images(images: list[bytes], command: str, languages: str) -> list[str]:
    out: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for index, image in enumerate(images):
            source = Path(tmp) / f"page-{index}.png"
            source.write_bytes(image)
            result = subprocess.run(
                [command, str(source), "stdout", "-l", languages, "--psm", "4"],
                capture_output=True,
                timeout=120,
                check=False,
            )
            out.append(result.stdout.decode("utf-8", errors="replace").strip())
    return out


def _pdf_images(data: bytes, limit: int = 8) -> list[bytes]:
    import pypdfium2

    images: list[bytes] = []
    with _PDFIUM, contextlib.closing(pypdfium2.PdfDocument(data)) as pdf:
        for index in range(min(len(pdf), limit)):
            with (
                contextlib.closing(pdf[index]) as page,
                contextlib.closing(page.render(scale=2.5)) as bitmap,
            ):
                buffer = io.BytesIO()
                bitmap.to_pil().save(buffer, format="PNG")
                images.append(buffer.getvalue())
    return images


def _layout_text(data: bytes, index: int) -> str:
    import pypdfium2

    with (
        _PDFIUM,
        contextlib.closing(pypdfium2.PdfDocument(data)) as pdf,
        contextlib.closing(pdf[index]) as page,
        contextlib.closing(page.get_textpage()) as text,
    ):
        if text.count_chars() > 30000:
            return ""
        return str(text.get_text_bounded())


def _layout_phone(data: bytes, pages: list[str]) -> str | None:
    if len(data) > 10 * 1024 * 1024:
        return None
    numbers = [
        (index, line.strip())
        for index, page in enumerate(pages[:8])
        for line in page[:30000].splitlines()
        if re.fullmatch("[۰-۹٠-٩]{11}", line.strip())
    ]
    if len(numbers) != 1:
        return None
    index, raw = numbers[0]
    digits = to_ascii_digits(raw)
    if not digits.endswith("90") or digits.startswith("09"):
        return None
    try:
        layout = _layout_text(data, index)
    except Exception:
        return None
    found = [
        to_ascii_digits(line.strip())
        for line in layout.splitlines()
        if re.fullmatch("[۰-۹٠-٩]{11}", line.strip())
    ]
    if found != [digits[::-1]]:
        return None
    return normalize_phone(found[0])


def ocr_available(rt: Runtime) -> bool:
    return bool(rt.settings.ocr_command and shutil.which(rt.settings.ocr_command))


def _contract_page(data: bytes, index: int, command: str, languages: str) -> str:
    """Recover a damaged contract text layer locally. Never guess the direction of a number."""
    import pypdfium2
    from PIL import ImageOps

    with (
        _PDFIUM,
        contextlib.closing(pypdfium2.PdfDocument(data)) as pdf,
        contextlib.closing(pdf[index]) as page,
    ):
        if max(page.get_size()) > 2400:
            return ""
        with contextlib.closing(page.render(scale=2.5)) as bitmap:
            image = bitmap.to_pil().convert("L")

    # The column detector can silently drop isolated right-aligned Persian lines.
    # Segment only simple pages with clear whitespace and keep narrow gaps inside
    # one line (for instance the dots on Arabic letters). Batch once per page.
    rows: list[list[int]] = []
    for y, ink in enumerate(image.point(lambda v: 255 if v < 200 else 0).getprojection()[1]):
        if ink:
            if not rows or y - rows[-1][1] > 7:
                rows.append([y, y])
            rows[-1][1] = y
    if not rows:
        return ""
    if len(rows) > 80 or any(end - start > 150 for start, end in rows):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return _ocr_images([buffer.getvalue()], command, languages)[0]

    with tempfile.TemporaryDirectory() as tmp:
        images = []
        for i, (start, end) in enumerate(rows):
            band = image.crop((0, start, image.width, end + 1))
            box = ImageOps.invert(band).getbbox()
            path = Path(tmp) / f"row-{i}.png"
            ImageOps.expand(band.crop(box), border=14, fill="white").save(path)
            images.append(str(path))
        manifest = Path(tmp) / "images.txt"
        manifest.write_text("\n".join(images) + "\n", encoding="utf-8")
        result = subprocess.run(
            [command, str(manifest), "stdout", "-l", languages, "--psm", "13"],
            capture_output=True,
            timeout=120,
            check=False,
        )
        if result.returncode:
            return ""
        return result.stdout.decode("utf-8").replace("\f", "\n").strip()


def extract_pages(
    rt: Runtime,
    data: bytes,
    content_type: str,
    source_encoding: str | None = None,
    *,
    kind: str | None = None,
) -> tuple[list[str], str]:
    """The text of each page, and how it was read. Text files are read in the encoding they
    arrived in (``source_encoding``: UTF-8, UTF-16 or Windows-1256)."""
    method = "text"
    if content_type == "application/pdf":
        pages = _pdf_text(data)
        if kind == "contract":
            # PyPDF can produce long NUL-filled strings with mirrored prices for
            # Chromium's Persian glyph runs. Character count alone misses these.
            broken = [i for i, page in enumerate(pages) if "\x00" in page or "\ufffd" in page]
            if broken:
                if not ocr_available(rt) or len(broken) > 8:
                    return [], "failed"
                for index in broken:
                    page = _contract_page(
                        data, index, str(rt.settings.ocr_command), rt.settings.ocr_languages
                    )
                    if not page.strip() or "\x00" in page or "\ufffd" in page:
                        return [], "failed"
                    pages[index] = page
                return pages, "ocr"
        if sum(len(p) for p in pages) < MIN_TEXT and ocr_available(rt):
            pages = _ocr_images(
                _pdf_images(data), str(rt.settings.ocr_command), rt.settings.ocr_languages
            )
            method = "ocr"
        return pages, method
    if content_type == files.DOCX:
        return _docx_text(data), method
    if content_type in ("application/rtf", "text/rtf"):
        return _rtf_text(data), method
    if content_type.startswith("image/"):
        if not ocr_available(rt):
            return [], "unsupported"
        return _ocr_images([data], str(rt.settings.ocr_command), rt.settings.ocr_languages), "ocr"
    if content_type.startswith("text/"):
        return [files.text_in(data, source_encoding, content_type)], method
    return [], "unsupported"


def contact_fields(pages: list[str]) -> dict[str, dict[str, Any]]:
    raw = "\n".join(pages)
    text = to_ascii_digits(raw)
    out: dict[str, dict[str, Any]] = {}
    emails = [e for e in (normalize_email(m.group(0)) for m in EMAIL.finditer(text)) if e]
    if emails:
        out["email"] = {"value": emails[0], "confidence": 0.98, "source": "pattern"}
    for match in PHONE.finditer(text):
        if match["trailing"] and (match["dial"] or "").rstrip(" \t-") != "98":
            continue
        if re.search(r"(?:\+|00)\d{1,3}[ \t-]+$", text[max(0, match.start() - 12) : match.start()]):
            continue
        if phone := normalize_phone("0" + match["mobile"]):
            # A right-to-left text layer can present an 11-digit local mobile
            # in either order. Preserve the observed value for human review.
            token = raw[match.start() : match.end()]
            digits = re.sub(r"[ \t-]", "", token)
            ambiguous = (
                match["dial"] == "0"
                and re.fullmatch("[۰-۹٠-٩]{11}", digits) is not None
                and (number := to_ascii_digits(digits)).endswith("90")
                and number != number[::-1]
            )
            out["phone"] = {
                "value": phone,
                "confidence": 0.6 if ambiguous else 0.95,
                "source": "pattern",
            }
            break
    links = sorted({m.group(0).rstrip(".,;") for m in LINK.finditer(text)})
    if links:
        out["links"] = {"value": links, "confidence": 0.97, "source": "pattern"}
    return out


def language_of(pages: list[str]) -> str | None:
    text = "".join(pages)
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    return "fa" if len(PERSIAN.findall(text)) / len(letters) > 0.3 else "en"


async def structured_fields(
    session: AsyncSession,
    rt: Runtime,
    pages: list[str],
    *,
    org_id: str | None,
    product: str,
    locale: str,
) -> dict[str, dict[str, Any]]:
    if not rt.llm.configured:
        return {}
    text = "\n\n".join(f"[page {i}]\n{p[:6000]}" for i, p in enumerate(pages, start=1))[:16000]
    try:
        result = await ai.run_prompt(
            rt,
            prompt_id=RESUME_PROMPT,
            payload={"text": text},
            product="core",
            org_id=org_id,
            locale=locale,
        )
    except ProblemError as exc:
        log.info("documents.fields_unavailable", reason=exc.code, product=product, org_id=org_id)
        return {}
    output = result["output"]
    fields: dict[str, dict[str, Any]] = {}
    for key in ("name", "headline", "city", "years_experience", "skills", "education", "languages"):
        item = output.get(key)
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        if value in (None, "", []):
            continue
        fields[key] = {
            "value": value,
            "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.0)))),
            "source": "ai",
            "model_version": result["model_version"],
        }
    return fields


READING = asyncio.Semaphore(2)  # one process reads two files at a time; the others wait
READ_SECONDS = 25
UNPACKED = 60_000_000  # a small Word file may unpack to very much


def _readable(data: bytes, content_type: str) -> list[str]:
    if content_type == files.DOCX:
        with zipfile.ZipFile(io.BytesIO(data)) as box:
            if sum(part.file_size for part in box.infolist()) > UNPACKED:
                raise ValueError("the unpacked file is too large")
        return _docx_text(data)
    return _pdf_text(data)


async def text_only(rt: Runtime, data: bytes, declared: str) -> list[str]:
    """The text of a PDF or Word file, by page. Nothing is stored, recorded or sent to a model."""
    content_type = files.sniff(data, declared)
    if content_type not in ("application/pdf", files.DOCX):
        raise ProblemError(415, "unsupported_type", "only PDF and Word (DOCX) files can be read")
    if (await files.scan_bytes(rt, data))["verdict"] == "infected":
        raise ProblemError(422, "infected", "the malware scanner refused this file")
    async with READING:
        try:
            pages = await asyncio.wait_for(
                asyncio.to_thread(_readable, data, content_type), READ_SECONDS
            )
        except Exception as exc:  # damaged, locked with a password, or too slow to read
            log.warning("documents.text_failed", error=type(exc).__name__)
            raise ProblemError(422, "unreadable", "the file could not be read") from exc
    return [re.sub(r"[ \t]+", " ", p).strip() for p in pages]


async def parse(
    session: AsyncSession,
    rt: Runtime,
    stored: StoredFile,
    *,
    product: str,
    locale: str = "en",
    kind: str = "resume",
) -> dict[str, Any]:
    if stored.scan_status in ("queued", "awaiting_upload"):
        raise ProblemError(409, "scan_pending", "the file is still being scanned")
    data = await files.read(rt, stored)
    try:
        pages, method = await asyncio.to_thread(
            extract_pages, rt, data, stored.content_type, stored.source_encoding, kind=kind
        )
    except Exception as exc:
        log.warning("documents.extract_failed", file_id=stored.id, error=str(exc)[:200])
        pages, method = [], "failed"
    pages = [re.sub(r"[ \t]+", " ", p).strip() for p in pages]
    if not "".join(pages).strip():
        await outbox.emit(
            session,
            "core.document.parsed",
            key=stored.id,
            org_id=stored.org_id,
            data={"file_id": stored.id, "status": "failed", "product": product},
        )
        return {
            "document_id": stored.id,
            "file_id": stored.id,
            "kind": kind,
            "status": "failed",
            "pages": [],
            "text": "",
            "fields": {},
            "language": None,
            "method": method,
        }
    fields = contact_fields(pages)
    if kind in RESUME_KINDS:
        if (
            method == "text"
            and stored.content_type == "application/pdf"
            and "phone" not in fields
            and (phone := await asyncio.to_thread(_layout_phone, data, pages))
        ):
            fields["phone"] = {"value": phone, "confidence": 0.65, "source": "pdf-layout"}
        fields.update(
            await structured_fields(
                session, rt, pages, org_id=stored.org_id, product=product, locale=locale
            )
        )
    await outbox.emit(
        session,
        "core.document.parsed",
        key=stored.id,
        org_id=stored.org_id,
        data={"file_id": stored.id, "status": "parsed", "product": product, "method": method},
    )
    return {
        "document_id": stored.id,
        "file_id": stored.id,
        "kind": kind,
        "status": "parsed",
        "pages": pages,
        "text": "\n\n".join(pages),
        "fields": fields,
        "language": language_of(pages),
        "method": method,
    }


BASE_CSS = """
@page { size: A4; margin: 22mm 18mm; @bottom-center { content: counter(page) " / " counter(pages); font-size: 9pt; color: #8A8FA3; } }
@font-face { font-family: Vazirmatn; src: url('%(fa)s') format('woff2'); }
@font-face { font-family: Sora; src: url('%(en)s') format('woff2'); }
html { font-family: Vazirmatn, Sora, sans-serif; font-size: 11pt; color: #0B1020; line-height: 1.85; }
h1, h2, h3 { line-height: 1.4; }
table { border-collapse: collapse; width: 100%%; }
td, th { border: 1px solid #E7E2D8; padding: 6pt 8pt; text-align: start; }
"""


def _local_fetcher() -> Any:
    from weasyprint.urls import URLFetcher

    class LocalOnly(URLFetcher):  # type: ignore[misc]
        """Product HTML may only use inline data and Core's own fonts: no network fetches."""

        def fetch(self, url: str, headers: dict[str, str] | None = None) -> Any:
            if url.startswith("data:") or url.startswith(FONTS.as_uri()):
                return super().fetch(url, headers)
            raise ValueError(f"{url[:60]} is not loaded: documents render offline")

    return LocalOnly(allowed_protocols=("data", "file"))


def _render_pdf(html: str) -> bytes:
    from weasyprint import CSS, HTML
    from weasyprint.text.fonts import FontConfiguration

    fetcher = _local_fetcher()
    fonts = FontConfiguration()  # shared: @font-face counts only where both sides know it
    css = CSS(
        string=BASE_CSS
        % {
            "fa": (FONTS / "Vazirmatn-Arabic.woff2").as_uri(),
            "en": (FONTS / "Sora-Latin.woff2").as_uri(),
        },
        url_fetcher=fetcher,
        font_config=fonts,
    )
    page = HTML(string=html, base_url=str(FONTS), url_fetcher=fetcher)
    return bytes(page.write_pdf(stylesheets=[css], font_config=fonts))


async def render_pdf(html: str) -> bytes:
    if not html.strip():
        raise ProblemError(422, "validation_error", "html is required")
    return await asyncio.to_thread(_render_pdf, html)


_doc_env = SandboxedEnvironment(autoescape=True)


async def html_for(
    session: AsyncSession,
    *,
    product: str,
    html: str | None,
    template: str | None,
    data: dict[str, Any],
    title: str | None,
    locale: str,
) -> tuple[str, str]:
    """The HTML to render and its title: the caller's own ``html``, the product's manifest
    template (``documents:``), or Core's generic layout of ``data`` when none is declared."""
    if html:
        return html, (title or "document")
    if not template:
        raise ProblemError(422, "validation_error", "send html or a template")
    meta = await session.get(Product, product)
    declared: dict[str, Any] = dict((meta.manifest or {}).get("documents") or {}) if meta else {}
    spec = declared.get(template) or declared.get(template.removeprefix(f"{product}."))
    rtl = locale == "fa"
    if spec:
        names = spec.get("title") or {}
        heading = str(
            title or names.get(locale) or names.get("en") or data.get("title") or template
        )
        try:
            body = _doc_env.from_string(str(spec["html"])).render(
                **data, locale=locale, rtl=rtl, title=heading
            )
        except TemplateError as exc:
            raise ProblemError(
                422, "template_error", f"{template} could not be rendered: {exc}"
            ) from exc
        return body, heading
    heading = str(title or data.get("title") or template)
    body = web_env.get_template("documents/generic.html").render(
        title=heading,
        rtl=rtl,
        sections=_sections(data),
    )
    return body, heading


def _sections(data: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key, value in data.items():
        if key == "title" or value in (None, "", [], {}):
            continue
        label = str(key).replace("_", " ").strip().capitalize()
        if isinstance(value, dict):
            out.append({"label": label, "rows": [(str(k), str(v)) for k, v in value.items()]})
        elif isinstance(value, list):
            rows = [
                " · ".join(f"{v}" for v in item.values()) if isinstance(item, dict) else str(item)
                for item in value
            ]
            out.append({"label": label, "items": rows})
        else:
            out.append({"label": label, "text": str(value)})
    return out


async def render(
    session: AsyncSession, rt: Runtime, *, html: str, title: str, org_id: str | None, product: str
) -> dict[str, Any]:
    if not html.strip():
        raise ProblemError(422, "validation_error", "html is required")
    pdf = await asyncio.to_thread(_render_pdf, html)
    safe = re.sub(r"[^\w؀-ۿ -]+", "", title).strip()[:80] or "document"
    stored = await files.store_bytes(
        session,
        rt,
        org_id=org_id,
        product=product,
        name=f"{safe}.pdf",
        content_type="application/pdf",
        data=pdf,
    )
    await outbox.emit(
        session,
        "core.document.rendered",
        key=stored.id,
        org_id=org_id,
        data={"file_id": stored.id, "product": product},
    )
    return {
        "document_id": stored.id,
        "file_id": stored.id,
        "url": files.signed_url(rt, stored.id, 3600),
        "sha256": stored.sha256,
        "content_type": "application/pdf",
        "size": stored.size,
    }
