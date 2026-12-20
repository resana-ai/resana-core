"""The small, private view the reading-progress playbook may store in Core."""

from typing import Any

TOOL = "masir.list_my_library"
UNAVAILABLE = "Open your library in Masir. A progress-only report is unavailable."


def progress(value: Any, part: int) -> dict[str, Any] | None:
    """Ignore extra product fields before the tool ledger or conversation gets a copy."""
    if not isinstance(value, dict) or value.get("status") != "ok":
        return None
    stats, items = value.get("progress"), value.get("result")
    if not isinstance(stats, dict) or not isinstance(items, list):
        return None
    fields = ("total", "not_started", "in_progress", "finished", "part", "page_size")
    if any(type(stats.get(k)) is not int or stats[k] < 0 for k in fields):
        return None
    total, size = stats["total"], stats["page_size"]
    if stats["part"] != part or part < 1 or not 1 <= size <= 20:
        return None
    if sum(stats[k] for k in fields[1:4]) != total:
        return None
    start = (part - 1) * size
    if len(items) != max(0, min(size, total - start)):
        return None
    rows = []
    seen = dict.fromkeys(fields[1:4], 0)
    for item in items:
        if not isinstance(item, dict):
            return None
        title, author, pct = item.get("title"), item.get("author"), item.get("progress")
        if not isinstance(title, str) or not title.strip() or len(title) > 255:
            return None
        if author is not None and (not isinstance(author, str) or len(author) > 200):
            return None
        if type(pct) is not int or not 0 <= pct <= 100:
            return None
        if item.get("format") not in ("video", "text", "interactive", "book"):
            return None
        seen["not_started" if not pct else "finished" if pct == 100 else "in_progress"] += 1
        rows.append({"title": title, "author": author, "progress": pct, "format": item["format"]})
    if any(count > stats[key] for key, count in seen.items()):
        return None
    answer: dict[str, Any] = {
        "status": "ok",
        "progress": {key: stats[key] for key in fields},
        "result": rows,
    }
    if start + len(rows) < total:
        answer["more"] = f"Call again with part {part + 1} and progress_only true."
    return answer
