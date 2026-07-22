from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.control_evaluation import ControlEvaluationManager
from app.database import PlatformDatabase
from app.database_schema import SQLITE_TELEMETRY_SCHEMA_SQL
from app.station_priority_runtime_adapter import StationPriorityRuntimeSession


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value, fallback):
    try:
        return json.loads(value) if isinstance(value, str) else value
    except Exception:
        return fallback


def manifest(key: str, source: str):
    return {
        "version": "1.0.0",
        "evaluation": {
            "etaSource": source,
            "checkpointVersion": "%s-v1" % key,
            "punctuality": {
                "checkpointKey": "downstream_arrival",
                "mode": "headway-band",
                "minimumParameter": "onTimeMinS",
                "maximumParameter": "onTimeMaxS",
                "targetParameter": "targetHeadwayS",
            } if key == "station" else {},
        },
        "parameterFields": [{"key": "targetHeadwayS", "label": "目标车头时距", "unit": "秒"}],
    }


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="control-evaluation-") as temp:
        database = PlatformDatabase(Path(temp) / "evaluation.sqlite3")
        with database.connect() as conn:
            conn.executescript(SQLITE_TELEMETRY_SCHEMA_SQL)
            conn.execute(
                """
                CREATE TABLE control_runtime_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    task_id INTEGER NOT NULL,
                    scene_id INTEGER,
                    kind TEXT NOT NULL,
                    sim_time_s REAL NOT NULL,
                    entity_id TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(run_id, kind, sim_time_s, entity_id)
                )
                """
            )
        manager = ControlEvaluationManager(database.connect, dumps, loads, lambda: int(time.time() * 1000))
        task = {"id": 7, "sceneId": 5, "algoKey": "station-priority-control"}
        for index in range(2):
            run_id = "station-run-%s" % index
            manager.start_run(
                run_id=run_id,
                task=task,
                manifest=manifest("station", "native"),
                parameter_values={
                    "onTimeMinS": 150,
                    "onTimeMaxS": 210,
                    "targetHeadwayS": 180 + index * 10,
                },
                parameter_preset="variant-%s" % index,
                fingerprint="same-fingerprint",
                expected_bus_ids=["bus-1"],
            )
            manager.sample_station(
                run_id,
                {
                    "vehicles": [{
                        "bus_id": "bus-1",
                        "upstream_stop_arrival_time_s": 10,
                        "upstream_stop_departure_time_s": 20,
                        "actual_stopline_time_s": 30,
                        "actual_clearance_time_s": 34,
                        "actual_downstream_arrival_s": 50,
                    }],
                    "logRows": {"eta": [{
                        "bus_id": "bus-1", "sim_time_s": 5,
                        "eta_upstream_stop_arrival_s": 11,
                        "eta_upstream_stop_departure_s": 22,
                        "eta_stopline_s": 31,
                        "eta_clearance_s": 36,
                        "eta_j9_downstream_stop_s": 53,
                    }]},
                },
            )
            metrics = manager.finalize_run(run_id, "cycle-completed", 60, {"commands": []})
            assert metrics["cycleResultStatus"] == "complete"
            assert metrics["completedBusCount"] == 1
        comparison = manager.comparison(["station-run-0", "station-run-1"], "station-run-0")
        assert len(comparison["analytics"]) == 2
        assert comparison["runs"][0]["parameters"]["targetHeadwayS"] == 180

        section_task = {"id": 8, "sceneId": 5, "algoKey": "section-priority-control"}
        manager.start_run(
            run_id="section-run",
            task=section_task,
            manifest=manifest("section", "platform-evaluator"),
            parameter_values={},
            parameter_preset="section",
            fingerprint="section-fingerprint",
            expected_bus_ids=["target_bus_1"],
        )
        config = {"edgeLengthsM": {"255": 100, "201": 120, "117": 80}}
        manager.sample_section("section-run", {"simTimeS": 10, "vehicles": [{"vehicleId": "target_bus_1", "targetBus": True, "edgeId": "255", "lanePositionM": 20, "speedMps": 8}], "lanes": [], "signals": []}, config)
        manager.sample_section("section-run", {"simTimeS": 40, "vehicles": [{"vehicleId": "target_bus_1", "targetBus": True, "edgeId": "117", "lanePositionM": 9, "speedMps": 8}], "lanes": [], "signals": []}, config)
        section_metrics = manager.finalize_run("section-run", "cycle-completed", 45, {})
        assert section_metrics["cycleResultStatus"] == "complete"

        manager.start_run(
            run_id="rehydrated-section-run",
            task=section_task,
            manifest=manifest("section", "platform-evaluator"),
            parameter_values={},
            parameter_preset="section",
            fingerprint="section-fingerprint",
            expected_bus_ids=["target_bus_2"],
        )
        rehydrated_manager = ControlEvaluationManager(
            database.connect, dumps, loads, lambda: int(time.time() * 1000)
        )
        rehydrated_manager.sample_section(
            "rehydrated-section-run",
            {
                "simTimeS": 15,
                "vehicles": [{
                    "vehicleId": "target_bus_2", "targetBus": True, "edgeId": "255",
                    "lanePositionM": 25, "speedMps": 8,
                }],
                "lanes": [], "signals": [],
            },
            config,
        )
        rehydrated_analytics = rehydrated_manager.analytics("rehydrated-section-run")
        assert len(rehydrated_analytics["samples"]) == 4
        assert len(rehydrated_analytics["checkpointResults"]) == 1
        rehydrated_manager.finalize_run("rehydrated-section-run", "stopped", 15, {})

        manager.start_run(
            run_id="interrupted-run",
            task=task,
            manifest=manifest("station", "native"),
            parameter_values={"onTimeMinS": 150, "onTimeMaxS": 210, "targetHeadwayS": 180},
            parameter_preset="restart-test",
            fingerprint="same-fingerprint",
            expected_bus_ids=["bus-1"],
        )
        assert manager.recover_interrupted_runs() == 1
        interrupted = manager.analytics("interrupted-run")["run"]
        assert interrupted["status"] == "interrupted"
        assert interrupted["complete"] is False

        manager.start_run(
            run_id="sampling-run",
            task=task,
            manifest=manifest("station", "native"),
            parameter_values={"onTimeMinS": 150, "onTimeMaxS": 210, "targetHeadwayS": 180},
            parameter_preset="sampling-test",
            fingerprint="same-fingerprint",
            expected_bus_ids=["bus-1"],
        )
        for sim_time in (1, 2, 3, 5):
            manager.sample_station("sampling-run", {
                "vehicles": [{"bus_id": "bus-1"}],
                "logRows": {
                    "eta": [{
                        "bus_id": "bus-1", "sim_time_s": sim_time, "current_stage": "approach",
                        "eta_upstream_stop_arrival_s": 11, "eta_upstream_stop_departure_s": 22,
                        "eta_stopline_s": 31, "eta_clearance_s": 36, "eta_j9_downstream_stop_s": 330 - sim_time,
                    }],
                    "headway": [{
                        "rear_bus_id": "bus-1", "sim_time_s": sim_time,
                        "front_reference_time_s": 100, "predicted_headway_s": 230 - sim_time,
                        "predicted_status": "predicted_late",
                    }],
                    "command": [{
                        "bus_id": "bus-1", "sim_time_s": sim_time,
                        "source_decision_id": "same-decision", "command_id": "speed-command",
                        "command_type": "SPEED_GUIDANCE" if sim_time == 2 else "MONITOR_ONLY",
                    }],
                },
            })
        sampling_analytics = manager.analytics("sampling-run")
        assert len(sampling_analytics["samples"]) == 20
        downstream_samples = [
            row for row in sampling_analytics["samples"] if row["checkpointKey"] == "downstream_arrival"
        ]
        assert downstream_samples[0]["payload"]["targetMinArrivalSimTimeS"] == 250
        assert downstream_samples[0]["payload"]["targetMaxArrivalSimTimeS"] == 310
        assert downstream_samples[0]["payload"]["targetArrivalSimTimeS"] == 280
        assert downstream_samples[0]["payload"]["punctualityStatus"] == "late"
        now = int(time.time() * 1000)
        with database.connect() as conn:
            conn.execute(
                """
                INSERT INTO control_runtime_logs(
                    run_id, task_id, scene_id, kind, sim_time_s, entity_id,
                    payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "sampling-run", 7, 5, "command", 2, "bus-1",
                    dumps({
                        "bus_id": "bus-1", "source_decision_id": "same-decision",
                        "command_id": "speed-command", "command_type": "SPEED_GUIDANCE",
                        "status": "pending",
                    }), now, now,
                ),
            )
            conn.execute(
                """
                INSERT INTO control_runtime_logs(
                    run_id, task_id, scene_id, kind, sim_time_s, entity_id,
                    payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "sampling-run", 7, 5, "execution", 2, "bus-1",
                    dumps({
                        "bus_id": "bus-1", "source_decision_id": "same-decision",
                        "command_id": "speed-command", "command_type": "SPEED_GUIDANCE",
                        "status": "accepted", "accepted": True,
                    }), now + 1, now + 1,
                ),
            )
        eta_impact = manager.eta_impact("sampling-run", "bus-1", "downstream_arrival")
        assert eta_impact["samples"][0]["targetMinArrivalSimTimeS"] == 250
        assert eta_impact["samples"][0]["deviationToBandS"] == 19
        assert len(eta_impact["commandEvents"]) == 1
        assert eta_impact["commandEvents"][0]["label"] == "速度引导"
        assert eta_impact["commandEvents"][0]["executionStatus"] == "applied"
        assert len(manager.eta_impact("sampling-run", "bus-1", "downstream_arrival", 2)["samples"]) == 2
        manager.recover_interrupted_runs()

        class Runtime:
            pass

        session = StationPriorityRuntimeSession(
            Runtime(), 5, 7, "parameter-run", "perception-run",
            {"targetHeadwayS": 195, "greenExtensionSeconds": 12, "lateSpeedMaxKph": 36},
        )
        assert session.ctrl_cfg.target_headway_s == 195
        assert session.ctrl_cfg.fixed_extension_s == 12
        assert session.ctrl_cfg.late_speed_max_mps == 10

    print(json.dumps({"ok": True, "comparisonRuns": 2, "parameterInjection": True, "restartRecovery": True, "etaImpact": True, "commandBurstSampling": True, "crossContextRehydration": True}))


if __name__ == "__main__":
    main()
