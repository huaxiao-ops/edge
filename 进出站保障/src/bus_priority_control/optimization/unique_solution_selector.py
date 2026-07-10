from __future__ import annotations

from typing import Any


def choose_min_objective(options: list[dict[str, Any]], tie_key: str | None = None, reverse_tie: bool = False) -> dict[str, Any] | None:
    if not options:
        return None
    if tie_key:
        return sorted(options, key=lambda x: (x["objective"], -x[tie_key] if reverse_tie else x[tie_key]))[0]
    return min(options, key=lambda x: x["objective"])

