from __future__ import annotations

import sys
import shutil
import tempfile
import time
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import sumo_runtime_stream  # noqa: E402
from app.store import PlatformStore  # noqa: E402
from app.sumo_runtime_stream import (  # noqa: E402
    SceneSumoRuntime,
    SUMO_RUNTIME_CYCLE_MAX_S,
    SUMO_RUNTIME_DEFAULT_SPEED_RATE,
    SUMO_RUNTIME_SPEED_RATES,
    build_runtime_map_config,
    _runtime_target_vehicle_ids,
    _sumo_runtime_frame_advance_s,
    _sumo_cycle_completion_reason,
)


def test_target_bus_inventory() -> None:
    sumocfg = (
        BACKEND_ROOT
        / "app"
        / "station_priority_assets"
        / "v3_03"
        / "examples"
        / "sumo_scene"
        / "03_8_5_12统一基础场景"
        / "v3_base_8_5_to_12.sumocfg"
    )
    target_ids = _runtime_target_vehicle_ids(sumocfg)
    assert len(target_ids) == 21
    assert "v3_target_bus_01" in target_ids
    assert "v3_target_bus_21" in target_ids


def test_cycle_completion_reason() -> None:
    target_ids = {"target_bus_01", "target_bus_02"}
    assert _sumo_cycle_completion_reason(target_ids, {"target_bus_01"}, 4999.8) == ""
    assert (
        _sumo_cycle_completion_reason(target_ids, target_ids, 3800.0)
        == "target-buses-completed"
    )
    assert (
        _sumo_cycle_completion_reason(target_ids, {"target_bus_01"}, SUMO_RUNTIME_CYCLE_MAX_S)
        == "max-sim-time"
    )
    assert _sumo_cycle_completion_reason(set(), set(), SUMO_RUNTIME_CYCLE_MAX_S) == ""


def test_runtime_speed_settings_and_map_contract() -> None:
    assert _sumo_runtime_frame_advance_s(1) == 0.2
    assert _sumo_runtime_frame_advance_s(2) == 0.4
    assert _sumo_runtime_frame_advance_s(4) == 0.8
    project_root = BACKEND_ROOT.parent
    sumocfg = (
        BACKEND_ROOT
        / "app"
        / "station_priority_assets"
        / "v3_03"
        / "examples"
        / "sumo_scene"
        / "03_8_5_12统一基础场景"
        / "v3_base_8_5_to_12.sumocfg"
    )
    runtime_root = Path(tempfile.mkdtemp(prefix="clawtlc-sumo-settings-"))
    scene = {
        "id": 992,
        "semanticObjects": {
            "perceptionSumo": {
                "enabled": True,
                "sumocfgPath": str(sumocfg),
            }
        },
    }
    worker = SceneSumoRuntime(
        scene,
        "settings-test",
        project_root,
        runtime_root / "uploads",
        lambda frame: None,
        lambda frame: None,
        lambda frame: None,
        lambda scene_id: 0,
        lambda scene_id, run_id, status, message: None,
        lambda scene_id, run_id, proposed_run_id, reason, sim_time_s: True,
    )
    try:
        settings = worker.runtime_settings()
        assert settings["speedRate"] == SUMO_RUNTIME_DEFAULT_SPEED_RATE
        assert tuple(settings["allowedSpeedRates"]) == SUMO_RUNTIME_SPEED_RATES
        assert worker.set_speed_rate(4)["speedRate"] == 4
        try:
            worker.set_speed_rate(3)
            raise AssertionError("unsupported speed rate should fail")
        except ValueError:
            pass
        map_config = build_runtime_map_config(scene, project_root, runtime_root / "uploads")
        assert {item["junctionId"] for item in map_config["junctions"]} == {"J9", "J10", "J11", "J12"}
        assert all(item.get("movementLabel") for item in map_config["junctions"])
        assert all(item.get("controlledLinks") for item in map_config["junctions"])
        assert {item["stationId"] for item in map_config["stations"]} == {
            "v3_bs_8_5_j9_upstream_virtual",
            "v3_bs_j9_downstream_virtual",
            "v3_eval_j12_downstream_virtual",
        }
    finally:
        shutil.rmtree(runtime_root, ignore_errors=True)


