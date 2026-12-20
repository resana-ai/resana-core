"""An answer that is too long for the model is cut at whole rows, and says so in words: how many
rows are shown, of how many, and which inputs of the tool ask for less."""

import json
from typing import Any

CUT = "cut"
_TEXT = 300  # a text shorter than this is never cut


def size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str))


def _biggest(value: Any, path: tuple[Any, ...] = ()) -> tuple[int, tuple[Any, ...], Any] | None:
    """The largest list of several rows, else the largest long text: (size, where, itself)."""
    lists: list[tuple[int, tuple[Any, ...], Any]] = []
    texts: list[tuple[int, tuple[Any, ...], Any]] = []

    def walk(node: Any, at: tuple[Any, ...]) -> None:
        if isinstance(node, str) and len(node) > _TEXT:
            texts.append((len(node), at, node))
        elif isinstance(node, list):
            if len(node) > 1:
                lists.append((size(node), at, node))
            for n, item in enumerate(node):
                walk(item, (*at, n))
        elif isinstance(node, dict):
            for key, item in node.items():
                walk(item, (*at, key))

    walk(value, path)
    for found in (lists, texts):
        if found:
            return max(found, key=lambda f: f[0])
    return None


def _put(value: Any, path: tuple[Any, ...], new: Any) -> Any:
    """``value`` with ``new`` at ``path``; the original is not changed."""
    if not path:
        return new
    copy = list(value) if isinstance(value, list) else dict(value)
    copy[path[0]] = _put(value[path[0]], path[1:], new)
    return copy


def shorten(result: Any, limit: int, narrow: tuple[str, ...] = ()) -> Any:
    """``result`` in at most ``limit`` characters, as whole rows with a ``cut`` note in front."""
    if size(result) <= limit:
        return result
    how = f"ask again with a narrower {', '.join(narrow)}" if narrow else "no input asks for less"
    kept: dict[tuple[Any, ...], str] = {}

    def noted(value: Any) -> dict[str, Any]:
        note = f"cut: {'; '.join(kept.values())}; {how}"
        rest = value if isinstance(value, dict) else {"result": value}
        return {CUT: note, **{k: v for k, v in rest.items() if k != CUT}}

    value = result
    whole: dict[tuple[Any, ...], int] = {}
    for _ in range(40):
        found = _biggest(value)
        if found is None:
            break
        _, path, node = found
        whole.setdefault(path, len(node))
        unit = "" if isinstance(node, list) else " characters"
        name = ".".join(str(p) for p in path if not isinstance(p, int)) or "rows"
        low, high = (1, len(node) - 1) if isinstance(node, list) else (_TEXT // 2, len(node) - 1)
        while low < high:  # the most that still fits
            middle = (low + high + 1) // 2
            kept[path] = f"{middle} of {whole[path]}{unit} shown in {name}"
            if size(noted(_put(value, path, node[:middle]))) <= limit:
                low = middle
            else:
                high = middle - 1
        kept[path] = f"{low} of {whole[path]}{unit} shown in {name}"
        value = _put(value, path, node[:low])
        # what lay deeper in the rows that went is no longer worth a word
        for deeper in [p for p in kept if p != path and p[: len(path)] == path]:
            del kept[deeper]
        if size(noted(value)) <= limit:
            return noted(value)
    # nothing left to cut at a boundary: many small fields
    text = json.dumps(result, ensure_ascii=False, default=str)
    note = f"cut: the first part of {len(text)} characters is shown; {how}"
    return {CUT: note, "beginning": text[: max(0, limit - len(note) - 60) // 2]}
