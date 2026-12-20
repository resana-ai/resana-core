import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from resana_core.i18n import Translator
from resana_core.kit.links import web_url
from resana_core.services.event_names import (
    action_label,
    event_label,
    product_label,
    tool_label,
)

_ROOT = Path(__file__).parent

web_env = Environment(
    loader=FileSystemLoader(_ROOT / "web" / "templates"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
    enable_async=False,
)


def _avatar_class(user_id: str | None) -> str:
    if not user_id:
        return "av-x"
    return f"av-{int(hashlib.sha256(user_id.encode()).hexdigest(), 16) % 8}"


def _initial(name: str | None) -> str:
    cleaned = (name or "").strip()
    return cleaned[:1].upper() if cleaned else "?"


# An external MCP server can be in the registry without shipping its own static mark.
web_env.globals["product_icons"] = frozenset(
    file.name.removesuffix("-icon.svg") for file in (_ROOT / "web/static/img").glob("*-icon.svg")
)
web_env.globals["avatar_class"] = _avatar_class
web_env.globals["event_label"] = event_label
web_env.globals["product_label"] = product_label
web_env.globals["action_label"] = action_label
web_env.globals["tool_label"] = tool_label
web_env.filters["initial"] = _initial
web_env.filters["fromiso"] = datetime.fromisoformat


def _allows(org: Any, role: str | None) -> Callable[[str], bool]:
    """``org|allows(role)`` in a template: may this role open the named workspace area?"""
    from resana_core.services import access

    return lambda area: access.allowed(org, role, area)


web_env.filters["allows"] = _allows
web_env.filters["web_url"] = web_url

email_env = Environment(
    loader=FileSystemLoader(_ROOT / "emails"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


@dataclass(slots=True)
class EmailContent:
    subject: str
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    code: str | None = None
    button: tuple[str, str] | None = None
    footnote: str | None = None
    org_name: str | None = None
    preformatted: str | None = None


def render_email(content: EmailContent, t: Translator, *, brand: str) -> tuple[str, str]:
    context: dict[str, Any] = {
        "c": content,
        "t": t,
        "dir": t.dir,
        "lang": t.locale,
        "brand": brand,
    }
    html = email_env.get_template("layout.html").render(**context)
    lines = [content.heading, ""]
    if content.preformatted:
        lines += [content.preformatted, ""]
    lines += [*content.paragraphs]
    if content.code:
        lines += ["", t.num(content.code) if t.locale == "fa" else content.code, ""]
    if content.button:
        lines += ["", f"{content.button[0]}: {content.button[1]}"]
    if content.footnote:
        lines += ["", content.footnote]
    lines += ["", "—", brand]
    return "\n".join(lines).strip() + "\n", html