def test_live_worker_rolls_over_without_replacing_subscription() -> None:
    if not shutil.which("sumo"):
        return
    project_root = BACKEND_ROOT.parent
    sumocfg = (
        BACKEND_ROOT
        / "app"
        / "station_priority_assets"
        / "v3_03"
        / "examples"
        / "sumo_scene"
        / "03_8_5_12统一基础场景"
        / "v3_base_8_5_to_12.sumocfg"
    )
    runtime_root = Path(tempfile.mkdtemp(prefix="clawtlc-sumo-cycle-"))
    first_run_id = "cycle-test-first"
    cycle_events: list[tuple[str, str, str, float]] = []
    original_limit = sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S

    def on_cycle(scene_id: int, run_id: str, proposed_run_id: str, reason: str, sim_time_s: float) -> bool:
        cycle_events.append((run_id, proposed_run_id, reason, sim_time_s))
        return True

    worker = SceneSumoRuntime(
        {
            "id": 991,
            "semanticObjects": {
                "perceptionSumo": {
                    "enabled": True,
                    "sumocfgPath": str(sumocfg),
                }
            },
        },
        first_run_id,
        project_root,
        runtime_root / "uploads",
        lambda frame: None,
        lambda frame: None,
        lambda frame: None,
        lambda scene_id: 0,
        lambda scene_id, run_id, status, message: None,
        on_cycle,
    )
    subscription = worker.subscribe()
    try:
        sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S = 0.6
        worker.start()
        worker.wait_ready(15.0)
        deadline = time.monotonic() + 20.0
        second_cycle_frame = None
        while time.monotonic() < deadline:
            frame = subscription.get(timeout=2.0)
            if frame and str(frame.get("runId") or "") != first_run_id:
                second_cycle_frame = frame
                break
        assert cycle_events
        assert cycle_events[0][0] == first_run_id
        assert cycle_events[0][2] == "max-sim-time"
        assert second_cycle_frame is not None
        assert str(second_cycle_frame.get("runId") or "") != first_run_id
        assert float(second_cycle_frame.get("simTimeS") or 0) <= 0.4
    finally:
        sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S = original_limit
        subscription.close()
        worker.stop()
        shutil.rmtree(runtime_root, ignore_errors=True)


