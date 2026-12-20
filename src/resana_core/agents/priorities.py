"""Select two grounded checks and render localized wording from verified counts.

The selection schema is a structured response format. It is never registered
as a callable MCP tool. No model-authored link, figure or instruction is used.
"""

import json
from dataclasses import dataclass
from typing import Any

from resana_core.agents import briefing, guidance
from resana_core.i18n import Translator

_MEASUREMENTS = (
    "days",
    "open_roles",
    "received",
    "help_requested",
    "expired_links",
    "due_reviews",
    "unassigned",
    "submitted",
    "in_review",
    "interview",
    "offer",
)
_QUEUES = {
    "support": (
        "help_requested",
        "Review requests for help",
        "درخواست کمک را مرور و مسئول پاسخ را مشخص کنید.",
    ),
    "links": (
        "expired_links",
        "Check expired links",
        "دعوت منقضی را بررسی و پیش از تمدید با مسئول آن هماهنگ کنید.",
    ),
    "handoff": (
        "unassigned",
        "Assign missing owners",
        "پروندهٔ بدون مسئول را مرور و برای هر کدام یک مسئول پیشنهاد کنید.",
    ),
    "review": (
        "due_reviews",
        "Check reviews due",
        "بررسی سررسیدشده را پیدا و برای پاسخ به آن‌ها زمان تعیین کنید.",
    ),
    "interviews": (
        "interview",
        "Check interview coverage",
        "پروندهٔ در مرحلهٔ مصاحبه را برای زمان و میزبان مرور کنید.",
    ),
    "offers": (
        "offer",
        "Check the offer review process",
        "پروندهٔ در مرحلهٔ پیشنهاد را برای مهلت پاسخ مرور کنید.",
    ),
    "inbox": (
        "received",
        "Check recent intake",
        "درخواست دریافتی را برای پیگیری‌های بی‌پاسخ بررسی کنید.",
    ),
}
_GENERAL = {
    "verify_intake": (
        "Verify expected hiring demand",
        "با مسئول تیم نیاز به جذب در هفتهٔ پیش رو را مشخص کنید.",
    ),
    "opening_brief": (
        "Prepare the next opening",
        "برای موقعیت بعدی، شرح نقش و زمان شروع را با مسئول تیم مرور کنید.",
    ),
    "check_scope": (
        "Check this team's reporting scope",
        "بازه و دسترسی این تیم به درخواست‌ها را بررسی کنید.",
    ),
    "publication": (
        "Check public application links",
        "پیوند ارسال درخواست را در آگهی‌های باز بررسی کنید.",
    ),
}
_CURRENT = {"support", "links", "review", "handoff"}


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values = dict(pairs)
    if len(pairs) != len(values):
        raise ValueError("duplicate field")
    return values


@dataclass(frozen=True)
class Plan:
    metrics: dict[str, int]
    options: dict[str, str]
    brief: briefing.Brief | None = None
    locale: str = "fa"
    mode: str = "actions"

    def messages(self) -> list[dict[str, str]]:
        prompt = (
            f"You are running Resana staffing triage. {briefing.instruction(self.mode)} "
            "Use only the latest measurements. Send the two distinct action keys in priority "
            "order to sort_priorities. A person will review the plan."
        )
        if self.brief is not None:
            prompt = self.brief.instruction()
        elif "support" in self.options or "links" in self.options:
            prompt += (
                " Include requests for help or expired invitations. Follow-up groups can "
                "overlap and include all dates."
            )
        return [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {"measurements": self.metrics, "actions": self.options}, separators=(",", ":")
                ),
            },
        ]

    def tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": "sort_priorities",
                "description": "Choose which two recruiting tasks the team should check first. No changes are made.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "priority": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(self.options)},
                            "minItems": 2,
                            "maxItems": 2,
                            "uniqueItems": True,
                        }
                    },
                    "required": ["priority"],
                    "additionalProperties": False,
                },
            },
        }

    def validate(self, calls: list[dict[str, Any]]) -> list[str] | None:
        if len(calls) != 1 or not isinstance(calls[0], dict):
            return None
        function = calls[0].get("function")
        if not isinstance(function, dict) or function.get("name") != "sort_priorities":
            return None
        raw = function.get("arguments")
        if not isinstance(raw, str) or len(raw) > 512:
            return None
        try:
            data = json.loads(raw, object_pairs_hook=_object)
        except ValueError:
            return None
        if not isinstance(data, dict) or set(data) != {"priority"}:
            return None
        picked = data["priority"]
        if not isinstance(picked, list) or len(picked) != 2 or picked[0] == picked[1]:
            return None
        if not all(isinstance(p, str) and p in self.options for p in picked):
            return None
        urgent = {"support", "links"} & self.options.keys()
        if urgent and not urgent.intersection(picked):
            return None
        return picked

    def render(self, picked: list[str]) -> str:
        if self.brief is not None:
            return self.brief.render(picked)
        if self.locale == "en":
            return _english_summary(self.metrics, picked, self.mode)
        num = Translator("fa").num
        m = self.metrics
        lines = [
            f"در {num(m['days'])} روز گذشته {num(m['received'])} درخواست دریافت شده است. اکنون {num(m['open_roles'])} موقعیت باز است.",
            briefing.heading("fa", self.mode),
        ]
        for idx, key in enumerate(picked, 1):
            if key in _QUEUES:
                metric, _, description = _QUEUES[key]
                line = f"{num(m[metric])} {description}"
            else:
                line = _GENERAL[key][1]
            lines.append(f"{num(idx)}. {line}")
        if _CURRENT.intersection(picked):
            lines.append("پیگیری‌ها برای همهٔ تاریخ‌ها هستند و ممکن است هم‌پوشانی داشته باشند.")
        return "\n".join(lines)


