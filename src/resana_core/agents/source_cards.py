"""Bilingual source notes from a completed set of read-only product steps.

Independent of assistant output. Never send links, free text or entire result objects
from tools to the source panel. Read only the quantities used to prepare the brief.
"""

from typing import Any

from resana_core.agents import briefing, readouts

# Pipeline snapshots already have a separate interactive table of Core stages.
_SPECIAL = {
    "channel_review": ("roles", "referrals", "pools"),
    "jaryan_saved": ("saved", "tracker"),
    "shafaf_salary": ("pay",),
}
_SECTIONS: dict[str, tuple[readouts.Text, tuple[readouts.Measure, ...]]] = {
    "saved": (
        ("Saved jobs", "آگهی‌های ذخیره‌شده"),
        (
            ("saved", "Saved jobs", "آگهی ذخیره‌شده"),
            ("open", "Open listings", "آگهی باز"),
            ("closed", "Closed listings", "آگهی بسته"),
        ),
    ),
    "tracker": (
        ("Applications", "درخواست‌ها"),
        (
            ("tracked", "Tracked applications", "درخواست در حال پیگیری"),
            ("interview", "At interview stage", "در مرحلهٔ مصاحبه"),
            ("with_next_action", "Follow-up scheduled", "دارای زمان پیگیری"),
        ),
    ),
    "pay": (
        ("Shafaf", "شفاف"),
        (
            ("median", "Median pay", "میانهٔ پرداخت"),
            ("min", "Median range, low", "کف بازهٔ میانه"),
            ("max", "Median range, high", "سقف بازهٔ میانه"),
        ),
    ),
}


def _facts(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    facts = []
    for step in steps:
        if step.get("kind") != "tool_result":
            continue
        payload = step.get("payload")
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "ok"
            or payload.get("tool_class") != "read"
        ):
            return []
        outcome = payload.get("outcome")
        if not isinstance(outcome, dict) or any(
            outcome.get(k) for k in ("cut", "truncated", "error")
        ):
            return []
        facts.append({"tool": payload.get("tool"), "result": outcome.get("result")})
    return facts


def build(play: str, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An absent or invalid read invalidates the whole set, including earlier steps."""
    sources = readouts.WORKFLOWS.get(play) or _SPECIAL.get(play)
    if not sources:
        return []
    facts = _facts(steps)
    # The same validator checks count bounds, units and exact tool names and order
    # for both languages. No model request or tool call is performed here.
    brief = briefing.prepare(play, "en", "actions", facts)
    if not brief:
        return []
    cards = []
    for code, fact in zip(sources, facts, strict=True):
        row = fact["result"]
        note: readouts.Text | None = None
        if code in _SECTIONS:
            caption, definitions = _SECTIONS[code]
            counts = brief.metrics
            if code == "pay":
                en = briefing.salary_units("en", row)
                fa = briefing.salary_units("fa", row)
                if not en or not fa:
                    return []
                note = (" · ".join(en[0]), " · ".join(fa[0]))
                if play != "shafaf_salary":
                    counts = {
                        key.removeprefix("pay_"): v
                        for key, v in counts.items()
                        if key.startswith("pay_")
                    }
        else:
            source = readouts.SOURCES[code]
            caption, definitions = source.caption, source.fields
            counts = readouts.valid_fields(code, row)
            note = source.qualification
        fields = [
            {"label": (english, persian), "value": counts[key]}
            for key, english, persian in definitions
            if key in counts
        ]
        if not fields:
            return []
        cards.append(
            {
                "product": fact["tool"].partition(".")[0],
                "caption": caption,
                "fields": fields,
                "note": note,
                "more_pages": row.get("more_pages") is True,
            }
        )
    return cards
