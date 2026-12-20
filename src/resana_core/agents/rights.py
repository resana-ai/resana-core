"""Keep the workplace-rights playbook grounded in Separ's approved sources."""

from typing import Any


def answer(fact: Any, selection: str, locale: str) -> str | None:
    """A model can prioritize an approved text, never change it or invent an answer."""
    if not isinstance(fact, dict) or "cut" in fact:
        return None
    fa = locale == "fa"
    if fact.get("outcome") == "working":
        return (
            "سپر هنوز پاسخ را آماده می‌کند. کمی بعد همین پرسش را دوباره بپرسید."
            if fa
            else "Separ is still preparing the answer. Ask the same question again shortly."
        )
    if fact.get("outcome") == "refused":
        return (
            "سپر برای این پرسش پاسخ مستندی در منابع تأییدشده پیدا نکرد. می‌توانید از وکیل کار کمک بگیرید."
            if fa
            else "Separ found no answer in its approved sources. A labour lawyer can help."
        )
    texts = fact.get("approved_texts")
    if fact.get("outcome") != "answered" or not isinstance(texts, list) or not texts:
        return None
    for row in texts:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key].strip() for key in ("source", "text")
        ):
            return None
    # Never display a partial sentence or omit other references that may qualify it.
    ranked = sorted(texts, key=lambda row: row["source"] not in selection)
    disclaimer = (
        "متن منابع تأییدشدهٔ سپر را می‌خوانید. برای بررسی شرایط خود از وکیل کار کمک بگیرید."
        if fa
        else "These are approved texts from Separ. A labour lawyer can review your circumstances."
    )
    return "\n\n".join([disclaimer, *(f"{r['source']}\n{r['text']}" for r in ranked)])
