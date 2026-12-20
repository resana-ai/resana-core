"""Read back one requested setting, package name or complete set of authorized titles.

Matching a question never authorizes an action. The model must still select a read
through the caller's gateway. A partial or differently filtered result is not proof.
"""

import re
from typing import Any, NamedTuple

TYPES = "vaght.list_my_event_types"
EXAMS = "tavan.list_assessments"
PACKAGES = "tik.list_verification_packages"
SETTINGS = "shafaf.get_my_settings"


class Query(NamedTuple):
    tool: str
    filters: dict[str, str]
    package_id: str | None = None


_WORDS = set(
    [
        "what",
        "which",
        "is",
        "are",
        "my",
        "show",
        "find",
        "read",
        "return",
        "give",
        "only",
        "just",
        "the",
        "name",
        "names",
        "title",
        "titles",
        "list",
        "in",
        "on",
        "with",
        "reply",
        "please",
        "of",
        "exact",
        "english",
        "value",
        "چیست",
        "چیستند",
        "در",
        "من",
        "فقط",
        "نام",
        "عنوان",
        "ها",
        "های",
        "دقیق",
        "مقدار",
        "انگلیسی",
        "را",
        "به",
        "نشان",
        "بده",
        "بنویس",
        "فهرست",
        "بگو",
    ]
)
_EXACT = {"only", "just", "exact", "فقط", "دقیق"}
_TITLES = {"title", "titles", "عنوان"}
_LANGUAGE = {"english", "انگلیسی"}
_PERSONAL = {"my", "من"}


def request(task: str, words: set[str]) -> Query | None:
    rest = words - _WORDS
    if words & {"tik", "تیک"} and words & _LANGUAGE and words & {"name", "نام"}:
        ids = re.findall(r"(?<!\w)pkg_[A-Za-z0-9_-]{1,64}(?!\w)", task)
        if (
            len(ids) == 1
            and words & {"package", "packages", "بسته"}
            and not words & _TITLES
            and rest
            <= {
                "tik",
                "تیک",
                "verification",
                "package",
                "packages",
                "بسته",
                "استعلام",
                "با",
                "شناسه",
                "زبان",
                "بگیر",
                ids[0].casefold(),
            }
        ):
            return Query(PACKAGES, {"lang": "en"}, ids[0])
        return None
    if not words & _EXACT or not words & _PERSONAL:
        return None
    if words & {"shafaf", "شفاف"}:
        if not rest <= {
            "shafaf",
            "شفاف",
            "low_data_mode",
            "settings",
            "تنظیم",
            "مصرف",
            "کم",
            "داده",
        }:
            return None
        if ("low_data_mode" in words or {"مصرف", "کم", "داده"} <= words) and not words & (
            _TITLES | {"name", "names", "نام"}
        ):
            return Query(SETTINGS, {})
        return None
    if not words & _TITLES or words & {"value", "مقدار"}:
        return None
    if words & {"vaght", "وقت"}:
        if not (
            words & {"event", "meeting", "جلسه"}
            and words & {"type", "types", "نوع"}
            and rest
            <= {
                "vaght",
                "وقت",
                "meeting",
                "event",
                "type",
                "types",
                "including",
                "hidden",
                "ones",
                "all",
                "جلسه",
                "نوع",
                "مخفی",
                "همه",
            }
        ):
            return None
        filters = {"owner": "me"}
        if "including" in words:
            if "hidden" not in words:
                return None
        elif words & {"hidden", "مخفی"}:
            filters["status"] = "hidden"
        return Query(TYPES, filters)
    if (
        words & {"tavan", "توان"}
        and words & {"draft", "drafts", "پیشنویس"}
        and words & {"assessments", "assessment", "آزمون"}
        and rest
        <= {"tavan", "توان", "assessments", "assessment", "آزمون", "draft", "drafts", "پیشنویس"}
    ):
        return Query(EXAMS, {"status": "draft"})
    return None


def _name(value: Any, english: bool) -> bool:
    return (
        isinstance(value, str)
        and value == value.strip()
        and re.fullmatch(r"[\wآ-ی][\wآ-ی\u200c .()،,+#-]{0,159}", value) is not None
        and (not english or (value.isascii() and re.search("[a-zA-Z]", value) is not None))
    )


def _complete(record: dict[str, Any]) -> bool:
    return not any(
        record.get(k)
        for k in ("cut", "truncated", "more", "next_cursor", "has_more", "shown", "partial")
    )


def answer(
    query: Query, arguments: dict[str, Any], payload: dict[str, Any], *, english: bool
) -> str | None:
    # The caller checked the read action, outcome, identity and first-page parameters.
    if any(arguments.get(k) != v for k, v in query.filters.items()):
        return None
    outer = payload["outcome"]
    data = outer.get("result")
    if not all(isinstance(x, dict) and _complete(x) for x in (payload, outer, data)):
        return None
    if query.tool in {TYPES, SETTINGS} and "result" in data:
        # Registry-based tools return a link and a status around the API response.
        if data.get("status") != "ok":
            return None
        data = data["result"]
        if not isinstance(data, dict) or not _complete(data):
            return None
    if query.tool == SETTINGS:
        mode = data.get("low_data_mode")
        return (
            mode
            if not arguments and isinstance(mode, str) and mode in {"on", "off", "auto"}
            else None
        )
    if query.tool == PACKAGES:
        packages = data.get("packages")
        if arguments != query.filters or not isinstance(packages, list):
            return None
        names = [
            p.get("name")
            for p in packages
            if isinstance(p, dict) and p.get("id") == query.package_id
        ]
        if len(names) != 1 or not _name(names[0], True):
            return None
        return str(names[0])

    rows = data.get("items")
    if (
        not isinstance(rows, list)
        or type(data.get("total")) is not int
        or data["total"] != len(rows)
        or not 1 <= len(rows) <= min(arguments.get("limit", 50), 50)
        or "next_cursor" not in data
        or data["next_cursor"] is not None
    ):
        return None
    seen: set[str] = set()
    titles: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or not _name(row.get("title"), english):
            return None
        key = row.get("id")
        if not isinstance(key, str) or not key.strip() or key in seen:
            return None
        if query.tool == TYPES and row.get("owner") != "host":
            return None
        if "status" in query.filters and row.get("status") != query.filters["status"]:
            return None
        seen.add(key)
        titles.append(row["title"])
    return "\n".join(titles)
