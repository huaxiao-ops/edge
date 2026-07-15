from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.station_priority_runtime_adapter import (  # noqa: E402
    ASSET_ROOT,
    PlatformAlgorithmExecutor,
    PlatformTraCIFacade,
    StationPriorityPerceptionProjector,
)
from bus_priority_control.command import ControlCommand, SIGNAL_PRIORITY_REQUEST  # noqa: E402
from bus_priority_control.executors.traci_executor import TraCIExecutor  # noqa: E402
from bus_priority_control.input_context import load_controller_config  # noqa: E402
from perception_state.models import SignalState  # noqa: E402


class FakeRuntimeManager:
    def __init__(self) -> None:
        self.phase = 0
        self.calls: list[dict[str, Any]] = []
        self.results: dict[str, dict[str, Any]] = {}

    def signal_status(self, scene_id: int, signal_id: str) -> dict[str, Any]:
        return {"current_phase": self.phase, "remainingS": 20.0, "tlLogicId": signal_id}

    def set_phase_duration(
        self,
        scene_id: int,
        signal_id: str,
        target_phase: int,
        duration_s: float,
        command_key: str,
    ) -> dict[str, Any]:
        if command_key in self.results:
            return dict(self.results[command_key])
        result = {
            "state": "applied",
            "source": "fake-shared-sumo",
            "simTimeS": 100.0,
            "previousNextSwitchSimTimeS": 120.0,
            "nextSwitchSimTimeS": 100.0 + duration_s,
            "duration": duration_s - 20.0,
        }
        self.calls.append(
            {
                "sceneId": scene_id,
                "signalId": signal_id,
                "targetPhase": target_phase,
                "durationS": duration_s,
                "commandKey": command_key,
            }
        )
        self.results[command_key] = result
        return dict(result)

    def slow_down(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"state": "applied"}

    def hold_vehicle(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"state": "applied"}


def make_executor(runtime: FakeRuntimeManager) -> tuple[PlatformAlgorithmExecutor, Any]:
    config = load_controller_config(ASSET_ROOT / "config" / "control_model_params.yaml")
    facade = PlatformTraCIFacade(runtime, 7, "control-run-test")
    delegate = TraCIExecutor(
        Path("."),
        config.sumo_stop_id,
        signal_supply_config={
            "fixed_extension_s": config.fixed_extension_s,
            "countdown_no_request_s": config.green_countdown_no_request_s,
            "request_lead_max_s": config.request_lead_max_s,
            "intersection_id": config.sumo_junction_id,
            "compensation_phase_ids": config.compensation_phase_ids,
            "compensation_reduction_s": config.compensation_reduction_s,
            "base_phase_durations_s": config.base_phase_durations_s,
        },
    )
    delegate.traci = facade
    return PlatformAlgorithmExecutor(delegate, facade), config


def eligible_signal(phase: int = 0, remaining: float = 20.0) -> SignalState:
    return SignalState(
        sim_time_s=100.0,
        signal_id="J9",
        current_phase=phase,
        phase_state="GGrrrrrrrrrrr" if phase == 0 else "rrrrrGGGrGGrr",
        remaining_phase_time_s=remaining,
        is_target_bus_phase=phase == 0,
        nominal_green_end_s=100.0 + remaining,
        max_extension_available_s=8.0,
        next_phase_reducible_s=8.0,
        signal_supply_state="NORMAL",
    )


