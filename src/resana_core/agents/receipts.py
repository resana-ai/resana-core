"""Small, stable panel receipts. Tool text and provider diagnostics are never instructions."""

import re
from datetime import datetime
from typing import Any, NamedTuple

from resana_core.agents import shared_answers
from resana_core.i18n import Translator
from resana_core.kit.links import web_url
from resana_core.kit.text import search_key, to_fa_digits

VERDICTS = {
    "rejected": "a person rejected this action. Accept it and do not ask again in other words",
    "changes_requested": "a person asked for changes before this action is taken",
    "expired": "nobody decided in time, so the action was not taken",
    "cancelled": "the request for approval was cancelled",
}


def conversation_step(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep decision notes in human review, including for conversations saved before this rule."""
    body = payload.get("outcome")
    if not isinstance(body, dict):
        return payload
    if payload.get("status") == "rejected" or body.get("status") == "rejected":
        # Older gateway rows concatenate the human note after the verdict.
        # Only a known verdict can go into a model message or a work map.
        prefix = str(body.get("message") or "").partition(":")[0]
        verdict = prefix if prefix in VERDICTS.values() else "the action was not approved"
        return {**payload, "outcome": {**body, "message": verdict}}
    if payload.get("tool") == "core.list_approvals":
        result = body.get("result")
        if isinstance(result, dict) and isinstance(result.get("items"), list):
            rows = [
                {k: v for k, v in row.items() if k != "note"}
                for row in result["items"]
                if isinstance(row, dict)
            ]
            return {**payload, "outcome": {**body, "result": {**result, "items": rows}}}
    return payload


def model_outcome(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Summarize connection health without sending destinations or setup URLs to a model."""
    body = conversation_step(payload).get("outcome")
    if not isinstance(body, dict):
        return None
    if payload.get("tool", body.get("tool")) != "core.list_connections":
        return body
    # The person can inspect the full receipt. A model needs only the status of each service.
    # Handle both the page wrapper and earlier unwrapped responses when resuming a thread.
    status = body.get("status")
    summary: dict[str, Any] = {"status": status, "tool": "core.list_connections"}
    if status != "ok":
        return summary
    value = body.get("result")
    data = value.get("result", value) if isinstance(value, dict) else None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {**summary, "status": "error", "error": "missing_report"}
    services = []
    for row in items:
        if not isinstance(row, dict) or not isinstance(row.get("provider"), str):
            return {**summary, "status": "error", "error": "incomplete_report"}
        services.append(
            {k: row[k] for k in ("provider", "kind", "status") if isinstance(row.get(k), str)}
        )
    result: dict[str, Any] = {"items": services}
    total = data.get("items_total") if isinstance(data, dict) else None
    if isinstance(total, int) and total >= len(items):
        result["total"] = total
    if (isinstance(value, dict) and "cut" in value) or result.get("total", 0) > len(items):
        result["partial"] = True
    return {**summary, "result": result}


_ALIASES = {
    "missing_proof": "missing_proof",
    "proof_required": "missing_proof",
    "proof_missing": "missing_proof",
    "missing_evidence": "missing_proof",
    "evidence_required": "missing_proof",
    "approval_required": "approval_required",
    "pending_approval": "approval_required",
    "provider_rejected": "provider_rejected",
    "provider_refused": "provider_rejected",
    "rate_limited": "rate_limited",
    "rate_limit": "rate_limited",
    "too_many_requests": "rate_limited",
    "ai_unavailable": "unavailable",
    "product_unavailable": "unavailable",
    "provider_unavailable": "unavailable",
    "unavailable": "unavailable",
    "timeout": "unavailable",
    "delivery_unconfirmed": "delivery_unconfirmed",
    "other": "other",
}


def code(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    return _ALIASES.get(value.lower().replace("-", "_").removeprefix("core_"))


def reason(status: str, payload: dict[str, Any]) -> str | None:
    if status in {"pending_approval", "waiting_approval", "awaiting_approval"}:
        return "approval_required"
    if status == "unknown":
        # A delivery may have taken effect. Do not suggest a retry.
        return "delivery_unconfirmed"
    if status in {"rejected", "denied"}:
        # A person's refusal also precludes an automatic retry.
        return "other"
    if status not in {"failed", "error"}:
        return None
    outcome = payload.get("outcome")
    if isinstance(outcome, dict):
        result = outcome.get("result")
        for data in (outcome, result):
            if isinstance(data, dict):
                for key in ("error", "code", "stop_reason"):
                    if known := code(data.get(key)):
                        return known
    return "other"


def summary(payload: dict[str, Any], locale: str) -> str | None:
    """A count of returned records, never a provider's estimate, private text or identifiers."""
    if payload.get("status") != "ok" or payload.get("tool_class") != "read":
        return None
    outcome = payload.get("outcome")
    if not isinstance(outcome, dict) or outcome.get("truncated"):
        return None
    result = outcome.get("result")
    if isinstance(result, dict):
        if result.get("truncated"):
            return None
        result = result.get("items")
    if not isinstance(result, list):
        return None
    count = len(result)
    if locale == "fa":
        return f"{Translator('fa').num(count)} مورد دریافت شد"
    return "1 item returned" if count == 1 else f"{count} items returned"


def run_reason(status: str, rows: list[dict[str, Any]], final: dict[str, Any]) -> str | None:
    if status == "awaiting_approval":
        return "approval_required"
    if status in {"running", "queued", "succeeded"}:
        return None
    if status != "failed":
        return "other"
    if known := code(final.get("stop_reason")):
        return known
    for row in reversed(rows):
        if row["status"] != "skipped":
            return str(row.get("stop_reason") or "other")
    return "other"


# Only counters represented by the first-party panel. No scores, money,
# free-form columns, URLs, product-supplied labels or personal data.
_COUNTERS = frozenset(
    {
        "returned",
        "headcount",
        "hired_count",
        "needs_review",
        "new",
        "total",
        "pending_approvals",
        "received",
        "open_roles",
        "help_requested",
        "due_reviews",
        "expired_links",
        "unassigned",
        "interview",
        "offer",
        "hired",
        "pending",
        "confirmed",
        "cancelled",
        "completed",
        "with_open_time",
        "upcoming",
        "open_tasks",
        "tasks_this_week",
        "open_est_minutes",
        "with_next_action",
        "reviewed",
        "never_analysed",
        "members",
        "with_personal_link",
        "with_tool_endpoint",
        "closed",
        "open",
        "candidates_count",
        "completed_count",
        "shortlists_ready",
        "awaiting_user",
        "failed",
        "submitted",
    }
)


def metrics(payload: dict[str, Any], tool: str) -> dict[str, int] | None:
    """Reduce a matching successful read to measured counters of the returned page."""
    from resana_core.agents.guidance import evidence

    if (
        payload.get("tool") != tool
        or payload.get("status") != "ok"
        or payload.get("tool_class") != "read"
    ):
        return None
    outcome = payload.get("outcome")
    if not isinstance(outcome, dict) or outcome.get("truncated") or outcome.get("cut"):
        return None
    result = outcome.get("result")
    if not isinstance(result, dict):
        return None
    # An invalid optional breakdown must never hide the receipt or approval.
    try:
        measured = evidence(tool, result)
    except AttributeError, TypeError, ValueError, OverflowError:
        return None
    return {
        k: v for k, v in measured.items() if k in _COUNTERS and type(v) is int and 0 <= v <= 10**15
    } or None


_ID_ONLY = re.compile(
    r"\b(?:return|give|show|send|output|provide|print|write)\s+(?:me\s+)?(?:only|just)\s+"
    r"(?:(?:the|this|that|exact|matching|record|question|session|mentor)\s+){0,5}(?:id|identifier)\b"
    r"|(?:فقط|تنها)\s+(?:شناسه|کد شناسایی)(?:\s|$)"
)
_KINDS = {
    "question": re.compile(r"\bquestions?\b|پرسش|سوال|سؤال"),
    "session": re.compile(r"\bsessions?\b|جلسه|نشست"),
    "mentor": re.compile(r"\bmentors?\b|منتور|مربی"),
}


def requested_id(task: str, arguments: dict[str, Any], payload: dict[str, Any]) -> str | None:
    """Render a unique authorized search receipt without making a model transcribe its ID."""
    if (
        payload.get("tool") != "tajrobe.search_records"
        or payload.get("tool_class") != "read"
        or payload.get("status") != "ok"
        or arguments.get("cursor")
        or arguments.get("booking_only")
        or not isinstance(arguments.get("q"), str)
    ):
        return None
    text = search_key(task.partition("\n\n--- file: ")[0])
    query = search_key(arguments["q"])
    if len(query) < 2 or query not in text or not _ID_ONLY.search(text):
        return None
    outcome = payload.get("outcome")
    if not isinstance(outcome, dict) or outcome.get("status") != "ok":
        return None
    result = outcome.get("result")
    if (
        outcome.get("cut")
        or outcome.get("truncated")
        or not isinstance(result, dict)
        or type(result.get("total")) is not int
        or result["total"] != 1
        or result.get("next_cursor")
    ):
        return None
    items = result.get("items")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        return None
    row = items[0]
    keys = [kind for kind, pattern in _KINDS.items() if pattern.search(text)]
    if keys != [row.get("kind")]:
        return None
    ident = row.get("id")
    if isinstance(ident, str) and re.fullmatch(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", ident
    ):
        return ident
    return None


# Exact readbacks deliberately cover a small language. An additional filter,
# document or action always stays with the ordinary assistant.
_JOB_STATES = {
    "draft": {"draft", "drafts", "پیشنویس"},
    "open": {"open", "باز"},
    "closed": {"closed", "بسته"},
    "paused": {"paused", "متوقف"},
    "filled": {"filled"},
}
_TITLE_WORDS = set(
    search_key(
        "kadr in from for of on company's company workspace my our the a all which what are still "
        "please show me find list give write provide return their each just only exact english "
        "titles title positions position jobs job roles role vacancies vacancy "
        "کادر در از برای شرکت من ما فقط تنها عنوان ها های هر این فهرست همه لیست مشاغل شغل شغلی "
        "موقعیت فرصت به انگلیسی دقیق را پیدا کن کنید نمایش بده دهید نشان بگو بنویس بنویسید لطفا"
    ).split()
)


def job_title_status(task: str) -> str | None:
    """Identify a single unfiltered Kadr title list request in English or Persian."""
    if not 1 <= len(task) <= 320 or "--- file:" in task:
        return None
    text = search_key(task).replace("پیش نویس", "پیشنویس")
    words = set(re.sub(r"[.?!؟،,]", " ", text).split())
    if not (
        words & {"kadr", "کادر"}
        and words & {"title", "titles", "عنوان"}
        and words & {"only", "just", "فقط", "تنها"}
        and words
        & {
            "position",
            "positions",
            "job",
            "jobs",
            "roles",
            "role",
            "vacancy",
            "vacancies",
            "موقعیت",
            "شغل",
            "شغلی",
            "فرصت",
            "مشاغل",
        }
    ):
        return None
    for status, names in _JOB_STATES.items():
        if words & names and words <= (_TITLE_WORDS | names):
            return status
    return None


class TitleRequest(NamedTuple):
    """A complete, unranked list of names, with no other requested operation."""

    tool: str
    filters: dict[str, Any]
    identity: str
    title: str


# Each entry limits the nouns and states that the corresponding tool actually supports.
# This is recognition of an exact read, never an instruction to bypass the gateway.
_LISTS = (
    (
        "ahanroba.list_campaigns",
        "ahanroba آهنربا اهنربا",
        "campaign campaigns کمپین",
        "name names نام",
        "",
        ("draft", "paused"),
        "campaign_id",
        "name",
    ),
    (
        "moaref.list_jobs",
        "moaref معرف",
        "job jobs role roles فرصت موقعیت شغل شغلی",
        "title titles عنوان",
        "referral referral programs program معرفی",
        ("draft", "open", "closed", "paused"),
        "id",
        "title",
    ),
    (
        "pazira.list_new_hires",
        "pazira پذیرا",
        "onboarding hires hire شغلی افراد",
        "title titles عنوان",
        "new record records job role مرحله نفر",
        ("draft",),
        "id",
        "role",
    ),
    (
        "fori.list_requisitions",
        "fori فوری",
        "requisition requisitions نیازمندی",
        "title titles عنوان",
        "job role شغلی",
        ("draft", "open", "closed", "paused", "filled"),
        "id",
        "title",
    ),
    (
        "niroo.list_hires",
        "niroo نیرو",
        "project projects استخدامی",
        "title titles عنوان",
        "role position positions job hiring شغلی موقعیت",
        (),
        "hire_id",
        "role_title",
    ),
)
_COMMON = set(
    search_key(
        "in from for of on company's company workspace this my our the a all which what are still "
        "please show me find list give write provide return their each just only exact original english "
        "در از برای شرکت من ما فقط تنها ها های هر این فهرست همه لیست به انگلیسی دقیق مورد "
        "را پیدا کن کنید نمایش بده دهید نشان بگو بنویس بنویسید لطفا"
    ).split()
)


def title_request(task: str) -> TitleRequest | shared_answers.Query | None:
    if not 1 <= len(task) <= 320 or "--- file:" in task:
        return None
    if status := job_title_status(task):
        return TitleRequest("kadr.list_jobs", {"status": status}, "job_id", "title")
    text = search_key(task).replace("پیش نویس", "پیشنویس")
    words = set(re.sub(r"[.?!؟،,]", " ", text).split())
    if shared := shared_answers.request(task, words):
        return shared
    if not words & {"only", "just", "فقط", "تنها"}:
        return None
    for tool, products, nouns, labels, qualifiers, states, identity, title in _LISTS:
        groups = [set(value.split()) for value in (products, nouns, labels)]
        if not all(words & group for group in groups):
            continue
        other = words - _COMMON.union(*groups, qualifiers.split())
        if tool == "niroo.list_hires" and not other:
            return TitleRequest(tool, {"state": "all"}, identity, title)
        for state in states:
            if other and other <= _JOB_STATES[state]:
                value: Any = [state] if tool == "pazira.list_new_hires" else state
                return TitleRequest(tool, {"status": value}, identity, title)
    return None


def requested_titles(task: str, arguments: dict[str, Any], payload: dict[str, Any]) -> str | None:
    """Only a complete, authorized first page can be returned without another model round."""
    query = title_request(task)
    if (
        not query
        or payload.get("tool") != query.tool
        or payload.get("tool_class") != "read"
        or payload.get("status") != "ok"
        or set(arguments) - {"limit", "rows_from", "cursor", *query.filters}
        or arguments.get("rows_from", 1) != 1
        or arguments.get("cursor") is not None
    ):
        return None
    if "limit" in arguments and (
        type(arguments["limit"]) is not int or not 1 <= arguments["limit"] <= 100
    ):
        return None
    # Some APIs default to a subset, so an omitted filter cannot mean every state.
    if query.tool == "niroo.list_hires" and arguments.get("state") != "all":
        return None
    selected = query.filters.get("status")
    wanted = selected[0] if isinstance(selected, list) else selected
    if query.tool == "kadr.list_jobs" and arguments.get("status", "open") != wanted:
        return None
    if "status" in arguments and arguments["status"] != selected:
        return None
    outcome = payload.get("outcome")
    if (
        not isinstance(outcome, dict)
        or outcome.get("status") != "ok"
        or outcome.get("tool", query.tool) != query.tool
    ):
        return None
    if isinstance(query, shared_answers.Query):
        english = bool(
            {"english", "انگلیسی"} & set(re.sub(r"[.?!؟،,]", " ", search_key(task)).split())
        )
        return shared_answers.answer(query, arguments, payload, english=english)
    result = outcome.get("result")
    if (
        not isinstance(result, dict)
        or any(
            x.get(k)
            for x in (payload, outcome, result)
            for k in ("cut", "truncated", "more", "next_cursor", "has_more")
        )
        or not isinstance(result.get("items"), list)
        or not 1 <= len(result["items"]) <= min(arguments.get("limit", 50), 50)
    ):
        return None
    if query.tool == "ahanroba.list_campaigns" and "total" not in result:
        # Campaigns expose a cursor instead of a count. Missing cursor metadata is ambiguous.
        if "next_cursor" not in result or result["next_cursor"] is not None:
            return None
    elif type(result.get("total")) is not int or result["total"] != len(result["items"]):
        return None
    english = bool({"english", "انگلیسی"} & set(re.sub(r"[.?!؟،,]", " ", search_key(task)).split()))
    titles: list[str] = []
    seen: set[str] = set()
    for item in result["items"]:
        if not isinstance(item, dict) or (wanted and item.get("status") != wanted):
            return None
        identifier, title = item.get(query.identity), item.get(query.title)
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            return None
        if (
            not isinstance(title, str)
            or title.strip() != title
            or not re.fullmatch(r"[\wآ-ی][\wآ-ی\u200c .()،,+#-]{0,159}", title)
            or (english and (not title.isascii() or not re.search("[a-zA-Z]", title)))
        ):
            return None
        seen.add(identifier)
        titles.append(title)
    return "\n".join(titles)


# Only simple, standalone reads can be answered directly from a complete Jooya page.
# A period, company, status or action outside these words needs normal planning.
_SENT_EN = frozenset(
    [
        "how",
        "many",
        "number",
        "of",
        "applications",
        "application",
        "job",
        "jobs",
        "has",
        "have",
        "did",
        "jooya",
        "sent",
        "send",
        "submitted",
        "submit",
        "for",
        "from",
        "me",
        "my",
        "on",
        "behalf",
        "i",
        "via",
        "in",
        "the",
        "total",
        "so",
        "far",
        "to",
        "date",
        "can",
        "you",
        "tell",
        "please",
        "count",
        "show",
        "what",
        "is",
        "are",
    ]
)
_SENT_FA = frozenset(
    [
        "جویا",
        "تا",
        "حالا",
        "الان",
        "چند",
        "چه",
        "تعداد",
        "درخواست",
        "درخواستهای",
        "های",
        "شغلی",
        "کار",
        "برای",
        "من",
        "از",
        "طرف",
        "فرستاده",
        "است",
        "ارسال",
        "کرده",
        "شد",
        "شده",
        "ام",
        "را",
        "بگو",
        "بده",
        "نشان",
        "لطفا",
    ]
)
_MATCH_EN = frozenset(
    [
        "what",
        "which",
        "the",
        "job",
        "jobs",
        "opportunities",
        "roles",
        "openings",
        "has",
        "have",
        "did",
        "jooya",
        "found",
        "find",
        "matched",
        "matches",
        "for",
        "me",
        "my",
        "show",
        "tell",
        "list",
        "give",
        "titles",
        "title",
        "names",
        "name",
        "both",
        "exact",
        "exactly",
        "keep",
        "their",
        "original",
        "only",
        "just",
        "as",
        "they",
        "are",
        "please",
        "can",
        "you",
        "recently",
        "latest",
        "recent",
        "in",
        "last",
        "seven",
        "days",
    ]
)
_MATCH_FA = frozenset(
    [
        "جویا",
        "چه",
        "کدام",
        "فرصت",
        "فرصتهای",
        "های",
        "شغلی",
        "شغل",
        "موقعیت",
        "موقعیتهای",
        "را",
        "برای",
        "من",
        "پیدا",
        "کرده",
        "کرد",
        "یافت",
        "است",
        "نام",
        "هر",
        "دو",
        "عنوان",
        "عینا",
        "بنویس",
        "بگو",
        "نشان",
        "بده",
        "فهرست",
        "کن",
        "فقط",
        "لطفا",
        "جدید",
        "اخیر",
        "در",
        "هفت",
        "روز",
        "گذشته",
    ]
)


def _personal_question(task: str, applications: bool) -> str | None:
    if not 1 <= len(task) <= 240 or "--- file:" in task:
        return None
    words = set(re.sub(r"[.?!؟،,]", " ", search_key(task)).split())
    if applications:
        if (
            words <= _SENT_EN
            and "jooya" in words
            and words & {"applications", "application"}
            and words & {"many", "count", "number"}
            and words & {"sent", "submitted", "send", "submit"}
            and words & {"me", "my", "i"}
            and not (words & {"submit", "send"} and not words & {"did", "have", "has"})
        ):
            return "en"
        if (
            words <= _SENT_FA
            and {"جویا", "من"} <= words
            and words & {"درخواست", "درخواستهای"}
            and words & {"چند", "تعداد"}
            and words & {"فرستاده", "کرده", "شد", "شده"}
        ):
            return "fa"
    elif (
        words <= _MATCH_EN
        and "jooya" in words
        and words & {"openings", "opportunities", "matches", "jobs", "roles"}
        and words & {"me", "my"}
        and words & {"found", "matched", "matches", "list", "show"}
    ):
        return "en"
    elif (
        words <= _MATCH_FA
        and {"جویا", "من"} <= words
        and words & {"فرصت", "فرصتهای", "موقعیت", "موقعیتهای", "شغل"}
        and words & {"پیدا", "یافت", "نشان", "فهرست"}
    ):
        return "fa"
    return None


def personal_read(task: str, arguments: dict[str, Any], payload: dict[str, Any]) -> str | None:
    """Use an authenticated first page, without having a model recompute dates or draft counts."""
    tool = payload.get("tool")
    if tool not in ("jooya.list_jooya_applications", "jooya.list_jooya_opportunities"):
        return requested_id(task, arguments, payload)
    applications = tool == "jooya.list_jooya_applications"
    locale = _personal_question(task, applications)
    limit = arguments.get("limit", 20 if applications else 10)
    status = arguments.get("status")
    outcome = payload.get("outcome")
    if (
        not locale
        or payload.get("tool_class") != "read"
        or payload.get("status") != "ok"
        or set(arguments) - {"limit", "cursor", "status"}
        or arguments.get("cursor") is not None
        or type(limit) is not int
        or not 1 <= limit <= (50 if applications else 20)
        or (status not in (None, []) and (not applications or status != ["submitted"]))
        or not isinstance(outcome, dict)
        or outcome.get("status") != "ok"
        or outcome.get("tool", tool) != tool
    ):
        return None
    result = outcome.get("result")
    if (
        not isinstance(result, dict)
        or result.get("next_cursor", False) is not None
        or any(
            part.get(k)
            for part in (payload, outcome, result)
            for k in ("cut", "truncated", "more", "has_more")
        )
    ):
        return None
    items = result.get("applications" if applications else "opportunities")
    total = result.get("total")
    if (
        not isinstance(items, list)
        or type(total) is not int
        or total != len(items)
        or total > limit
        or result.get("shown") != f"{total} of {total}"
    ):
        return None
    identifiers: set[str] = set()
    titles = []
    sent = 0
    for row in items:
        if not isinstance(row, dict):
            return None
        key = row.get("application_id" if applications else "opportunity_id")
        if not isinstance(key, str) or not key.strip() or key in identifiers:
            return None
        identifiers.add(key)
        if applications:
            state = row.get("status")
            if state == "submitted":
                if not _aware(row.get("submitted_at")):
                    return None
                sent += 1
            elif (
                status
                or "submitted_at" not in row
                or row["submitted_at"] is not None
                or state
                not in ("draft", "queued", "awaiting_user", "veto_window", "cancelled", "failed")
            ):
                return None
        else:
            title = row.get("title")
            if (
                not isinstance(title, str)
                or title != title.strip()
                or not re.fullmatch(r"[\wآ-ی][\wآ-ی\u200c .()،,+#-]{0,159}", title)
            ):
                return None
            titles.append(title)
    if applications:
        if locale == "fa":
            return f"جویا {to_fa_digits(str(sent))} درخواست شغلی از طرف شما فرستاده است."
        return f"Jooya has sent {sent} application{'s' if sent != 1 else ''} on your behalf."
    if not _aware(result.get("found_after")):
        return None
    if not titles:
        return (
            "جویا در هفت روز گذشته فرصت شغلی تازه‌ای برایتان پیدا نکرده است."
            if locale == "fa"
            else "Jooya found no matches for you in the past seven days."
        )
    if {"both", "دو"} & set(search_key(task).split()) and total != 2:
        return None
    if {"only", "just", "فقط"} & set(search_key(task).split()):
        return "\n".join(titles)
    heading = (
        "فرصت‌هایی که جویا در هفت روز گذشته برایتان پیدا کرده است"
        if locale == "fa"
        else "Your Jooya matches from the past seven days"
    )
    return heading + "\n" + "\n".join(f"• {title}" for title in titles)


def _aware(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


JOOYA_CHOICES = {
    "jooya.save_opportunity": ("saved", "dismiss_opportunity"),
    "jooya.dismiss_opportunity": ("dismissed", "save_opportunity"),
}


def job_choice(
    task: str,
    locale: str | None,
    listing: dict[str, Any],
    arguments: dict[str, Any],
    change: dict[str, Any],
) -> str | None:
    """Acknowledge one matching recorded change without a second interpretation of the outcome."""
    tool = change.get("tool")
    if not isinstance(tool, str) or tool not in JOOYA_CHOICES:
        return None
    if listing.get("tool") != "jooya.list_jooya_opportunities":
        return None
    for payload, kind in ((listing, "read"), (change, "write")):
        if not _gateway_record(payload, kind):
            return None
    found = listing["outcome"]["result"]
    receipt = change["outcome"]["result"]
    rows = found.get("opportunities")
    saved = receipt.get("result")
    uid = arguments.get("opportunity_id")
    if (
        not isinstance(uid, str)
        or not _RECORD_ID.fullmatch(uid)
        or not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, dict) for row in rows)
        or found.get("next_cursor", False) is not None
        or found.get("total") != len(rows)
        or found.get("shown") != f"{len(rows)} of {len(rows)}"
        or not isinstance(saved, dict)
        or saved.get("id") != uid
        or any(
            value.get(k)
            for value in (found, receipt)
            for k in ("cut", "more", "truncated", "has_more")
        )
    ):
        return None
    expected, inverse = JOOYA_CHOICES[tool]
    if (
        receipt.get("done") != tool.partition(".")[2]
        or receipt.get("undo") != inverse
        or saved.get("status") != expected
    ):
        return None
    if expected == "saved":
        if set(arguments) != {"opportunity_id"} or saved.get("dismiss_reason") is not None:
            return None
    elif (
        set(arguments) - {"opportunity_id", "reason"}
        or not isinstance(saved.get("dismiss_reason"), str)
        or saved.get("dismiss_reason") != arguments.get("reason", "not_interested")
    ):
        return None
    title = saved.get("title")
    if (
        not isinstance(title, str)
        or title != title.strip()
        or not re.fullmatch(r"[\wآ-ی][\wآ-ی\u200c .()،,+#-]{0,159}", title)
    ):
        return None
    if (
        "--- file:" in task
        or len(task) > 500
        or not any(
            left + title + right in task for left, right in (("«", "»"), ('"', '"'), ("“", "”"))
        )
    ):
        return None
    matches = [row for row in rows if row.get("opportunity_id") == uid or row.get("title") == title]
    if (
        len(matches) != 1
        or matches[0].get("opportunity_id") != uid
        or matches[0].get("title") != title
    ):
        return None
    return Translator("fa" if locale == "fa" else "en")("agents.jooya_" + expected, title=title)


def jooya_pause(
    locale: str | None,
    before: tuple[dict[str, Any], dict[str, Any]],
    after: tuple[dict[str, Any], dict[str, Any]],
) -> str | None:
    """Summarize a confirmed indefinite full pause, never an intent or a timed pause."""
    options, check = before
    arguments, change = after
    if (
        options
        or check.get("tool") != "jooya.get_jooya_status"
        or change.get("tool") != "jooya.pause_jooya"
        or not _gateway_record(check, "read")
        or not _gateway_record(change, "write")
        or set(arguments) - {"scope", "until", "reason"}
        or arguments.get("scope", "all") != "all"
        or arguments.get("until") is not None
    ):
        return None
    report = check["outcome"]["result"]
    status = report.get("result")
    saved = change["outcome"]["result"]
    queued = saved.get("cancelled_queue_count")
    approvals = saved.get("frozen_approvals_count")
    if (
        not isinstance(status, dict)
        or status.get("status") not in ("active", "paused")
        or any(part.get(k) for part in (report, status, saved) for k in ("cut", "truncated"))
        or saved.get("paused") is not True
        or saved.get("scope") != "all"
        or saved.get("until", False) is not None
        or not all(type(n) is int and 0 <= n <= 2**31 - 1 for n in (queued, approvals))
    ):
        return None
    tr = Translator("fa" if locale == "fa" else "en")
    return tr(
        "agents.jooya_pause_confirmed",
        queued=tr("agents.queued_one" if queued == 1 else "agents.queued_many", count=queued),
        approvals=tr(
            "agents.pending_one" if approvals == 1 else "agents.pending_many", count=approvals
        ),
    )


_JOOYA_MISSING = "Error executing tool get_application: not-found: Application does not exist."
_MASIR_MISSING = (
    "Error executing tool get_library_item: library-item-not-found: library-item not found. "
    "Nothing was changed. Correct it and try again, or do it on the page: "
)
_RECORD_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def unavailable_personal_record(
    arguments: dict[str, Any], payload: dict[str, Any], locale: str | None
) -> str | None:
    """End an exact private lookup refusal without retrying it or disclosing ownership."""
    tool = payload.get("tool")
    outcome = payload.get("outcome")
    if (
        tool not in ("jooya.get_application", "masir.get_library_item")
        or payload.get("tool_class") != "read"
        or not payload.get("tool_call_id")
        or payload.get("status") != "error"
        or not isinstance(outcome, dict)
        or outcome.get("status") != "error"
        or outcome.get("tool") != tool
        or set(outcome) != {"tool", "status", "message", "result"}
        or outcome["message"] != outcome["result"]
        or not isinstance(outcome["message"], str)
        or payload.get("cut")
        or payload.get("truncated")
    ):
        return None
    jooya = tool == "jooya.get_application"
    field = "application_id" if jooya else "item_id"
    uid = arguments.get(field)
    if set(arguments) != {field} or not isinstance(uid, str) or not _RECORD_ID.fullmatch(uid):
        return None
    message = outcome["message"]
    if jooya:
        if message != _JOOYA_MISSING:
            return None
    else:
        # Match only Masir's known refusal and original library item. Never follow,
        # interpolate or display the provider's returned URL.
        if not message.startswith(_MASIR_MISSING) or not re.fullmatch(
            r"https?://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/saved/" + re.escape(uid),
            message[len(_MASIR_MISSING) :],
        ):
            return None
    tr = Translator("fa" if locale == "fa" else "en")
    return tr("agents.application_unavailable" if jooya else "agents.book_unavailable")


def _gateway_record(payload: dict[str, Any], kind: str) -> bool:
    out = payload.get("outcome")
    return (
        payload.get("tool_class") == kind
        and payload.get("status") == "ok"
        and bool(payload.get("tool_call_id"))
        and isinstance(out, dict)
        and out.get("status") == "ok"
        and out.get("tool") == payload.get("tool")
        and isinstance(out.get("result"), dict)
        and not any(part.get(k) for part in (payload, out) for k in ("cut", "truncated"))
    )


JOOYA_REVIEW = {
    "jooya.approve_or_reject_application": "jooya.list_waiting_approvals",
    "jooya.resume_jooya": "jooya.get_jooya_status",
}


def jooya_review(
    origin: str,
    locale: str | None,
    lookup: tuple[dict[str, Any], dict[str, Any]],
    review: tuple[dict[str, Any], dict[str, Any]],
) -> str | None:
    """Hand a single pending decision to its owner, never infer that a decision was made."""
    first, last = lookup[1], review[1]
    target = last.get("tool")
    if (
        not isinstance(target, str)
        or target not in JOOYA_REVIEW
        or first.get("tool") != JOOYA_REVIEW[target]
    ):
        return None
    if not _gateway_record(first, "read") or not _gateway_record(last, "read"):
        return None
    found = first["outcome"]["result"]
    value = last["outcome"]["result"]
    detail = value.get("about")
    if value.get("status") != "waits_for_the_person" or not isinstance(detail, dict):
        return None
    if found.get("more") or found.get("shown") or "?" in origin or "#" in origin:
        return None
    site = origin.rstrip("/")
    if web_url(site) != site:
        return None
    if target == "jooya.resume_jooya":
        previous = found.get("result")
        if (
            not isinstance(previous, dict)
            or previous.get("status") != "paused"
            or detail.get("status") != "paused"
        ):
            return None
        if lookup[0] or review[0] or previous.get("seeker_id") != detail.get("seeker_id"):
            return None
        key, url = "agents.jooya_paused", site + "/today"
    else:
        card = review[0].get("approval_id")
        if not isinstance(card, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", card
        ):
            return None
        if review[0] != {"approval_id": card} or lookup[0] not in ({}, {"approval_id": card}):
            return None
        rows = found.get("result")
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return None
        if rows[0].get("id") != card or rows[0].get("decision") != "pending":
            return None
        if detail.get("approval_id") != card or detail.get("status") != "pending":
            return None
        key, url = "agents.jooya_review", site + "/approvals/" + card
    if value.get("page") != url:
        return None
    return Translator("fa" if locale == "fa" else "en")(key) + "\n" + url
