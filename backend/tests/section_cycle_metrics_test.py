from __future__ import annotations

import sys
import tempfile
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.section_cycle_metrics import (  # noqa: E402
    SectionCycleMetricTracker,
    aggregate_baseline_cycles,
    build_section_metric_config,
    compare_control_cycle,
)


def vehicle(vehicle_id: str, edge_id: str, sim_time_s: float, position_m: float, speed_mps: float = 10.0):
    return {
        "vehicleId": vehicle_id,
        "targetBus": True,
        "routeId": "target-route",
        "edgeId": edge_id,
        "lanePositionM": position_m,
        "speedMps": speed_mps,
        "simTimeS": sim_time_s,
    }


def metric_config(expected_ids: list[str]) -> dict:
    return {
        "fingerprint": "fixture-fingerprint",
        "metricVersion": "j11-j12-v1",
        "expectedVehicleIds": expected_ids,
        "edgeLengthsM": {"255": 100.0, "201": 50.0, "117": 30.0},
    }


def complete_cycle(mode: str = "baseline", speed_factor: float = 1.0) -> dict:
    tracker = SectionCycleMetricTracker("run-1", 5, 9, mode, metric_config(["bus-1", "bus-2"]), 1_000)
    tracker.update([vehicle("bus-1", "255", 10, 5, 10)], 10)
    tracker.update([vehicle("bus-2", "255", 12, 10, 8)], 12)
    tracker.update([vehicle("bus-1", "201", 15, 20, 0), vehicle("bus-2", "201", 15, 10, 0.5)], 15)
    tracker.update([vehicle("bus-1", "117", 20 / speed_factor, 5, 10)], 20 / speed_factor)
    tracker.update([vehicle("bus-2", "117", 24 / speed_factor, 8, 8)], 24 / speed_factor)
    return tracker.finalize("target-buses-completed", 2_000)


def test_complete_cycle_uses_j11_j12_distance() -> None:
    cycle = complete_cycle()
    assert cycle["status"] == "completed"
    assert cycle["expectedBusCount"] == 2
    assert cycle["completedBusCount"] == 2
    first = next(row for row in cycle["vehicleResults"] if row["vehicleId"] == "bus-1")
    assert first["distanceM"] == 150.0
    assert first["travelTimeS"] == 10.0
    assert first["averageSpeedKph"] == 54.0
    assert first["stoppedTimeS"] > 0


def test_incomplete_cycle_is_invalid() -> None:
    tracker = SectionCycleMetricTracker("run-timeout", 5, 9, "baseline", metric_config(["bus-1", "bus-2"]), 1_000)
    tracker.update([vehicle("bus-1", "255", 10, 0)], 10)
    tracker.update([vehicle("bus-1", "117", 20, 5)], 20)
    cycle = tracker.finalize("max-sim-time", 2_000)
    assert cycle["status"] == "invalid"
    assert cycle["completedBusCount"] == 1


def test_baseline_aggregation_and_paired_control_comparison() -> None:
    first = complete_cycle()
    second = complete_cycle()
    aggregate = aggregate_baseline_cycles([first, second])
    assert aggregate["cycleCount"] == 2
    assert aggregate["sampleCount"] == 2
    assert all(row["sampleCount"] == 2 for row in aggregate["vehicleResults"])
    control = complete_cycle(mode="control", speed_factor=1.2)
    comparison = compare_control_cycle(control, aggregate)
    assert comparison["pairedSampleCount"] == 2
    assert comparison["controlAverageSpeedKph"] > comparison["baselineAverageSpeedKph"]
    assert comparison["improvementPct"] > 0


def test_asset_change_invalidates_fingerprint() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        assets = root / "assets"
        assets.mkdir()
        (assets / "scene.net.xml").write_text(
            '<net><edge id="255"><lane id="255_0" length="100"/></edge>'
            '<edge id="201"><lane id="201_0" length="50"/></edge>'
            '<edge id="117"><lane id="117_0" length="30"/></edge></net>',
            encoding="utf-8",
        )
        route_path = assets / "scene.rou.xml"
        route_path.write_text(
            '<routes><route id="target" edges="255 201 117"/>'
            '<vehicle id="target_bus_01" type="target_bus" route="target"/></routes>',
            encoding="utf-8",
        )
        (assets / "scene.sumocfg").write_text(
            '<configuration><input><net-file value="scene.net.xml"/>'
            '<route-files value="scene.rou.xml"/></input>'
            '<output><tripinfo-output value="tripinfo.xml"/></output></configuration>',
            encoding="utf-8",
        )
        output_path = assets / "tripinfo.xml"
        output_path.write_text("<tripinfos/>", encoding="utf-8")
        scene = {
            "semanticObjects": {
                "perceptionSumo": {"enabled": True, "sumocfgPath": "assets/scene.sumocfg"}
            }
        }
        initial = build_section_metric_config(scene, root)
        assert initial["expectedVehicleIds"] == ["target_bus_01"]
        output_path.write_text("<tripinfos><tripinfo id=\"runtime-output\"/></tripinfos>", encoding="utf-8")
        assert build_section_metric_config(scene, root)["fingerprint"] == initial["fingerprint"]
        route_path.write_text(route_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        changed = build_section_metric_config(scene, root)
        assert initial["fingerprint"] != changed["fingerprint"]


if __name__ == "__main__":
    test_complete_cycle_uses_j11_j12_distance()
    test_incomplete_cycle_is_invalid()
    test_baseline_aggregation_and_paired_control_comparison()
    test_asset_change_invalidates_fingerprint()
    print("section cycle metrics tests passed")
