"""What a newer set of product files would change at Core, compared with the registered one.

Run: ``python scripts/compare_manifests.py <old folder> <new folder> [product.tool ...]``. Each file
is compared whole. The only difference let through is a tool named on the command line, added as
``read``. Anything else is printed and ends with 1, so nothing is registered by accident.
"""

import sys
from pathlib import Path
from typing import Any

import yaml


def differences(old: Any, new: Any, at: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for key in sorted({*old, *new}, key=str):
            where = f"{at}.{key}" if at else str(key)
            if key not in old:
                out.append(f"added {where}: {new[key]!r}")
            elif key not in new:
                out.append(f"removed {where}: {old[key]!r}")
            else:
                out += differences(old[key], new[key], where)
        return out
    return [] if old == new else [f"changed {at}: {old!r} -> {new!r}"]


def main(old: Path, new: Path, allowed: set[str]) -> int:
    bad = 0
    files = sorted({p.name for p in [*old.glob("*.yaml"), *new.glob("*.yaml")]})
    for name in files:
        if not (old / name).is_file() or not (new / name).is_file():
            print(f"{name}: only in one of the folders")
            bad += 1
            continue
        a, b = (yaml.safe_load((d / name).read_text(encoding="utf-8")) for d in (old, new))
        product = b["id"]
        said = {
            f"added tools.{t.split('.', 1)[1]}: 'read'"
            for t in allowed
            if t.startswith(f"{product}.")
        }
        found = differences(a, b)
        rest = [d for d in found if d not in said]
        bad += len(rest)
        print(f"{product}: {len(found)} differences, {len(rest)} not allowed")
        for line in rest:
            print(f"  {line[:300]}")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), set(sys.argv[3:])))
