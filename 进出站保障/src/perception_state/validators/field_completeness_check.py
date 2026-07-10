from __future__ import annotations


def check_required_fields(row: dict, required: list[str]) -> list[str]:
    return [f for f in required if f not in row or row[f] in (None, "")]

