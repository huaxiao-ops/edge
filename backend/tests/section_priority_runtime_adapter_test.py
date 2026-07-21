from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.section_priority_runtime_adapter import SectionPrioritySession  # noqa: E402


class FakeRuntimeManager:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.results: dict[str, dict[str, Any]] = {}

    def change_lane(
        self,
        scene_id: int,
        vehicle_id: str,
        lane_index: int,
        duration_s: float,
        command_key: str,
    ) -> dict[str, Any]:
        if command_key in self.results:
            return dict(self.results[command_key])
        result = {
            "state": "applied",
            "source": "fake-shared-sumo",
            "vehicleId": vehicle_id,
            "previousLaneIndex": 0,
            "laneIndex": lane_index,
            "duration": duration_s,
            "simTimeS": 100.0,
        }
        self.calls.append({"action": "change-lane", "sceneId": scene_id, "commandKey": command_key, **result})
        self.results[command_key] = result
        return dict(result)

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
        previous_remaining = 3.0
        previous_next_switch = 113.0
        applied_extension = duration_s - previous_remaining
        result = {
            "state": "applied",
            "source": "fake-shared-sumo",
            "signalId": signal_id,
            "targetPhase": target_phase,
            "simTimeS": 110.0,
            "durationS": duration_s,
            "previousRemainingS": previous_remaining,
            "remainingS": duration_s,
            "duration": applied_extension,
            "previousNextSwitchSimTimeS": previous_next_switch,
            "nextSwitchSimTimeS": previous_next_switch + applied_extension,
        }
        self.calls.append({"action": "set-phase-duration", "sceneId": scene_id, "commandKey": command_key, **result})
        self.results[command_key] = result
        return dict(result)


def snapshot(
    sim_time: float,
    edge_id: str,
    lane_position: float = 0.0,
    lane_index: int = 0,
    remaining_s: float = 3.0,
) -> dict[str, Any]:
    return {
        "simTimeS": sim_time,
        "vehicles": [
            {
                "vehicleId": "v3_target_bus_01",
                "routeId": "v3_route_8_5_to_12",
                "edgeId": edge_id,
                "laneId": "%s_%s" % (edge_id, lane_index),
                "laneIndex": lane_index,
                "lanePositionM": lane_position,
                "speedMps": 10.0,
                "speedKph": 36.0,
                "leader": None,
                "nextTls": [] if edge_id == "117" else [
                    {
                        "tlLogicId": "J12",
                        "linkIndex": 1,
                        "distanceM": 500.0 if edge_id == "259" else 50.0,
                        "state": "G",
                    }
                ],
            }
        ],
        "lanes": [
            {
                "laneId": "201_0",
                "queueCount": 10,
                "meanSpeedMps": 1.0,
                "averageSpeedKph": 3.6,
                "occupancy": 80.0,
            },
            {
                "laneId": "201_1",
                "queueCount": 0,
                "meanSpeedMps": 10.0,
                "averageSpeedKph": 36.0,
                "occupancy": 0.0,
            },
            {
                "laneId": "201_2",
                "queueCount": 4,
                "meanSpeedMps": 4.0,
                "averageSpeedKph": 14.4,
                "occupancy": 30.0,
            },
        ],
        "signals": [
            {
                "junctionId": "J12",
                "tlLogicId": "J12",
                "phaseIndex": 0,
                "rawState": "GGGG",
                "remainingS": remaining_s,
                "nextSwitchSimTimeS": sim_time + remaining_s,
            }
        ],
    }


def test_original_controller_on_shared_runtime() -> None:
    runtime = FakeRuntimeManager()
    session = SectionPrioritySession(runtime, 5, 9, "section-run-test")
    first = session.tick(snapshot(100.0, "259", 10.0))
    assert any(row.get("kind") == "lane-guidance" for row in first["commands"])
    assert first["summary"]["metrics"]["segment"] == "J11_to_J12"
    assert first["summary"]["metrics"]["segmentLabel"] == "J11-J12"
    assert first["summary"]["currentVehicleSpeeds"] == []
    second = session.tick(snapshot(110.0, "201", 40.0, lane_index=1))
    assert [row["vehicleId"] for row in second["summary"]["currentVehicleSpeeds"]] == ["v3_target_bus_01"]
    assert {row["laneId"] for row in second["summary"]["currentLaneSpeeds"]} == {"201_0", "201_1", "201_2"}
    signal = next(row for row in second["commands"] if row.get("kind") == "green-extension")
    assert signal["requestedSeconds"] == 15
    assert signal["appliedSeconds"] == 15
    assert signal["remainingBeforeS"] == 3
    assert signal["remainingAfterS"] == 18
    assert signal["executionStatus"] == "accepted"
    assert signal["previousNextSwitchSimTimeS"] == 113.0
    assert signal["nextSwitchSimTimeS"] == 128.0
    signal_call = next(row for row in runtime.calls if row["action"] == "set-phase-duration")
    assert signal_call["durationS"] == 18.0
    assert signal_call["duration"] == 15.0
    duplicate = session.tick(snapshot(110.0, "201", 40.0, lane_index=1))
    assert len([row for row in duplicate["commands"] if row.get("kind") == "green-extension"]) == 1
    successive = session.tick(snapshot(111.0, "201", 50.0, lane_index=1, remaining_s=17.0))
    assert len([row for row in successive["commands"] if row.get("kind") == "green-extension"]) == 1
    completed = session.tick(snapshot(130.0, "117", 5.0))
    assert completed["effects"] and completed["effects"][0]["busId"] == "v3_target_bus_01"
    assert [row["action"] for row in runtime.calls].count("set-phase-duration") == 1


def test_departed_leader_does_not_stop_control_session() -> None:
    runtime = FakeRuntimeManager()
    session = SectionPrioritySession(runtime, 5, 10, "section-run-missing-leader")
    frame = snapshot(100.0, "259", 10.0)
    frame["vehicles"][0]["leader"] = {
        "vehicleId": "departed-background-vehicle",
        "gapM": 3.0,
    }
    result = session.tick(frame)
    assert result["summary"]["runStatus"] == "running"
    assert any(row.get("kind") == "lane-guidance" for row in result["commands"])


if __name__ == "__main__":
    test_original_controller_on_shared_runtime()
    test_departed_leader_does_not_stop_control_session()
    print("section priority runtime adapter tests passed")
