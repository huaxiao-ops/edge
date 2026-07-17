from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def assert_true(condition: Any, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def configure_temp_instance() -> Path:
    root = Path(tempfile.mkdtemp(prefix="clawtlc-view-smoke-"))
    repo_root = BACKEND_ROOT.parent
    os.environ["CLAWTLC_INSTANCE_DIR"] = str(root / "instance")
    os.environ["CLAWTLC_STATIC_ROOT"] = str(repo_root / "frontend" / "public")
    os.environ["CLAWTLC_UPLOAD_ROOT"] = str(root / "uploads")
    os.environ["CLAWTLC_DB_PATH"] = str(root / "instance" / "test.sqlite3")
    return root


def get_json(client: Any, path: str) -> dict[str, Any]:
    response = client.get(path)
    payload = response.get_json()
    assert_true(response.status_code < 400, "%s returned %s" % (path, response.status_code))
    assert_true(payload and payload.get("ok"), "%s returned non-ok payload" % path)
    return payload


def post_json(client: Any, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(path, json=body)
    payload = response.get_json()
    assert_true(response.status_code < 400, "%s returned %s" % (path, response.status_code))
    assert_true(payload and payload.get("ok"), "%s returned non-ok payload" % path)
    return payload


def post_json_error(client: Any, path: str, body: dict[str, Any], expected_status: int = 400) -> dict[str, Any]:
    response = client.post(path, json=body)
    payload = response.get_json()
    assert_true(response.status_code == expected_status, "%s returned %s" % (path, response.status_code))
    assert_true(payload and not payload.get("ok"), "%s should return a non-ok payload" % path)
    return payload


def run_smoke() -> dict[str, Any]:
    configure_temp_instance()

    from app.main import create_app

    app = create_app()
    client = app.test_client()

    workspace = get_json(client, "/api/monitor/workspace")["workspace"]
    scenes = workspace.get("scenes") or []
    assert_true(scenes, "workspace has no scenes")
    scene_id = int(scenes[0]["id"])

    adapter_page = get_json(client, "/api/adapter/page/view?activeSceneId=%s" % scene_id)["view"]
    assert_true(adapter_page.get("stage", {}).get("title"), "adapter page stage title missing")
    assert_true(adapter_page.get("scenes"), "adapter page scenes missing")

    sensor_page = get_json(client, "/api/sensor/page/view?sceneId=%s" % scene_id)["view"]
    assert_true(sensor_page.get("stageTitle"), "sensor page stage title missing")
    assert_true("tasks" in sensor_page, "sensor page tasks missing")

    control_page = get_json(client, "/api/controller/page/view")["view"]
    assert_true(control_page.get("stage", {}).get("syncLabel"), "controller page sync label missing")
    assert_true("tasks" in control_page, "controller page tasks missing")

    computer_page = get_json(client, "/api/computer/page/view?limit=20")["view"]
    assert_true(computer_page.get("stage", {}).get("title"), "computer page stage title missing")
    assert_true("algorithms" in computer_page, "computer page algorithms missing")

    object_hub = get_json(client, "/api/object-hub?sceneId=%s" % scene_id)["hub"]
    entities = object_hub.get("entities") or {}
    assert_true(entities.get("Scene"), "object hub scenes missing")
    assert_true(entities.get("DataSource"), "object hub data sources missing")
    assert_true(entities.get("Device"), "object hub devices missing")

    adapter_draft = post_json(
        client,
        "/api/adapter/scenes/draft/view",
        {
            "draft": {
                "roadnetSourceType": "builtin",
                "builtinRoadnetId": "gaosubei",
                "roadnetFormat": "geojson",
                "sumoImportMode": "package-path",
                "dataSourceName": "smoke-source",
                "dataSourceEndpoint": "rtsp://example/live",
                "dataSourceType": "online",
                "devices": [
                    {
                        "name": "smoke-camera",
                        "type": "camera",
                        "vendor": "test",
                        "proto": "RTSP",
                        "endpoint": "rtsp://example/live",
                        "dataConfig": "main-stream",
                    }
                ],
            }
        },
    )["view"]
    assert_true(adapter_draft.get("canSave") is True, "adapter draft should be savable")
    assert_true(adapter_draft.get("summary", {}).get("check"), "adapter draft check summary missing")

    sensor_draft = post_json(
        client,
        "/api/sensor/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "object-detection",
                "algoKey": "roadside-video-detect",
                "sceneId": scene_id,
                "paramPreset": "standard",
                "parameterValues": {"confidence": 0.5, "sampleInterval": 1, "resultWindow": 30},
                "dataSource": "scene-source",
                "deviceIds": [],
            },
        },
    )["view"]
    assert_true(sensor_draft.get("summary", {}).get("check"), "sensor draft check summary missing")
    assert_true("canSave" in sensor_draft, "sensor draft canSave missing")

    control_draft = post_json(
        client,
        "/api/controller/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "signal-plan",
                "algoKey": "green-wave-control",
                "sceneId": scene_id,
                "paramPreset": "execution-wait",
                "parameterValues": {"ackTimeoutSeconds": 30, "retryLimit": 0},
                "controlTargetId": "",
                "controlTargetType": "",
            },
        },
    )["view"]
    assert_true(control_draft.get("summary", {}).get("check"), "control draft check summary missing")
    assert_true("canSave" in control_draft, "control draft canSave missing")

    station_control_draft = post_json(
        client,
        "/api/controller/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_id,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            },
        },
    )["view"]
    station_algorithms = station_control_draft.get("options", {}).get("algorithms") or []
    station_fields = station_control_draft.get("options", {}).get("parameterFields") or []
    assert_true([item.get("key") for item in station_algorithms] == ["station-priority-control"], "station draft should expose only station algorithm")
    assert_true(any(item.get("key") == "greenExtensionSeconds" for item in station_fields), "station draft fields should include greenExtensionSeconds")
    assert_true(not any(item.get("key") == "fixedExtensionS" for item in station_fields), "station draft fields should not include section fields")

    section_control_draft = post_json(
        client,
        "/api/controller/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "区段保障",
                "algoKey": "section-priority-control",
                "sceneId": scene_id,
                "paramPreset": "区段保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            },
        },
    )["view"]
    section_algorithms = section_control_draft.get("options", {}).get("algorithms") or []
    section_fields = section_control_draft.get("options", {}).get("parameterFields") or []
    assert_true([item.get("key") for item in section_algorithms] == ["section-priority-control"], "section draft should expose only section algorithm")
    assert_true(any(item.get("key") == "fixedExtensionS" for item in section_fields), "section draft fields should include fixedExtensionS")
    assert_true(not any(item.get("key") == "greenExtensionSeconds" for item in section_fields), "section draft fields should not include station fields")
    assert_true("绿延" in section_control_draft.get("summary", {}).get("parameter", ""), "section draft parameter summary missing")

    switched_control_draft = post_json(
        client,
        "/api/controller/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "区段保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_id,
                "paramPreset": "进出站保障默认",
                "parameterValues": {"greenExtensionSeconds": 8},
                "controlTargetId": "",
                "controlTargetType": "",
            },
        },
    )["view"]
    assert_true(switched_control_draft.get("draft", {}).get("algoKey") == "section-priority-control", "section type should reset incompatible algorithm")
    assert_true(any(item.get("key") == "fixedExtensionS" for item in switched_control_draft.get("options", {}).get("parameterFields") or []), "section reset should return section fields")

    unknown_control_draft = post_json(
        client,
        "/api/controller/tasks/draft/view",
        {
            "sceneId": scene_id,
            "task": {
                "typeName": "",
                "algoKey": "",
                "sceneId": scene_id,
                "paramPreset": "",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            },
        },
    )["view"]
    assert_true(len(unknown_control_draft.get("options", {}).get("algorithms") or []) >= 2, "empty control type should expose registered algorithms")

    station_control_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": scene_id,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    section_control_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "区段保障",
                "algoKey": "section-priority-control",
                "sceneId": scene_id,
                "paramPreset": "区段保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    assert_true(station_control_task.get("sceneId") == scene_id, "station control task should bind the smoke scene")
    assert_true(section_control_task.get("sceneId") == scene_id, "section control task should bind the smoke scene")

    first_signal_control_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "感知触发控制联动",
                "algoKey": "signal-opt",
                "sceneId": scene_id,
                "paramPreset": "检测摘要 · 绿延约束",
                "parameterValues": {"ackTimeoutSeconds": 30, "retryLimit": 0},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    second_signal_control_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "感知触发控制联动",
                "algoKey": "signal-opt",
                "sceneId": scene_id,
                "paramPreset": "检测摘要 · 绿延约束",
                "parameterValues": {"ackTimeoutSeconds": 45, "retryLimit": 1},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    assert_true(first_signal_control_task.get("id") != second_signal_control_task.get("id"), "same-scene duplicate algorithm tasks should be distinct")

    first_started = post_json(client, "/api/controller/tasks/%s/start" % first_signal_control_task["id"], {})["task"]
    assert_true(first_started.get("status") == "running", "first same-scene control task should start")
    second_start_error = post_json_error(client, "/api/controller/tasks/%s/start" % second_signal_control_task["id"], {})
    assert_true("运行中的控制任务" in second_start_error.get("error", ""), "second same-scene control task should be blocked while another is running")
    post_json(client, "/api/controller/tasks/%s/stop" % first_signal_control_task["id"], {})
    second_started = post_json(client, "/api/controller/tasks/%s/start" % second_signal_control_task["id"], {})["task"]
    assert_true(second_started.get("status") == "running", "second same-scene control task should start after the first stops")
    post_json(client, "/api/controller/tasks/%s/stop" % second_signal_control_task["id"], {})

    sumo_scene = post_json(
        client,
        "/api/scenes",
        {
            "scene": {
                "name": "smoke-sumo-v303",
                "roadnetSourceType": "builtin",
                "builtinRoadnetId": "station-priority-v303",
                "roadnetId": "station-priority-v303",
                "roadnetFormat": "sumo",
                "sumoImportMode": "package-path",
                "sumoPackagePath": "backend/app/station_priority_assets/v3_03/examples/sumo_scene/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg",
                "dataMode": "SUMO 仿真",
                "sceneType": "simulation",
                "description": "smoke temporary SUMO station priority scene",
                "semanticObjects": {
                    "perceptionSumo": {
                        "enabled": True,
                        "sumocfgPath": "backend/app/station_priority_assets/v3_03/examples/sumo_scene/03_8_5_12统一基础场景/v3_base_8_5_to_12.sumocfg",
                        "outputDir": "backend/app/station_priority_assets/v3_03/runs/sumo_online_table_loop_20260713_214848",
                    }
                },
            }
        },
    )["scene"]
    sumo_scene_id = int(sumo_scene["id"])
    sumo_tasks = []
    for type_name, algo_key in (
        ("对象感知", "sumo-object-perception"),
        ("事件感知", "sumo-event-perception"),
        ("状态感知", "sumo-state-perception"),
    ):
        created = post_json(
            client,
            "/api/sensor/tasks",
            {
                "task": {
                    "typeName": type_name,
                    "algoKey": algo_key,
                    "sceneId": sumo_scene_id,
                    "paramPreset": "SUMO 默认",
                    "parameterValues": {},
                    "dataSource": "sumo-perception",
                    "deviceIds": [],
                }
            },
        )["task"]
        started_sumo = post_json(client, "/api/perception/tasks/%s/start" % created["id"], {})["task"]
        assert_true(started_sumo.get("status") == "running", "%s should stay running" % type_name)
        sumo_tasks.append(created)
    result_payloads = []
    for task in sumo_tasks:
        payload = get_json(client, "/api/perception/tasks/%s/results?since=-1&limit=1" % task["id"])
        assert_true(payload.get("frames"), "SUMO perception should return frames")
        assert_true(payload.get("task", {}).get("perceptionRunId"), "SUMO perception should expose perceptionRunId")
        map_config = (payload.get("view") or {}).get("mapConfig") or {}
        assert_true(map_config.get("engine") == "maplibre", "SUMO perception should expose the shared runtime map config")
        assert_true((map_config.get("webMap") or {}).get("lanesUrl"), "SUMO perception map config should expose lanes")
        assert_true((map_config.get("webMap") or {}).get("nodesUrl"), "SUMO perception map config should expose nodes")
        result_payloads.append(payload)
    run_ids = {payload.get("task", {}).get("perceptionRunId") for payload in result_payloads}
    assert_true(len(run_ids) == 1, "three SUMO perception tasks should share one stream run")

    store = app.config["PLATFORM_STORE"]
    upstream_events = store._live_sumo_control_events(
        [{"vehicleId": "v3_target_bus_02", "edgeId": "102", "laneId": "102_0", "targetBus": True}],
        248.0,
    )
    assert_true(
        upstream_events and upstream_events[0].get("eventKind") == "enter" and "上游" in upstream_events[0].get("stationName", ""),
        "live SUMO stream should emit the station enter event required by control",
    )
    with store.connect() as conn:
        run_id = next(iter(run_ids))
        now = int(time.time() * 1000)
        for index in range(150):
            payload = {
                "id": "smoke-observe-%s" % index,
                "eventKind": "observe",
                "busId": "background-%s" % index,
                "simTimeS": 248.0,
            }
            conn.execute(
                """
                INSERT INTO perceived_event(
                    run_id, scene_id, task_id, sim_time_s, event_id, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, sumo_scene_id, sumo_tasks[-1]["id"], 248.0, payload["id"], json.dumps(payload), now, now),
            )
        live_enter = upstream_events[0]
        conn.execute(
            """
            INSERT INTO perceived_event(
                run_id, scene_id, task_id, sim_time_s, event_id, payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                sumo_scene_id,
                sumo_tasks[-1]["id"],
                248.0,
                live_enter["id"],
                json.dumps(live_enter, ensure_ascii=False),
                now,
                now,
            ),
        )
        for table in (
            "perceived_object_state",
            "perceived_motion_state",
            "perceived_lane_state",
            "perceived_event",
            "perceived_signal_state",
        ):
            count = conn.execute("SELECT COUNT(*) AS count FROM %s WHERE run_id = ?" % table, (run_id,)).fetchone()["count"]
            assert_true(count > 0, "%s should have SUMO perception rows" % table)
    control_events = store._perceived_event_payloads_until(run_id, 248.0)
    assert_true(
        any(item.get("eventKind") == "enter" and item.get("busId") == "v3_target_bus_02" for item in control_events),
        "control context should not lose station events behind ordinary observations",
    )

    stale_station_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "进出站保障",
                "algoKey": "station-priority-control",
                "sceneId": sumo_scene_id,
                "paramPreset": "进出站保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    for task in sumo_tasks:
        post_json(client, "/api/perception/tasks/%s/stop" % task["id"], {})
    stale_error = post_json_error(client, "/api/controller/tasks/%s/start" % stale_station_task["id"], {})
    assert_true("SUMO感知流无新鲜数据" in stale_error.get("error", ""), "station control should reject stale perception stream")

    refreshed_tasks = []
    for task in sumo_tasks:
        restarted = post_json(client, "/api/perception/tasks/%s/start" % task["id"], {})["task"]
        assert_true(restarted.get("status") == "running", "SUMO perception should restart")
        get_json(client, "/api/perception/tasks/%s/results?since=-1&limit=1" % task["id"])
        refreshed_tasks.append(task)
    before_extension_frame = store.latest_sumo_runtime_frame(sumo_scene_id)
    before_j9 = next(item for item in before_extension_frame.get("signals") or [] if item.get("tlLogicId") == "J9")
    extension_ack = store.sumo_runtime.extend_green(
        sumo_scene_id,
        "J9",
        int(before_j9.get("phaseIndex") or 0),
        2,
    )
    assert_true(extension_ack.get("state") == "applied", "SUMO green extension should be applied through TraCI")
    assert_true(float(extension_ack.get("duration") or 0) >= 1.9, "SUMO green extension should report applied seconds")
    time.sleep(0.3)
    after_extension_frame = store.latest_sumo_runtime_frame(sumo_scene_id)
    after_j9 = next(item for item in after_extension_frame.get("signals") or [] if item.get("tlLogicId") == "J9")
    assert_true(
        float(after_j9.get("nextSwitchSimTimeS") or 0) >= float(before_j9.get("nextSwitchSimTimeS") or 0) + 1.9,
        "SUMO green extension should move the authoritative next switch time",
    )
    assert_true(float(after_j9.get("extensionS") or 0) >= 1.9, "SUMO runtime frame should expose the active extension")
    def fail_on_station_reference_cases(*_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        raise AssertionError("running station control must not read static reference cases")

    store._station_priority_reference_cases = fail_on_station_reference_cases
    station_started = post_json(client, "/api/controller/tasks/%s/start" % stale_station_task["id"], {})["task"]
    assert_true(station_started.get("status") == "running", "station priority control should start with fresh perception")
    station_view = get_json(client, "/api/controller/tasks/%s/view" % stale_station_task["id"])["view"]
    station_control = station_view.get("stationControl") or {}
    assert_true(station_control.get("perceptionRunId"), "station control should expose perceptionRunId")
    assert_true(
        station_control.get("source") == "sqlite-perception-live-algorithm",
        "station control should consume SQLite through the live v3_03 adapter",
    )
    assert_true(station_control.get("simTimeS") is not None, "station control should expose simTimeS")
    assert_true(
        all(int(item.get("targetPhase")) == 0 for item in station_control.get("allCommands") or []),
        "station priority commands should target the J9 A green phase",
    )
    map_config = station_view.get("mapConfig") or {}
    assert_true((map_config.get("webMap") or {}).get("lanesUrl"), "control view should expose MapLibre roadnet assets")
    signal_junctions = map_config.get("junctions") or []
    assert_true(any(item.get("tlLogicId") == "J9" for item in signal_junctions), "runtime map should discover J9 signal")
    first_live_frame = store.latest_sumo_runtime_frame(sumo_scene_id)
    assert_true(first_live_frame.get("signals"), "TraCI runtime frame should include live signals")
    first_sim_time = float(first_live_frame.get("simTimeS") or 0)
    time.sleep(0.45)
    second_live_frame = store.latest_sumo_runtime_frame(sumo_scene_id)
    assert_true(float(second_live_frame.get("simTimeS") or 0) > first_sim_time, "TraCI runtime should advance without REST polling")
    stream_response = client.get(
        "/api/sensor/scenes/%s/runtime/stream?controlTaskId=%s" % (sumo_scene_id, stale_station_task["id"]),
        buffered=False,
    )
    assert_true(stream_response.status_code == 200, "SUMO runtime SSE should connect")
    stream_iter = iter(stream_response.response)
    first_chunk = next(stream_iter).decode("utf-8")
    second_chunk = next(stream_iter).decode("utf-8")
    assert_true("retry:" in first_chunk and "event: frame" in second_chunk, "SUMO runtime SSE should emit a frame")
    stream_response.close()
    last_event_id = str(store.latest_sumo_runtime_frame(sumo_scene_id).get("eventId") or "")
    resumed_response = client.get(
        "/api/sensor/scenes/%s/runtime/stream?controlTaskId=%s" % (sumo_scene_id, stale_station_task["id"]),
        headers={"Last-Event-ID": last_event_id},
        buffered=False,
    )
    resumed_iter = iter(resumed_response.response)
    next(resumed_iter)
    resumed_chunk = next(resumed_iter).decode("utf-8")
    assert_true(last_event_id and ("id: %s\n" % last_event_id) not in resumed_chunk, "SSE resume should not replay the acknowledged frame")
    resumed_response.close()
    with store.connect() as conn:
        log_count = conn.execute(
            "SELECT COUNT(*) AS count FROM control_runtime_logs WHERE task_id = ?",
            (stale_station_task["id"],),
        ).fetchone()["count"]
        physical_command_count = conn.execute(
            "SELECT COUNT(*) AS count FROM control_commands WHERE command_id LIKE ?",
            ("station-live-%",),
        ).fetchone()["count"]
        assert_true(log_count > 0, "live station algorithm should persist runtime observations without REST-driven execution")
        assert_true(physical_command_count == 0, "station control should not write a physical command before algorithm eligibility")
    post_json(client, "/api/controller/tasks/%s/stop" % stale_station_task["id"], {})
    live_section_task = post_json(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "区段保障",
                "algoKey": "section-priority-control",
                "sceneId": sumo_scene_id,
                "paramPreset": "区段保障默认",
                "parameterValues": {},
                "controlTargetId": "",
                "controlTargetType": "",
            }
        },
    )["task"]
    section_started = post_json(client, "/api/controller/tasks/%s/start" % live_section_task["id"], {})["task"]
    assert_true(section_started.get("status") == "running", "section priority should run on the shared SUMO stream")
    section_view = get_json(client, "/api/controller/tasks/%s/view" % live_section_task["id"])["view"]
    section_control = section_view.get("sectionControl") or {}
    assert_true(
        section_control.get("source") == "sqlite-perception-live-section-algorithm",
        "section priority should consume SQLite through the original algorithm adapter",
    )
    assert_true(section_control.get("perceptionRunId") == section_started.get("perceptionRunId"), "section run should bind the active perceptionRunId")
    assert_true(section_control.get("controlRunId"), "section view should expose controlRunId")
    assert_true(any(row.get("laneId") == "201_0" for row in section_control.get("currentLaneSpeeds") or []), "section view should expose live J12 lane state")
    before_rerun_control_id = section_control.get("controlRunId")
    before_rerun_perception_id = section_control.get("perceptionRunId")
    before_rerun_sumo_id = store.latest_sumo_runtime_frame(sumo_scene_id).get("runId")
    rerun_payload = post_json(client, "/api/controller/tasks/%s/rerun" % live_section_task["id"], {})
    rerun_runtime = rerun_payload.get("runtime") or {}
    assert_true(rerun_runtime.get("controlRunId") != before_rerun_control_id, "section rerun should reset the algorithm session")
    assert_true(rerun_runtime.get("perceptionRunId") == before_rerun_perception_id, "section rerun should reuse the perception stream")
    assert_true(
        store.latest_sumo_runtime_frame(sumo_scene_id).get("runId") == before_rerun_sumo_id,
        "section rerun must not start a second SUMO worker",
    )
    with store.connect() as conn:
        section_log_count = conn.execute(
            "SELECT COUNT(*) AS count FROM control_runtime_logs WHERE task_id = ?",
            (live_section_task["id"],),
        ).fetchone()["count"]
    assert_true(section_log_count > 0, "live section algorithm should persist controlled runtime logs")
    post_json(client, "/api/controller/tasks/%s/stop" % live_section_task["id"], {})
    for task in refreshed_tasks:
        post_json(client, "/api/perception/tasks/%s/stop" % task["id"], {})

    sense_task = next((task for task in workspace.get("senseTasks") or [] if task.get("sceneId") == scene_id), None)
    assert_true(sense_task, "workspace has no sensor task for active scene")
    started = post_json(client, "/api/perception/tasks/%s/start" % sense_task["id"], {})
    assert_true(started.get("task", {}).get("status") == "running", "sensor task should start through perception engine")
    non_sumo_payload = get_json(client, "/api/perception/tasks/%s/results?since=-1&limit=1" % sense_task["id"])
    assert_true("mapConfig" not in (non_sumo_payload.get("view") or {}), "non-SUMO perception should not expose runtime map config")
    jobs = get_json(client, "/api/computer/jobs?limit=5").get("jobs") or []
    perception_job = next((job for job in jobs if (job.get("params") or {}).get("taskId") == sense_task["id"]), None)
    assert_true(perception_job, "sensor start should create a Computer job")
    assert_true(
        ((perception_job.get("result") or {}).get("runner") or {}).get("implementation") == "perception_engine",
        "Computer job should be handled by perception runner",
    )
    assert_true(perception_job.get("status") == "succeeded", "Computer perception job should use succeeded terminal state")
    assert_true((perception_job.get("result") or {}).get("resultStore"), "Computer job result should expose ResultStore metadata")
    result_payload = None
    for _ in range(20):
        result_payload = get_json(client, "/api/perception/tasks/%s/results?since=-1&limit=1" % sense_task["id"])
        if result_payload.get("frames"):
            break
        time.sleep(0.05)
    assert_true(result_payload and result_payload.get("frames"), "perception engine should return result frames")
    assert_true(result_payload.get("view", {}).get("summary"), "perception result view summary missing")
    perception_records = get_json(client, "/api/result-store/records?kind=perception&taskId=%s" % sense_task["id"]).get("records") or []
    assert_true(perception_records, "ResultStore should index perception records")

    control_task = next((task for task in workspace.get("controlTasks") or []), None)
    assert_true(control_task, "workspace has no control task for active scene")
    control_started = post_json(client, "/api/controller/tasks/%s/start" % control_task["id"], {})
    assert_true(control_started.get("task", {}).get("computerJob", {}).get("status") == "succeeded", "control task should run through Computer")
    command_id = control_started.get("task", {}).get("controlCommand", {}).get("commandId")
    assert_true(command_id, "control task should create a command")
    command = get_json(client, "/api/controller/commands/%s" % command_id)["command"]
    assert_true(command.get("ack", {}).get("taskId") == control_task["id"], "control command ack should bind task id")
    control_records = get_json(client, "/api/result-store/records?kind=control&taskId=%s" % control_task["id"]).get("records") or []
    assert_true(control_records, "ResultStore should index control records")

    return {
        "ok": True,
        "sceneId": scene_id,
        "adapterStage": adapter_page["stage"]["title"],
        "sensorStage": sensor_page["stageTitle"],
        "controlSync": control_page["stage"]["syncLabel"],
        "computerStage": computer_page["stage"]["title"],
        "adapterDraft": adapter_draft["summary"]["check"],
        "sensorDraft": sensor_draft["summary"]["check"],
        "controlDraft": control_draft["summary"]["check"],
        "perceptionResult": result_payload["view"]["summary"],
        "resultRecords": len(perception_records) + len(control_records),
        "controlCommand": command_id,
    }


if __name__ == "__main__":
    print(json.dumps(run_smoke(), ensure_ascii=False))


