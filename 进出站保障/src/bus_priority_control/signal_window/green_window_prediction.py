from __future__ import annotations

from perception_state.models import SignalState


def normal_green_end(signal: SignalState) -> float | None:
    return signal.nominal_green_end_s


def extended_green_end(signal: SignalState, executable_extension_s: float) -> float | None:
    if signal.nominal_green_end_s is None:
        return None
    return signal.nominal_green_end_s + executable_extension_s

