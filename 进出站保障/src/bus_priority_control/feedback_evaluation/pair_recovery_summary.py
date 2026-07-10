from __future__ import annotations


def summarize_recovery(theory_rows: list[dict]) -> dict:
    total = len(theory_rows)
    recovered = sum(1 for r in theory_rows if str(r.get("recovered_to_150_210", "")).lower() == "true")
    return {"pair_count": total, "recovered_pair_count": recovered, "recovery_ratio": (recovered / total if total else 0.0)}

