"""Reflect only the dated study topic that was approved or explicitly declined."""

from datetime import date
from typing import Any, TypeGuard
from unicodedata import category
from uuid import UUID

from resana_core.i18n import Translator

type _Pair = tuple[dict[str, Any], dict[str, Any]]


def _id(value: Any) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def _label(value: Any) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 140
        and value == value.strip()
        and all(c == "\u200c" or category(c)[0] in "LMN" or c in " -_+.,،()" for c in value)
    )


def _complete(result: dict[str, Any]) -> bool:
    return not any(result.get(k) for k in ("cut", "truncated", "more", "next", "shown"))


def _gateway(payload: dict[str, Any], tool: str, kind: str, status: str) -> bool:
    outcome = payload.get("outcome")
    return (
        isinstance(outcome, dict)
        and payload.get("tool_class") == kind
        and isinstance(payload.get("tool_call_id"), str)
        and bool(payload["tool_call_id"])
        and all(
            part.get("tool") == tool and part.get("status") == status and _complete(part)
            for part in (payload, outcome)
        )
    )


def _confirmed(row: dict[str, Any], before: dict[str, Any], title: str, due: str) -> bool:
    if row.get("id") != before["id"] or row.get("name") != before["name"]:
        return False
    items = row.get("topics")
    if not isinstance(items, list) or not all(isinstance(t, dict) for t in items):
        return False
    candidates = [t for t in items if t.get("title") == title and t.get("due_on") == due]
    if len(candidates) != 1:
        return False
    topic = candidates[0]
    return (
        _id(topic.get("id"))
        and topic.get("url") is None
        and all(t.get("id") != topic["id"] for t in before["topics"])
    )


def study_topic(locale: str | None, lookup: _Pair, action: _Pair) -> str | None:
    """Use the exact ISO day and the verified group, never a guessed calendar conversion."""
    query, read = lookup
    args, write = action
    target, title, due = args.get("group_id"), args.get("title"), args.get("due_on")
    if (
        query.keys() - {"part"}
        or type(query.get("part", 1)) is not int
        or query.get("part", 1) != 1
        or args.keys() - {"group_id", "title", "due_on", "url"}
        or args.get("url") is not None
        or not _id(target)
        or not _label(title)
        or not isinstance(due, str)
        or len(due) != 10
    ):
        return None
    try:
        if date.fromisoformat(due).isoformat() != due:
            return None
    except ValueError:
        return None

    status = write.get("status")
    if (
        status not in ("ok", "rejected")
        or not _gateway(read, "masir.list_study_groups", "read", "ok")
        or not _gateway(write, "masir.add_group_topic", "outward", status)
        or not isinstance(write.get("approval_id"), str)
        or not write["approval_id"].strip()
        or write["approval_id"] != write["outcome"].get("approval_id")
        or write["tool_call_id"] == read["tool_call_id"]
    ):
        return None
    found = read["outcome"].get("result")
    if not isinstance(found, dict) or found.get("status") != "ok" or not _complete(found):
        return None
    groups = found.get("result")
    if not isinstance(groups, list) or not all(isinstance(g, dict) for g in groups):
        return None
    matches = [g for g in groups if g.get("id") == target]
    if len(matches) != 1:
        return None
    group = matches[0]
    topics = group.get("topics")
    if (
        group.get("organiser") is not True
        or not _label(group.get("name"))
        or not _complete(group)
        or not isinstance(topics, list)
        or any(
            not isinstance(t, dict)
            or not _id(t.get("id"))
            or (t.get("title") == title and t.get("due_on") == due)
            for t in topics
        )
    ):
        return None

    change = write["outcome"].get("result")
    if status == "rejected":
        if change is not None:
            return None
        key = "agents.masir_topic_declined"
    else:
        if (
            not isinstance(change, dict)
            or change.get("status") != "ok"
            or not _complete(change)
            or not isinstance(change.get("result"), dict)
            or not _complete(change["result"])
            or not _confirmed(change["result"], group, title, due)
        ):
            return None
        key = "agents.masir_topic_added"
    return Translator("fa" if locale == "fa" else "en")(
        key, group=group["name"], topic=title, date=due
    )
