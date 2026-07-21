from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def assert_error(callable_value: Any, expected: str) -> None:
    try:
        callable_value()
    except ValueError as exc:
        assert expected in str(exc), str(exc)
        return
    raise AssertionError("expected ValueError containing %r" % expected)


def configure_temp_instance(root: Path) -> None:
    repo_root = BACKEND_ROOT.parent
    os.environ["CLAWTLC_INSTANCE_DIR"] = str(root / "instance")
    os.environ["CLAWTLC_STATIC_ROOT"] = str(repo_root / "frontend" / "public")
    os.environ["CLAWTLC_UPLOAD_ROOT"] = str(root / "uploads")
    os.environ["CLAWTLC_DB_PATH"] = str(root / "instance" / "test.sqlite3")


def test_scene_binding_and_pipeline_isolation() -> None:
    with tempfile.TemporaryDirectory(prefix="clawtlc-scene-binding-") as temp_dir:
        configure_temp_instance(Path(temp_dir))

        from app.main import create_app

        app = create_app()
        client = app.test_client()
        store = app.config["PLATFORM_STORE"]

        shared_scene = {
            "roadnetId": "shared-roadnet",
            "roadnetFormat": "geojson",
            "roadnetSourceType": "builtin",
            "dataMode": "离线测试",
            "sceneType": "simulation",
        }
        scene_a = store.create_scene({**shared_scene, "name": "09J 隔离场景"})
        scene_b = store.create_scene({**shared_scene, "name": "J12 隔离场景"})
        scene_a_id = int(scene_a["id"])
        scene_b_id = int(scene_b["id"])
        foreign_source = store.add_data_source(
            scene_b_id,
            {"name": "J12 专属数据源", "type": "HTTP", "endpoint": "http://j12-source.invalid"},
        )

        sensor_a = store.create_sensor_task(
            {
                "typeName": "对象感知",
                "algoKey": "sumo-object-perception",
                "sceneId": scene_a_id,
                "deviceIds": [],
                "dataSource": "sumo-perception",
            }
        )
        sensor_b = store.create_sensor_task(
            {
                "typeName": "对象感知",
                "algoKey": "sumo-object-perception",
                "sceneId": scene_b_id,
                "deviceIds": [],
                "dataSource": "sumo-perception",
            }
        )
        control_a = store.create_control_task(
            {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_a_id,
            }
        )
        control_b = store.create_control_task(
            {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_b_id,
            }
        )

        assert [item["id"] for item in store.list_sensor_tasks(scene_a_id)] == [sensor_a["id"]]
        assert [item["id"] for item in store.list_sensor_tasks(scene_b_id)] == [sensor_b["id"]]
        assert [item["id"] for item in store.list_control_tasks(scene_a_id)] == [control_a["id"]]
        assert [item["id"] for item in store.list_control_tasks(scene_b_id)] == [control_b["id"]]

        sensor_page = client.get(
            "/api/sensor/page/view?sceneId=%s&activeTaskId=%s" % (scene_a_id, sensor_b["id"])
        ).get_json()["view"]
        assert sensor_page["activeTaskId"] == sensor_a["id"], sensor_page
        assert {item["id"] for item in sensor_page["tasks"]} == {sensor_a["id"]}

        control_page = client.get(
            "/api/controller/page/view?sceneId=%s&activeTaskId=%s" % (scene_a_id, control_b["id"])
        ).get_json()["view"]
        assert control_page["sceneId"] == scene_a_id
        assert control_page["activeTaskId"] == control_a["id"]
        assert {item["id"] for item in control_page["tasks"]} == {control_a["id"]}
        assert all(item["sceneId"] == scene_a_id for item in control_page["tasks"])

        assert_error(
            lambda: store.create_sensor_task(
                {"typeName": "对象感知", "algoKey": "sumo-object-perception"}
            ),
            "必须绑定场景",
        )
        assert_error(
            lambda: store.create_control_task(
                {
                    "typeName": "进出站保障",
                    "algoKey": "station-priority-control",
                    "sceneId": scene_a_id,
                    "binding": {"sceneId": scene_b_id},
                }
            ),
            "场景不一致",
        )
        assert_error(
            lambda: store.create_sensor_task(
                {
                    "typeName": "对象感知",
                    "algoKey": "sumo-object-perception",
                    "sceneId": scene_a_id,
                    "dataSource": foreign_source["id"],
                }
            ),
            "数据源不属于绑定场景",
        )

        rebound = store.update_sensor_task(
            int(sensor_a["id"]),
            {"sceneId": scene_b_id, "binding": {"sceneId": scene_b_id, "deviceIds": []}},
        )
        assert rebound["sceneId"] == scene_b_id
        store._save_runtime(
            {
                "taskId": int(sensor_a["id"]),
                "status": "ready",
                "source": "scene-binding-test",
                "cursor": 0,
            }
        )
        assert_error(
            lambda: store.update_sensor_task(
                int(sensor_a["id"]),
                {"sceneId": scene_a_id, "binding": {"sceneId": scene_a_id, "deviceIds": []}},
            ),
            "已有运行历史",
        )

        run_id = "control-run-shared-name"
        store._record_station_algorithm_logs(
            run_id,
            control_a,
            {
                "candidate": [
                    {
                        "sim_time_s": 11.0,
                        "rear_bus_id": "bus-a",
                        "pair_id": "pair-a",
                        "predicted_status": "predicted_late",
                        "candidate_action": "SIGNAL_PRIORITY_REQUEST",
                        "candidate_feasible": False,
                        "reason": "outside_request_window",
                    }
                ],
                "decision": [
                    {
                        "sim_time_s": 11.0,
                        "bus_id": "bus-a",
                        "pair_id": "pair-a",
                        "chosen_action": "signal_request_only",
                        "issue_command": True,
                        "decision_reason": "eligible_fixed_green_extension_request",
                    }
                ],
                "command": [
                    {
                        "sim_time_s": 11.0,
                        "bus_id": "bus-a",
                        "pair_id": "pair-a",
                        "command_type": "SIGNAL_PRIORITY_REQUEST",
                        "source_decision_id": "decision-a",
                        "command_id": "command-a",
                        "requested_extension_s": 8.0,
                    }
                ],
                "execution": [
                    {
                        "sim_time_s": 11.0,
                        "bus_id": "bus-a",
                        "command_type": "SIGNAL_PRIORITY_REQUEST",
                        "source_decision_id": "decision-a",
                        "command_id": "command-a",
                        "execution_status": "applied",
                    }
                ],
                "feedback": [
                    {
                        "sim_time_s": 11.0,
                        "bus_id": "bus-a",
                        "source_decision_id": "decision-a",
                        "command_id": "command-a",
                        "accepted_flag": True,
                        "executed_extension_s": 8.0,
                    }
                ],
                "signal_supply": [
                    {
                        "sim_time_s": 11.0,
                        "source_decision_id": "decision-a",
                        "command_id": "command-a",
                        "signal_supply_state": "PRIORITY_CYCLE",
                        "executed_extension_s": 8.0,
                    }
                ],
            },
        )
        store.control_runtime_logs.write(
            run_id,
            int(control_b["id"]),
            scene_b_id,
            {"candidate": [{"sim_time_s": 10.0, "bus_id": "bus-b", "pair_id": "pair-b"}]},
        )

        pipeline = store.control_pipeline_for_view(control_a, {"controlRunId": run_id})
        assert pipeline["sceneId"] == scene_a_id
        assert [row["busId"] for row in pipeline["candidates"]] == ["bus-a"]
        assert pipeline["candidates"][0]["sourceDecisionId"] == "decision-a"
        assert pipeline["candidates"][0]["stageLabel"] == "滚动评估，未下发"
        assert pipeline["decisions"][0]["stageLabel"] == "已选中并生成命令"
        assert pipeline["decisions"][0]["actionLabel"] == "绿灯延长"
        assert pipeline["decisions"][0]["reasonLabel"] == "满足固定绿延请求条件"
        assert pipeline["commands"][0]["actionLabel"] == "绿灯延长"
        assert pipeline["feedback"][0]["stageLabel"] == "执行反馈已接受"
        assert pipeline["signalSupply"][0]["statusLabel"] == "优先绿延中"


if __name__ == "__main__":
    test_scene_binding_and_pipeline_isolation()
    print("task scene binding tests passed")
