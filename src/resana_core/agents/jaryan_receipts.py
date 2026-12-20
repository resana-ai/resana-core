"""Exact answers for a person's complete list of open saved jobs, independent of applications."""

import re
from typing import Any
from uuid import UUID

from resana_core.models.agents import AgentRun

SAVED = "jaryan.list_saved_jobs"
_UNRELATED = {"jaryan.count_applications", "jaryan.list_tracked_applications"}

_EN = re.compile(
    r"(?:which open jobs have i saved in jaryan[?]? (?:give|show) me each title and (?:employer|company)"
    r"|(?:show|list)(?: me)? (?:the )?titles and (?:employers|companies) (?:of|for) my (?:open saved|saved open) jobs in jaryan)"
    r"[.?!]?"
)
_FA = re.compile(
    r"(?:در جریان چه شغل هایی ذخیره کرده ام[؟?]? عنوان و نام شرکت را (?:بیاور|نشان بده)"
    r"|عنوان و نام (?:شرکت|کارفرما) (?:برای )?شغل های (?:باز|فعال) ذخیره شده ام در جریان را (?:بیاور|نشان بده))"
    r"[.؟?]?"
)


def request(run: AgentRun, message: dict[str, Any]) -> str | None:
    """Only a self-request in the private assistant. Never infer filters from other turns."""
    if (
        run.agent != "resana.talent_copilot"
        or not run.private
        or not run.requested_by
        or run.requested_by != run.on_behalf_of
        or run.input.get("playbook")
        or "guidance" in run.input
        or message.get("author") == "playbook"
    ):
        return None
    text = message.get("content")
    if not isinstance(text, str) or len(text) > 240:
        return None
    q = " ".join(text.casefold().replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").split())
    if _EN.fullmatch(q) or _FA.fullmatch(q):
        locale = run.input.get("locale")
        if locale in ("fa", "en"):
            return str(locale)
        return "fa" if _FA.fullmatch(q) else "en"
    return None


def _limit(args: Any) -> int | None:
    if (
        not isinstance(args, dict)
        or args.keys() - {"limit", "cursor", "status"}
        or args.get("cursor") is not None
        or args.get("status", "open") != "open"
    ):
        return None
    size = args.get("limit", 20)
    return size if type(size) is int and 1 <= size <= 20 else None


def scope_reads(
    run: AgentRun, message: dict[str, Any], calls: list[dict[str, Any]], offered_reads: set[str]
) -> list[dict[str, Any]]:
    """Do not open the application tracker to answer a saved-job question.

    Do not introduce a tool, change arguments or reinterpret a mixed request.
    Keep the model's original call ID. Record omitted tool names in the assistant step.
    """
    if len(calls) < 2 or not request(run, message):
        return calls
    selected = []
    for call in calls:
        name = call.get("name")
        if name not in offered_reads or call.get("error"):
            return calls
        if name == SAVED and _limit(call.get("arguments")) is not None:
            selected.append(call)
        elif name not in _UNRELATED:
            return calls
    return selected if len(selected) == 1 else calls


def _label(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value == value.strip()
        and re.fullmatch(r"[\wآ-ی][\wآ-ی\u200c .()،,+#&'-]{0,159}", value) is not None
        and not re.search(r"\w\.[a-zA-Z]{2,}\b", value)
    )


def answer(
    run: AgentRun, message: dict[str, Any], arguments: dict[str, Any], payload: dict[str, Any]
) -> str | None:
    locale = request(run, message)
    limit = _limit(arguments)
    outcome = payload.get("outcome")
    if (
        not locale
        or not limit
        or payload.get("tool") != SAVED
        or payload.get("tool_class") != "read"
        or payload.get("status") != "ok"
        or not payload.get("tool_call_id")
        or not isinstance(outcome, dict)
        or outcome.get("status") != "ok"
        or outcome.get("tool") != SAVED
    ):
        return None
    result = outcome.get("result")
    if (
        not isinstance(result, dict)
        or result.get("next_cursor", False) is not None
        or any(
            part.get(key)
            for part in (payload, outcome, result)
            for key in ("cut", "truncated", "more", "has_more")
        )
    ):
        return None
    total = result.get("total")
    rows = result.get("items")
    if (
        type(total) is not int
        or not isinstance(rows, list)
        or len(rows) != total
        or total > limit
        or result.get("shown") != (f"1-{total} of {total}" if total else "0 of 0")
    ):
        return None
    if not rows:
        return (
            "در جریان شغل بازی در فهرست ذخیره‌شده‌های شما نیست."
            if locale == "fa"
            else "You have no open saved jobs in Jaryan."
        )
    seen = set()
    lines = []
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != "open":
            return None
        key = row.get("job_id")
        if not isinstance(key, str) or key in seen:
            return None
        try:
            if str(UUID(key)) != key:
                return None
        except ValueError:
            return None
        if not _label(row.get("title")) or not _label(row.get("employer")):
            return None
        seen.add(key)
        lines.append(f"{row['title']} — {row['employer']}")
    title = "شغل‌های باز ذخیره‌شده در جریان" if locale == "fa" else "Open jobs you saved in Jaryan"
    return "\n".join([title, *lines])