def test_projector_contract() -> None:
    runtime = FakeRuntimeManager()
    executor, config = make_executor(runtime)
    projector = StationPriorityPerceptionProjector()
    context = projector.build_context(
        {
            "simTimeS": 100.0,
            "perceptionRunId": "perception-run-test",
            "controlRunId": "control-run-test",
            "vehicles": [
                {
                    "vehicleId": "v3_target_bus_01",
                    "edgeId": "102",
                    "laneId": "102_1",
                    "lanePositionM": 10.0,
                    "routeIndex": projector.static.route_edges.index("102"),
                    "speedMps": 8.0,
                    "accelerationMps2": 0.2,
                }
            ],
            "lanes": [
                {
                    "segment": "J9-J10",
                    "laneId": "J9-J10",
                    "vehicleCount": 5,
                    "averageSpeedKph": 28.8,
                    "queueCount": 2,
                    "stoppedCount": 1,
                }
            ],
            "signals": [
                {
                    "junctionId": "J9",
                    "tlLogicId": "J9",
                    "phaseIndex": 0,
                    "rawState": "GGrrrrrrrrrrr",
                    "remainingS": 20.0,
                }
            ],
        },
        executor,
        config,
    )
    assert context.target_bus_ids[0] == "v3_target_bus_01"
    assert context.target_bus_ids[-1] == "v3_target_bus_21"
    assert len(context.target_bus_ids) == 21
    assert context.vehicles["v3_target_bus_01"].current_stage == "between_upstream_and_j9_stopline"
    assert context.vehicles["v3_target_bus_01"].distance_to_stopline_m is not None
    assert context.lane_state and context.lane_state.mean_speed_mps == 8.0
    assert context.signal_state and context.signal_state.is_target_bus_phase
    assert context.signal_state.remaining_phase_time_s == 20.0


def test_extension_gate_and_idempotency() -> None:
    runtime = FakeRuntimeManager()
    executor, _config = make_executor(runtime)
    command = ControlCommand(
        vehicle_id="v3_target_bus_02",
        pair_id="pair_01",
        command_type=SIGNAL_PRIORITY_REQUEST,
        start_time_s=100.0,
        target_intersection_id="J9",
        target_phase_id="J9_priority_phase",
        requested_extension_s=8.0,
        source_decision_id="100.0:pair_01:signal_request_only",
    )
    signal = eligible_signal()
    result = executor.execute(command, {"signal_remaining_phase_time_s": 20.0, "signal_state": signal})
    assert result["execution_status"] == "accepted"
    assert result["executed_extension_s"] == 8.0
    assert result["previousNextSwitchSimTimeS"] == 120.0
    assert result["nextSwitchSimTimeS"] == 128.0
    assert len(runtime.calls) == 1
    duplicate = executor.execute(command, {"signal_remaining_phase_time_s": 20.0, "signal_state": signal})
    assert duplicate["execution_status"] == "accepted"
    assert duplicate["nextSwitchSimTimeS"] == 128.0
    assert len(runtime.calls) == 1

    other_runtime = FakeRuntimeManager()
    other_runtime.phase = 3
    rejected_executor, _config = make_executor(other_runtime)
    rejected = rejected_executor.execute(
        command,
        {"signal_remaining_phase_time_s": 20.0, "signal_state": eligible_signal(phase=3)},
    )
    assert rejected["execution_status"] == "rejected"
    assert rejected["reject_reason"] == "not_A_priority_green"
    assert not other_runtime.calls


def test_original_compensation_cycle() -> None:
    runtime = FakeRuntimeManager()
    executor, _config = make_executor(runtime)
    executor.delegate.signal_supply_state = executor.delegate.PRIORITY_CYCLE
    executor.delegate.pending_recovery_s = 8.0
    executor.delegate.last_phase = 8
    executor.apply_signal_debt_if_possible(200.0, eligible_signal(phase=0, remaining=65.0))
    runtime.phase = 3
    executor.apply_signal_debt_if_possible(265.0, eligible_signal(phase=3, remaining=60.0))
    runtime.phase = 6
    executor.apply_signal_debt_if_possible(330.0, eligible_signal(phase=6, remaining=23.0))
    runtime.phase = 8
    executor.apply_signal_debt_if_possible(355.0, eligible_signal(phase=8, remaining=2.0))
    runtime.phase = 0
    executor.apply_signal_debt_if_possible(357.0, eligible_signal(phase=0, remaining=65.0))
    assert [round(item["durationS"], 1) for item in runtime.calls] == [62.0, 57.0, 21.0]
    assert executor.signal_supply_state == "NORMAL"
    assert executor.pending_recovery_s == 0.0


if __name__ == "__main__":
    test_projector_contract()
    test_extension_gate_and_idempotency()
    test_original_compensation_cycle()
    print("station priority runtime adapter tests passed")
