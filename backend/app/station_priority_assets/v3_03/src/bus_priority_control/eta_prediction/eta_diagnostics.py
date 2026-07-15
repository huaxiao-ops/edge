from __future__ import annotations

from dataclasses import asdict

from .eta_models import PredictionResult


def prediction_to_log_row(result: PredictionResult) -> dict:
    row = asdict(result)
    row["confidence_reasons"] = ";".join(result.confidence_reasons)
    row["missing_inputs"] = ";".join(result.missing_inputs)
    row.pop("data_quality", None)
    return row