_ITEMS = {
    "support": ("request for help", "requests for help"),
    "links": ("expired invitation", "expired invitations"),
    "handoff": ("case without an owner", "cases without an owner"),
    "review": ("review due", "reviews due"),
    "interviews": ("application at interview", "applications at interview"),
    "offers": ("application at offer", "applications at offer"),
    "inbox": ("new application", "new applications"),
}


def _english_summary(metrics: dict[str, int], picked: list[str], mode: str) -> str:
    t = Translator("en")
    received = t.count("desk.counts.applications", metrics["received"])
    openings = t.count("desk.counts.open_roles", metrics["open_roles"])
    lines = [
        f"Last {metrics['days']} days · {received} received",
        f"Today · {openings}",
        briefing.heading("en", mode),
    ]
    for idx, key in enumerate(picked, 1):
        if key in _QUEUES:
            field, title, _ = _QUEUES[key]
            value = metrics[field]
            noun = _ITEMS[key][int(value != 1)]
            line = f"{title} · {t.num(value)} {noun}"
        else:
            line = _GENERAL[key][0]
        lines.append(f"{idx}. {line}")
    if _CURRENT.intersection(picked):
        lines.append("Follow-ups cover all dates and may overlap.")
    return "\n".join(lines)


def plan(play: str, locale: str, mode: str, facts: list[dict[str, Any]]) -> Plan | None:
    if brief := briefing.prepare(play, locale, mode, facts):
        return Plan(brief.metrics, {k: v[0] for k, v in brief.choices.items()}, brief)
    if play != "pipeline_snapshot" or locale not in ("fa", "en") or mode not in guidance.MODES:
        return None
    if [f.get("tool") for f in facts] != ["core.hiring_overview", "core.list_products"]:
        return None
    catalog = facts[1].get("result")
    if (
        not isinstance(catalog, dict)
        or any(k in catalog for k in ("truncated", "cut", "error"))
        or type(catalog.get("returned")) is not int
        or not 0 <= catalog["returned"] <= 10**15
    ):
        return None
    raw = facts[0].get("result")
    if not isinstance(raw, dict) or any(k in raw for k in ("truncated", "cut", "error")):
        return None
    metrics = {
        k: raw[k] for k in _MEASUREMENTS if type(raw.get(k)) is int and 0 <= raw[k] <= 10**15
    }
    if metrics.get("days") not in {7, 30, 90} or not {"received", "open_roles"} <= metrics.keys():
        return None
    options = {
        key: label for key, (metric, label, _) in _QUEUES.items() if metrics.get(metric, 0) > 0
    }
    if not metrics["open_roles"]:
        options["verify_intake"] = _GENERAL["verify_intake"][0]
        options["opening_brief"] = _GENERAL["opening_brief"][0]
    else:
        options["publication"] = _GENERAL["publication"][0]
    if len(options) < 2 or not metrics["received"]:
        options["check_scope"] = _GENERAL["check_scope"][0]
    return Plan(metrics, options, locale=locale, mode=mode)
