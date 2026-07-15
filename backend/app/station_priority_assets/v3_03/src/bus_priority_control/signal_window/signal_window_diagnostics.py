from __future__ import annotations

from dataclasses import asdict

from .signal_window_models import SignalScenarioResult


def signal_result_to_log_row(result: SignalScenarioResult) -> dict:
    return asdict(result)

