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
    StationPriorityRuntimeSession,
)
from app.store import PlatformStore  # noqa: E402
from bus_priority_control.command import (  # noqa: E402
    HOLD_COMMAND,
    SIGNAL_PRIORITY_REQUEST,
    SPEED_GUIDANCE_COMMAND,
    ControlCommand,
)
from bus_priority_control.executors.traci_executor import TraCIExecutor  # noqa: E402
from bus_priority_control.input_context import ControlContext, load_controller_config  # noqa: E402
from perception_state.models import LaneState, SignalState, VehicleState  # noqa: E402


class FakeRuntimeManager:
    def __init__(self) -> None:
        self.phase = 0
        self.calls: list[dict[str, Any]] = []
        self.speed_calls: list[dict[str, Any]] = []
        self.hold_calls: list[dict[str, Any]] = []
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

    def slow_down(
        self,
        scene_id: int,
        vehicle_id: str,
        speed_mps: float,
        duration_s: float,
        command_key: str,
    ) -> dict[str, Any]:
        if command_key not in self.results:
            self.speed_calls.append(
                {
                    "sceneId": scene_id,
                    "vehicleId": vehicle_id,
                    "speedMps": speed_mps,
                    "durationS": duration_s,
                    "commandKey": command_key,
                }
            )
            self.results[command_key] = {"state": "applied", "targetSpeedMps": speed_mps}
        return dict(self.results[command_key])

    def hold_vehicle(
        self,
        scene_id: int,
        vehicle_id: str,
        stop_id: str,
        duration_s: float,
        command_key: str,
    ) -> dict[str, Any]:
        if command_key not in self.results:
            self.hold_calls.append(
                {
                    "sceneId": scene_id,
                    "vehicleId": vehicle_id,
                    "stopId": stop_id,
                    "durationS": duration_s,
                    "commandKey": command_key,
                }
            )
            self.results[command_key] = {"state": "applied", "durationS": duration_s}
        return dict(self.results[command_key])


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


def test_vehicle_commands_and_idempotency() -> None:
    runtime = FakeRuntimeManager()
    executor, _config = make_executor(runtime)
    speed_command = ControlCommand(
        vehicle_id="v3_target_bus_03",
        pair_id="pair_02",
        command_type=SPEED_GUIDANCE_COMMAND,
        start_time_s=130.0,
        duration_s=20.0,
        target_speed_mps=6.5,
        source_decision_id="130.0:pair_02:late_speed_guidance_only",
    )
    speed_result = executor.execute(speed_command, {})
    assert speed_result["execution_status"] == "accepted"
    assert speed_result["executed_speed_mps"] == 6.5
    assert speed_result["platform_ack"]["targetSpeedMps"] == 6.5
    assert len(runtime.speed_calls) == 1
    executor.execute(speed_command, {})
    assert len(runtime.speed_calls) == 1

    hold_command = ControlCommand(
        vehicle_id="v3_target_bus_04",
        pair_id="pair_03",
        command_type=HOLD_COMMAND,
        start_time_s=140.0,
        duration_s=12.0,
        source_decision_id="140.0:pair_03:hold",
    )
    hold_result = executor.execute(hold_command, {})
    assert hold_result["execution_status"] == "accepted"
    assert hold_result["executed_value"] == 12.0
    assert hold_result["platform_ack"]["durationS"] == 12.0
    assert len(runtime.hold_calls) == 1
    executor.execute(hold_command, {})
    assert len(runtime.hold_calls) == 1


