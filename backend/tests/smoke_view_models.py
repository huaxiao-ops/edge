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
    from app.section_cycle_metrics import SectionCycleMetricTracker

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
    algorithm_keys = {item.get("key") for item in computer_page.get("algorithms") or []}
    assert_true(
        algorithm_keys
        == {
            "sumo-object-perception",
            "sumo-event-perception",
            "sumo-state-perception",
            "station-priority-control",
            "section-priority-control",
        },
        "computer page should expose only real manifest-backed algorithms",
    )
    assert_true(not {"bev-lss", "yolov8", "signal-opt"} & algorithm_keys, "placeholder algorithms must stay hidden")
    assert_true(
        all((item.get("algorithmKey") or "") in algorithm_keys for item in computer_page.get("jobs") or []),
        "retired placeholder jobs must stay out of the algorithm page",
    )
    station_page_algorithm = next(
        item
        for item in computer_page.get("algorithms") or []
        if item.get("key") == "station-priority-control"
    )
    assert_true(
        {"data", "targets", "outputs", "commands"}
        <= set((station_page_algorithm.get("contractSummary") or {}).keys()),
        "algorithm page should expose manifest contracts",
    )
    assert_true(
        station_page_algorithm.get("integrationMode") in {"SDK 模式", "内置兼容"},
        "algorithm page should expose plugin integration mode",
    )
    manifest_schema = get_json(client, "/api/computer/algorithms/schema")["schema"]
    assert_true(manifest_schema.get("title") == "ClawTLC Algorithm Manifest", "algorithm schema endpoint missing")
    manifest = get_json(client, "/api/computer/algorithms/station-priority-control/manifest")["manifest"]
    assert_true(manifest.get("runner", {}).get("mode") == "control-stream", "station manifest runner mode missing")
    assert_true(manifest.get("schemaVersion") == 2, "station manifest should use schema v2")
    assert_true(
        {item.get("contract") for item in manifest.get("dataRequirements") or []}
        >= {"perception.object-state/v1", "perception.signal-state/v1"},
        "station manifest data contracts missing",
    )
    assert_true(
        any(item.get("entityType") == "signal" for item in manifest.get("targets") or []),
        "station manifest control target missing",
    )
    assert_true(
        {item.get("renderer") for item in manifest.get("outputs") or []}
        >= {"sumo-runtime-map", "control-command-stream", "metric-table"},
        "station manifest output contracts missing",
    )
    assert_true(
        {
            "候选控制表",
            "最终决策表",
            "控制命令表",
            "执行记录表",
            "执行反馈表",
            "信号供给表",
        }
        <= {item.get("label") for item in manifest.get("outputs") or []},
        "station manifest should expose the six control runtime tables",
    )
    station_manifest_fields = manifest.get("parameterFields") or []
    assert_true(len(station_manifest_fields) == 14, "station manifest should expose all fourteen parameter fields")
    assert_true(
        all(str(item.get("label") or "").strip() and str(item.get("label")) != str(item.get("key")) for item in station_manifest_fields),
        "station manifest parameter labels should be localized",
    )
    validated = post_json(client, "/api/computer/algorithms/station-priority-control/validate", {})["algorithm"]
    assert_true(validated.get("status") == "available", "station plugin healthcheck should pass")
    rescan = post_json(client, "/api/computer/algorithms/rescan", {})["report"]
    assert_true(rescan.get("active") == 5 and not rescan.get("errors"), "algorithm rescan should find five healthy plugins")
    stream_job_error = post_json_error(
        client,
        "/api/computer/jobs",
        {"algorithmKey": "station-priority-control", "params": {}},
    )
    assert_true("持续算法" in stream_job_error.get("error", ""), "stream algorithms must reject generic Computer jobs")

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
    assert_true(
        next(item for item in station_fields if item.get("key") == "greenExtensionSeconds").get("label") == "固定绿灯延长时长",
        "station draft should use the localized green-extension label",
    )
    assert_true(
        next(item for item in station_fields if item.get("key") == "requestLeadMinS").get("defaultValue") == 12,
        "station draft should preserve the algorithm request-window lower bound",
    )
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
    store = app.config["PLATFORM_STORE"]
    with store.connect() as conn:
        conn.execute(
            "UPDATE control_tasks SET type_name = 'site-priority' WHERE id = ?",
            (station_control_task["id"],),
        )
    assert_true(
        store.get_control_task(int(station_control_task["id"])).get("typeName") == "节点保障",
        "legacy site-priority tasks should read as node priority",
    )

    legacy_algorithm_error = post_json_error(
        client,
        "/api/controller/tasks",
        {
            "task": {
                "typeName": "感知触发控制联动",
                "algoKey": "signal-opt",
                "sceneId": scene_id,
            }
        },
    )
    assert_true("Catalog" in legacy_algorithm_error.get("error", ""), "unregistered placeholder task should be rejected")

    sumo_scene = post_json(
        client,
        "/api/scenes",
        {
            "scene": {
                "name": "进出站保障",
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
        assert_true(len(map_config.get("stations") or []) == 3, "SUMO map config should expose three virtual stations")
        assert_true(
            all(item.get("movementLabel") and item.get("controlledLinks") for item in map_config.get("junctions") or []),
            "SUMO map junctions should explain corridor signal movements",
        )
        if task.get("algoKey") == "sumo-object-perception":
            assert_true((payload.get("view") or {}).get("panelTitle") == "当前在网公交", "object view should be bus-only")
            assert_true(
                all(item.get("targetBus") for item in (payload.get("view") or {}).get("objects") or []),
                "object view should hide background vehicles",
            )
        if task.get("algoKey") == "sumo-state-perception":
            assert_true(
                all(
                    item.get("queueVehicleCount") is not None
                    and item.get("stoppedVehicleCount") is not None
                    and item.get("queueLengthM") is not None
                    and item.get("runState") in {"畅通", "缓行", "排队"}
                    for item in (payload.get("view") or {}).get("states") or []
                ),
                "state view should expose canonical queue fields",
            )
        result_payloads.append(payload)
    run_ids = {payload.get("task", {}).get("perceptionRunId") for payload in result_payloads}
    assert_true(len(run_ids) == 1, "three SUMO perception tasks should share one stream run")
    settings_response = get_json(client, "/api/sensor/scenes/%s/runtime/settings" % sumo_scene_id)
    assert_true((settings_response.get("settings") or {}).get("speedRate") == 2, "SUMO runtime should default to 2x")
    patched_settings = client.patch(
        "/api/sensor/scenes/%s/runtime/settings" % sumo_scene_id,
        json={"speedRate": 4},
    ).get_json()
    assert_true(patched_settings and patched_settings.get("ok"), "SUMO runtime speed PATCH should succeed")
    assert_true((patched_settings.get("settings") or {}).get("speedRate") == 4, "SUMO runtime should switch to 4x")
    client.patch("/api/sensor/scenes/%s/runtime/settings" % sumo_scene_id, json={"speedRate": 2})

    event_map_config = (result_payloads[1].get("view") or {}).get("mapConfig") or {}
    virtual_station = (event_map_config.get("stations") or [])[0]
    transition_run_id = "station-transition-smoke"
    station_vehicle = {
        "vehicleId": "v3_target_bus_transition",
        "targetBus": True,
        "laneId": virtual_station["laneId"],
        "lanePositionM": virtual_station["startPosM"],
    }
    arrival = store._live_sumo_station_events(
        transition_run_id,
        sumo_scene_id,
        [station_vehicle],
        10.0,
    )
    repeated_arrival = store._live_sumo_station_events(
        transition_run_id,
        sumo_scene_id,
        [station_vehicle],
        11.0,
    )
    departure = store._live_sumo_station_events(
        transition_run_id,
        sumo_scene_id,
        [],
        12.0,
    )
    assert_true(
        len(arrival) == 1
        and arrival[0].get("eventType") == "station_arrival"
        and not repeated_arrival
        and len(departure) == 1
        and departure[0].get("eventType") == "station_departure",
        "virtual station events should only be emitted on arrival/departure transitions",
    )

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
            "vehicle_latest_state",
            "vehicle_state_history",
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
        station_control.get("source") == "platform-perception-live-algorithm",
        "station control should consume the platform perception stream through the live v3_03 adapter",
    )
    assert_true(station_control.get("simTimeS") is not None, "station control should expose simTimeS")
    station_runs = get_json(client, "/api/controller/tasks/%s/runs" % stale_station_task["id"])["runs"]
    assert_true(station_runs and station_runs[0].get("runId") == station_control.get("controlRunId"), "run list should expose the active immutable evaluation snapshot")
    station_analytics = get_json(client, "/api/controller/runs/%s/analytics" % station_control.get("controlRunId"))["analytics"]
    assert_true((station_analytics.get("run") or {}).get("etaSource") == "native", "station analytics should identify native ETA")
    station_expected_buses = (station_analytics.get("run") or {}).get("expectedBusIds") or []
    assert_true(station_expected_buses, "station analytics should expose the target bus set")
    station_eta_impact = get_json(
        client,
        "/api/controller/runs/%s/eta-impact?busId=%s&checkpointKey=downstream_arrival"
        % (station_control.get("controlRunId"), station_expected_buses[0]),
    )["impact"]
    assert_true(station_eta_impact.get("sceneId") == sumo_scene_id, "ETA impact should preserve the authoritative scene binding")
    assert_true(station_eta_impact.get("busId") == station_expected_buses[0], "ETA impact should preserve the selected bus")
    station_manifest = get_json(client, "/api/computer/algorithms/station-priority-control/manifest")["manifest"]
    assert_true((station_manifest.get("evaluation") or {}).get("etaSource") == "native", "algorithm manifest should expose checkpoint evaluation metadata")
    assert_true(
        ((station_manifest.get("evaluation") or {}).get("punctuality") or {}).get("checkpointKey") == "downstream_arrival",
        "station manifest should declare the dynamic punctuality target",
    )
    invalid_experiment = post_json_error(
        client,
        "/api/controller/experiments",
        {
            "baseTaskId": stale_station_task["id"],
            "cyclesPerVariant": 1,
            "variants": [
                {"label": "reference", "parameterValues": {"greenExtensionSeconds": 8}},
                {"label": "invalid", "parameterValues": {"greenExtensionSeconds": 80}},
            ],
        },
    )
    assert_true("固定绿灯延长时长" in invalid_experiment.get("error", ""), "experiment API should validate manifest parameter limits")
    assert_true(store.get_control_task(stale_station_task["id"])["status"] == "running", "invalid experiment requests must not change the control runtime")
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
    advance_deadline = time.time() + 8.0
    second_live_frame = first_live_frame
    while time.time() < advance_deadline:
        time.sleep(0.2)
        second_live_frame = store.latest_sumo_runtime_frame(sumo_scene_id)
        if float(second_live_frame.get("simTimeS") or 0) > first_sim_time:
            break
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
            """
            SELECT
                (SELECT COUNT(*) FROM control_runtime_logs WHERE task_id = ?) +
                (SELECT COUNT(*) FROM control_runtime_diagnostics WHERE task_id = ?) AS count
            """,
            (stale_station_task["id"], stale_station_task["id"]),
        ).fetchone()["count"]
        physical_command_count = conn.execute(
            "SELECT COUNT(*) AS count FROM control_commands WHERE command_id LIKE ?",
            ("station-live-%",),
        ).fetchone()["count"]
        assert_true(log_count > 0, "live station algorithm should persist runtime observations without REST-driven execution")
        assert_true(physical_command_count == 0, "station control should not write a physical command before algorithm eligibility")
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
    running_conflict = post_json_error(client, "/api/controller/tasks/%s/start" % live_section_task["id"], {})
    assert_true(
        "同一场景同一时间只能运行一个控制任务" in running_conflict.get("error", ""),
        "same-scene controls should be configurable but mutually exclusive while running",
    )
    post_json(client, "/api/controller/tasks/%s/stop" % stale_station_task["id"], {})
    section_started = post_json(client, "/api/controller/tasks/%s/start" % live_section_task["id"], {})["task"]
    assert_true(section_started.get("status") == "running", "section priority should run on the shared SUMO stream")
    baseline_status = get_json(client, "/api/controller/tasks/%s/baseline" % live_section_task["id"])["baseline"]
    assert_true(baseline_status.get("status") == "pending", "missing live baseline should schedule the next natural cycle")
    assert_true(not baseline_status.get("averageSpeedKph"), "new section runs must not expose the legacy CSV baseline")
    recalibration = post_json(
        client,
        "/api/controller/tasks/%s/baseline/calibrate" % live_section_task["id"],
        {"cycleCount": 3},
    )["baseline"]
    assert_true(recalibration.get("requestedCycles") == 3, "pending automatic calibration should accept a three-cycle override")
    assert_true(
        store._next_section_cycle_mode(live_section_task, "smoke-next-section-run") == "baseline",
        "the next natural cycle should enter no-control baseline mode",
    )
    calibrating = get_json(client, "/api/controller/tasks/%s/baseline" % live_section_task["id"])["baseline"]
    assert_true(calibrating.get("status") == "calibrating", "persisted calibration state should remain authoritative")
    assert_true(calibrating.get("requestedCycles") == 3, "calibration transition should retain the requested cycle count")
    section_view = get_json(client, "/api/controller/tasks/%s/view" % live_section_task["id"])["view"]
    section_control = section_view.get("sectionControl") or {}
    assert_true(
        section_control.get("source") == "platform-perception-live-section-algorithm",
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
            """
            SELECT
                (SELECT COUNT(*) FROM control_runtime_logs WHERE task_id = ?) +
                (SELECT COUNT(*) FROM control_runtime_diagnostics WHERE task_id = ?) AS count
            """,
            (live_section_task["id"], live_section_task["id"]),
        ).fetchone()["count"]
    assert_true(section_log_count > 0, "live section algorithm should persist controlled runtime logs")
    metric_config = store._section_metric_config(sumo_scene_id)
    for cycle_index in range(1, 4):
        completed_tracker = SectionCycleMetricTracker(
            run_id="smoke-baseline-complete-%s" % cycle_index,
            scene_id=sumo_scene_id,
            task_id=int(live_section_task["id"]),
            mode="baseline",
            config=metric_config,
            started_at=int(time.time() * 1000),
        )
        completed_tracker.completed = {
            vehicle_id: {"vehicleId": vehicle_id, "averageSpeedKph": 18.0, "travelTimeS": 100.0}
            for vehicle_id in metric_config.get("expectedVehicleIds") or []
        }
        store._section_cycle_trackers[completed_tracker.run_id] = completed_tracker
        store._finalize_section_cycle(
            sumo_scene_id,
            completed_tracker.run_id,
            "target-buses-completed",
            int(time.time() * 1000),
        )
    completed_baseline = store.section_baseline_status(int(live_section_task["id"]))
    assert_true(completed_baseline.get("status") == "completed", "a complete no-control cycle should publish a baseline")
    assert_true(completed_baseline.get("averageSpeedKph") == 18.0, "baseline should use measured J11-J12 vehicle results")
    post_json(client, "/api/controller/tasks/%s/baseline/calibrate" % live_section_task["id"], {"cycleCount": 1})
    store._next_section_cycle_mode(live_section_task, "smoke-baseline-invalid")
    invalid_tracker = SectionCycleMetricTracker(
        run_id="smoke-baseline-invalid",
        scene_id=sumo_scene_id,
        task_id=int(live_section_task["id"]),
        mode="baseline",
        config=metric_config,
        started_at=int(time.time() * 1000),
    )
    store._section_cycle_trackers[invalid_tracker.run_id] = invalid_tracker
    store._finalize_section_cycle(
        sumo_scene_id,
        invalid_tracker.run_id,
        "max-sim-time",
        int(time.time() * 1000),
    )
    retained_baseline = store.section_baseline_status(int(live_section_task["id"]))
    assert_true(retained_baseline.get("status") == "completed", "an invalid recalibration must retain the last valid baseline")
    assert_true(retained_baseline.get("calibrationStatus") == "invalid", "the failed recalibration should remain auditable")
    assert_true(retained_baseline.get("averageSpeedKph") == 18.0, "invalid calibration must not overwrite baseline metrics")
    post_json(client, "/api/controller/tasks/%s/stop" % live_section_task["id"], {})
    for task in refreshed_tasks:
        post_json(client, "/api/perception/tasks/%s/stop" % task["id"], {})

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
        "catalogAlgorithms": len(algorithm_keys),
        "stationControlRun": station_started.get("controlRunId"),
        "sectionControlRun": section_started.get("controlRunId"),
    }


if __name__ == "__main__":
    print(json.dumps(run_smoke(), ensure_ascii=False))