def test_platform_rollover_keeps_perception_and_control_running() -> None:
    if not shutil.which("sumo"):
        return
    project_root = BACKEND_ROOT.parent
    sumocfg = (
        BACKEND_ROOT
        / "app"
        / "station_priority_assets"
        / "v3_03"
        / "examples"
        / "sumo_scene"
        / "03_8_5_12统一基础场景"
        / "v3_base_8_5_to_12.sumocfg"
    )
    runtime_root = Path(tempfile.mkdtemp(prefix="clawtlc-platform-cycle-"))
    original_limit = sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S
    store = PlatformStore(
        runtime_root / "instance" / "cycle.sqlite3",
        project_root / "frontend" / "public",
        runtime_root / "uploads",
    )
    sensor_task_ids: list[int] = []
    control_task_id = 0
    subscription = None
    try:
        sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S = 2.0
        scene = store.create_scene(
            {
                "name": "SUMO cycle integration test",
                "roadnetId": "sumo-cycle-test",
                "roadnetFormat": "sumo",
                "sceneType": "simulation",
                "dataMode": "SUMO 仿真",
                "semanticObjects": {
                    "perceptionSumo": {
                        "enabled": True,
                        "sumocfgPath": str(sumocfg),
                    }
                },
            }
        )
        scene_id = int(scene["id"])
        for type_name, algo_key in (
            ("对象感知", "sumo-object-perception"),
            ("事件感知", "sumo-event-perception"),
            ("状态感知", "sumo-state-perception"),
        ):
            task = store.create_sensor_task(
                {
                    "typeName": type_name,
                    "algoKey": algo_key,
                    "sceneId": scene_id,
                    "paramPreset": "SUMO 默认",
                    "parameterValues": {},
                    "dataSource": "sumo-perception",
                    "deviceIds": [],
                }
            )
            sensor_task_ids.append(int(task["id"]))
            store.start_sensor_task(int(task["id"]))
        first_stream = store._active_sumo_perception_stream(scene_id)
        first_run_id = str(first_stream.get("runId") or "")
        assert first_run_id
        control_task = store.create_control_task(
            {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_id,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        )
        control_task_id = int(control_task["id"])
        first_control_runtime = store.start_control_task(control_task_id)
        first_control_run_id = str(first_control_runtime.get("controlRunId") or "")
        subscription = store.subscribe_sumo_runtime(scene_id)
        deadline = time.monotonic() + 20.0
        next_run_id = ""
        while time.monotonic() < deadline:
            frame = subscription.get(timeout=2.0)
            if frame and str(frame.get("runId") or "") != first_run_id:
                next_run_id = str(frame.get("runId") or "")
                break
        assert next_run_id, {
            "workerError": store.sumo_runtime.workers[scene_id].error,
            "activeStream": store._active_sumo_perception_stream(scene_id),
        }
        for task_id in sensor_task_ids:
            assert store.get_sensor_task(task_id).get("status") == "running"
        assert store.get_control_task(control_task_id).get("status") == "running"
        deadline = time.monotonic() + 5.0
        rebound_runtime = {}
        aligned_run_id = ""
        while time.monotonic() < deadline:
            rebound_runtime = store.get_runtime(control_task_id)
            active_stream = store._active_sumo_perception_stream(scene_id)
            active_run_id = str(active_stream.get("runId") or "")
            if (
                active_run_id
                and active_run_id != first_run_id
                and rebound_runtime.get("perceptionRunId") == active_run_id
                and rebound_runtime.get("controlRunId")
                and rebound_runtime.get("controlRunId") != first_control_run_id
            ):
                aligned_run_id = active_run_id
                break
            time.sleep(0.1)
        assert aligned_run_id, {
            "firstObservedNextRunId": next_run_id,
            "activePerceptionRunId": str(
                store._active_sumo_perception_stream(scene_id).get("runId") or ""
            ),
            "runtime": rebound_runtime,
        }
        assert rebound_runtime.get("controlRunId") != first_control_run_id, rebound_runtime
        with store.connect() as conn:
            old_status = conn.execute(
                "SELECT status FROM perception_stream_runs WHERE run_id = ?",
                (first_run_id,),
            ).fetchone()["status"]
            old_row_count = sum(
                conn.execute(
                    "SELECT COUNT(*) FROM %s WHERE run_id = ?" % table,
                    (first_run_id,),
                ).fetchone()[0]
                for table in (
                    "perceived_object_state",
                    "perceived_motion_state",
                    "perceived_lane_state",
                    "perceived_event",
                    "perceived_signal_state",
                )
            )
        assert old_status == "cycled"
        assert old_row_count == 0
    finally:
        sumo_runtime_stream.SUMO_RUNTIME_CYCLE_MAX_S = original_limit
        if subscription is not None:
            subscription.close()
        if control_task_id:
            try:
                store.stop_control_task(control_task_id)
            except Exception:
                pass
        for task_id in sensor_task_ids:
            try:
                store.stop_sensor_task(task_id)
            except Exception:
                pass
        for scene_id in list(store.sumo_runtime.workers):
            store.sumo_runtime.stop(scene_id)
        shutil.rmtree(runtime_root, ignore_errors=True)


if __name__ == "__main__":
    test_target_bus_inventory()
    test_cycle_completion_reason()
    test_runtime_speed_settings_and_map_contract()
    test_live_worker_rolls_over_without_replacing_subscription()
    test_platform_rollover_keeps_perception_and_control_running()
    print("sumo runtime cycle tests passed")