def test_runtime_command_view_contract() -> None:
    store = PlatformStore.__new__(PlatformStore)
    cases = [
        {
            "pairId": "pair_01",
            "caseId": "case_01",
            "frontBusId": "v3_target_bus_01",
            "status": "late",
            "statusLabel": "晚到公交",
            "tone": "warn",
            "actionType": "signal_request_plus_speed_guidance",
        },
        {
            "pairId": "pair_02",
            "caseId": "case_02",
            "frontBusId": "v3_target_bus_03",
            "status": "early",
            "statusLabel": "早到公交",
            "tone": "good",
            "actionType": "hold",
        },
    ]
    result = {
        "commands": [
            {
                "command_type": SIGNAL_PRIORITY_REQUEST,
                "source_decision_id": "150.0:pair_01:signal_request_plus_speed_guidance",
                "pair_id": "pair_01",
                "bus_id": "v3_target_bus_02",
                "timestamp": 150.0,
                "requested_extension_s": 8.0,
                "execution_status": "accepted",
            },
            {
                "command_type": SPEED_GUIDANCE_COMMAND,
                "source_decision_id": "150.0:pair_01:signal_request_plus_speed_guidance",
                "pair_id": "pair_01",
                "bus_id": "v3_target_bus_02",
                "timestamp": 150.0,
                "duration_s": 20.0,
                "target_speed_mps": 6.5,
                "execution_status": "accepted",
            },
            {
                "command_type": HOLD_COMMAND,
                "source_decision_id": "160.0:pair_02:hold",
                "pair_id": "pair_02",
                "bus_id": "v3_target_bus_04",
                "timestamp": 160.0,
                "duration_s": 12.0,
                "execution_status": "accepted",
            },
        ]
    }
    rows = store._station_priority_algorithm_commands(result, cases, "control-run-test")
    by_type = {row["commandType"]: row for row in rows}
    assert by_type[SIGNAL_PRIORITY_REQUEST]["kind"] == "green-extension"
    assert by_type[SIGNAL_PRIORITY_REQUEST]["kindLabel"] == "信号绿延"
    assert by_type[SPEED_GUIDANCE_COMMAND]["kind"] == "speed-guidance"
    assert by_type[SPEED_GUIDANCE_COMMAND]["targetSpeedKph"] == 23.4
    assert by_type[HOLD_COMMAND]["kind"] == "station-hold"
    assert by_type[HOLD_COMMAND]["holdSeconds"] == 12


def test_current_classification_only_keeps_active_rear_bus() -> None:
    decisions = {
        "pair_15": {
            "pair_id": "pair_15",
            "front_bus_id": "v3_target_bus_15",
            "rear_bus_id": "v3_target_bus_16",
            "predicted_status": "predicted_early",
        },
        "pair_16": {
            "pair_id": "pair_16",
            "front_bus_id": "v3_target_bus_16",
            "rear_bus_id": "v3_target_bus_17",
            "predicted_status": "predicted_late",
        },
        "pair_17": {
            "pair_id": "pair_17",
            "front_bus_id": "v3_target_bus_17",
            "rear_bus_id": "v3_target_bus_18",
            "predicted_status": "predicted_on_time",
        },
    }
    context = ControlContext(
        sim_time_s=3000.0,
        vehicles={
            "v3_target_bus_16": VehicleState(
                sim_time_s=3000.0,
                bus_id="v3_target_bus_16",
                sequence=16,
                is_loaded=False,
                current_stage="arrived_j9_downstream_stop",
                upstream_stop_arrival_time_s=2500.0,
                actual_downstream_arrival_s=2800.0,
            ),
            "v3_target_bus_17": VehicleState(
                sim_time_s=3000.0,
                bus_id="v3_target_bus_17",
                sequence=17,
                is_loaded=True,
                current_stage="arrived_j9_downstream_stop",
                upstream_stop_arrival_time_s=2650.0,
                actual_downstream_arrival_s=2950.0,
            ),
            "v3_target_bus_18": VehicleState(
                sim_time_s=3000.0,
                bus_id="v3_target_bus_18",
                sequence=18,
                is_loaded=True,
                current_stage="between_clearance_and_downstream_stop",
                upstream_stop_arrival_time_s=2850.0,
            ),
        },
        lane_state=LaneState(sim_time_s=3000.0, lane_key="j9_approach"),
        signal_state=None,
        target_bus_ids=["v3_target_bus_16", "v3_target_bus_17", "v3_target_bus_18"],
    )
    current = StationPriorityRuntimeSession._active_decisions(decisions, context)
    assert [row["pair_id"] for row in current] == ["pair_17"]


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


def test_station_effect_status_uses_completed_headway() -> None:
    store = PlatformStore.__new__(PlatformStore)
    effects = store._station_priority_algorithm_effects(
        {
            "pairRecords": [
                {
                    "pair_id": "pair_04",
                    "rear_bus_id": "v3_target_bus_05",
                    "expected_headway_after_control_s": 172.0,
                    "actual_headway_after_control_s": 180.0,
                },
                {
                    "pair_id": "pair_05",
                    "rear_bus_id": "v3_target_bus_06",
                    "actual_headway_after_control_s": 140.0,
                },
            ]
        },
        [],
        [],
    )
    assert effects[0]["result"] == "有效"
    assert effects[0]["optimizationTime"] == "偏差 8.0s"
    assert effects[1]["result"] == "未恢复"
    assert effects[1]["optimizationSeconds"] is None
    assert effects[1]["optimizationTime"] == "无预测基准"


if __name__ == "__main__":
    test_projector_contract()
    test_extension_gate_and_idempotency()
    test_vehicle_commands_and_idempotency()
    test_runtime_command_view_contract()
    test_current_classification_only_keeps_active_rear_bus()
    test_original_compensation_cycle()
    test_station_effect_status_uses_completed_headway()
    print("station priority runtime adapter tests passed")
