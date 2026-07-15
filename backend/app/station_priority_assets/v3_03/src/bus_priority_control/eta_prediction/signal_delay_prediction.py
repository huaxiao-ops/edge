from __future__ import annotations

from perception_state.models import SignalState, VehicleState


def estimate_signal_wait(vehicle: VehicleState, signal: SignalState | None) -> tuple[float, str]:
    if signal is None or vehicle.actual_stopline_time_s is not None:
        return 0.0, "no_signal_wait_needed_or_unavailable"
    if signal.is_target_bus_phase:
        return 0.0, "current_target_green"
    if signal.time_to_next_priority_green_s is not None:
        return max(signal.time_to_next_priority_green_s, 0.0), "wait_until_next_priority_green"
    if signal.remaining_phase_time_s is not None:
        return max(signal.remaining_phase_time_s, 0.0), "remaining_phase_proxy_fallback"
    return 0.0, "signal_unavailable_zero"
