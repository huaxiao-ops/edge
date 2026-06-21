# ClawTLC Platform Architecture And Schema

本文记录当前 `clawtlc-platform` 的部署位置、代码目录、系统架构、核心链路和 SQLite 库表设计。当前版本以本文所在 `main` 提交为准；部署目录可用 `git log -1 --oneline` 确认。

## Deployment

| 项 | 当前值 |
| --- | --- |
| 服务器 | `172.25.72.183` |
| 服务器代码目录 | `/data/ClawTLC/clawtlc-platform` |
| Git remote | `/data/ClawTLC/clawtlc-platform.git` |
| 当前分支 | `main` |
| 当前提交 | 以服务器代码目录 `git log -1 --oneline` 为准 |
| Backend API | `0.0.0.0:5010` |
| Frontend static | `0.0.0.0:5011` |
| Frontend dist | `/data/ClawTLC/clawtlc-platform/frontend/dist` |
| Backend DB | `backend/instance/clawtlc.sqlite3` unless `CLAWTLC_DB_PATH` is set |
| Static result root | `frontend/public` unless `CLAWTLC_STATIC_ROOT` is set |

Backend start command:

```bash
cd /data/ClawTLC/clawtlc-platform/backend
./.venv/bin/python -m app --host 0.0.0.0 --port 5010
```

Frontend build and start command:

```bash
export PATH="$HOME/.local/bin:$PATH"
cd /data/ClawTLC/clawtlc-platform/frontend
npm ci
npm run build
python3 -m http.server 5011 --bind 0.0.0.0 --directory dist
```

## Code Directory

```text
clawtlc-platform/
  backend/
    app/
      main.py                Flask app factory, store bootstrap, optional Computer worker startup
      __main__.py            CLI entrypoint for `python -m app`
      routes.py              Common API blueprint, health/config/Object Hub/ResultStore/static routes
      store.py               PlatformStore, SQLite schema, workspace, Object Hub, task runtime, jobs, results, commands
      adapter_routes.py      Adapter HTTP routes
      adapter.py             Adapter view models, draft validation, scene/device/readiness helpers
      sensor_routes.py       Sensor HTTP routes
      sensor.py              Sensor runtime binding, result view, sensor page view
      perception_engine.py   Local PerceptionEngine and mock/result-provider execution
      control_routes.py      Controller HTTP routes
      control.py             Controller runtime binding, signal view, controller page view
      devices.py             Signal/device adapter abstraction
      computer_routes.py     Computer HTTP routes
      computer.py            Runner registry, Computer page view, HTTP/minimal runner
      computer_worker.py     In-process queued/running job worker
      roadnet_asset.py       Uploaded roadnet asset conversion helpers
      sumo_adapter.py        SUMO package inspection/import helpers
      config.py              Platform config/view options
      seed.py                Initial scenes, tasks, algorithms
  frontend/
    src/
      App.vue
      components/            AppHeader, MonitorShell
      modules/scene/         Adapter page UI
      modules/sense/         Sensor page UI
      modules/control/       Controller page UI
      modules/algo/          Computer page UI
      modules/workspace/     Shared modal/draft UI
      stores/monitor.ts      Pinia store, remote view loading, local fallback
      lib/                   API clients for adapter/sensor/controller/computer/workspace
      stage/                 MapLibre/roadnet stage
      styles/                xsm/adapter-ui visual system and base tokens
      data/                  Local seed/options/fallback data
  shared/contracts/          Public API contracts
  docs/                      Architecture, checklist, deployment notes
  deploy/                    Deployment helpers
```

## System Architecture

```mermaid
flowchart LR
  FE["Frontend 5011\nVue + Pinia\nrender backend view models"] --> API["Flask API 5010"]

  API --> OH["Object Hub\ntyped platform entities"]
  API --> AD["Adapter\nScene / DataSource / Device / Binding"]
  API --> SE["Sensor\nsubmit perception intent"]
  API --> CT["Controller\nsubmit control intent"]
  API --> CP["Computer\nRunner Job state machine"]
  API --> RS["ResultStore\nresult index + artifact path"]
  API --> CO["Command Outbox\nCommand / ACK / Audit"]

  AD --> DB["SQLite PlatformStore"]
  SE --> CP
  CT --> CP
  CP --> PE["PerceptionEngine / Algorithm Runner"]
  CP --> CR["Control Runner / Policy"]
  PE --> RS
  CR --> CO
  CO --> RS
  RS --> SE
  RS --> CT
  DB --> OH
```

Current intended chain:

```text
Adapter/Object Hub 登记对象与绑定
  -> Sensor/Controller 只提交任务意图
  -> Computer 创建/调度 Runner Job
  -> Runner 调算法/设备适配器
  -> ResultStore/Command Outbox 落盘
  -> 前端读取后端 view model
```

## Module Boundaries

| 模块 | 职责 | 主要文件 |
| --- | --- | --- |
| Object Hub | 聚合 typed entities，统一展示平台对象、绑定、任务、结果、命令 | `backend/app/store.py`, `backend/app/routes.py` |
| Adapter | 场景、路网、设备、数据源、空间绑定、SUMO 包导入和接入校验 | `adapter_routes.py`, `adapter.py`, `roadnet_asset.py`, `sumo_adapter.py` |
| Sensor | 感知任务 intent、绑定校验、任务状态、结果 view | `sensor_routes.py`, `sensor.py`, `perception_engine.py` |
| Controller | 控制任务 intent、控制对象绑定、信号状态、命令 ACK 和审计 | `control_routes.py`, `control.py`, `devices.py` |
| Computer | 算法注册、runner registry、job 状态机、worker tick、HTTP runner 适配 | `computer_routes.py`, `computer.py`, `computer_worker.py` |
| ResultStore | 感知/控制/仿真结果索引、artifact URL/path、metadata、反查 | `store.py`, `routes.py` |
| Command Outbox | 控制命令生成、设备适配器执行、ACK 更新、audit 记录 | `store.py`, `control_routes.py`, `devices.py` |
| Frontend | 远程模式只提交 intent、读取后端 page view、渲染 xsm/adapter-ui 样式 | `frontend/src/stores/monitor.ts`, `frontend/src/modules/*` |

## Public View APIs

Frontend remote mode should read these page view models as the primary data source:

| 页面 | API |
| --- | --- |
| Adapter / 场景 | `GET /api/adapter/page/view` |
| Sensor / 感知 | `GET /api/sensor/page/view` |
| Computer / 算法 | `GET /api/computer/page/view` |
| Controller / 控制 | `GET /api/controller/page/view` |

Other platform-level APIs:

| 能力 | API |
| --- | --- |
| Health | `GET /api/health` |
| Platform config | `GET /api/config` |
| Object Hub | `GET /api/object-hub?sceneId=` |
| ResultStore list | `GET /api/result-store/records?sceneId=&taskId=&jobId=&kind=&limit=` |
| ResultStore detail | `GET /api/result-store/records/:resultId` |

## Runtime Chains

### Sensor Chain

```text
POST /api/sensor/tasks/:id/start
  -> PlatformStore.start_sensor_task
  -> resolve_sensor_task_runtime
  -> create_computer_job(params.source="sensor-runtime")
  -> run_computer_job
  -> _execute_perception_runner
  -> PerceptionEngine.start_task
  -> upsert_result_record(kind="perception")
  -> GET /api/sensor/tasks/:id/results returns SensorResultView
```

Important rule: Sensor does not directly run algorithms from the frontend. It submits task intent; Computer owns runner execution.

### Controller Chain

```text
POST /api/controller/tasks/:id/start
  -> PlatformStore.start_control_task
  -> resolve_control_task_runtime
  -> create_computer_job(params.source="controller-runtime")
  -> run_computer_job
  -> _create_control_command_for_control_task
  -> create_control_command / execute_control_command
  -> control_commands stores command + ack + audit
  -> upsert_result_record(kind="control")
  -> controller page/result view reads command and ResultStore
```

Important rule: Controller does not directly mutate device state from the frontend. It submits control intent; Computer/Command Outbox creates auditable commands.

### Computer Job State Machine

Job states:

```text
queued -> running -> succeeded
queued -> running -> failed
queued/running -> cancelled
queued/running -> timeout
```

Compatibility path `POST /api/computer/jobs/:jobId/run` runs a job synchronously. Worker-style path uses `POST /api/computer/jobs/:jobId/tick` or `POST /api/computer/jobs/tick`. Optional in-process worker is enabled with:

```bash
CLAWTLC_COMPUTER_WORKER=1
CLAWTLC_COMPUTER_WORKER_INTERVAL=1.0
CLAWTLC_COMPUTER_WORKER_LIMIT=5
```

## SQLite Schema

Current schema lives in `backend/app/store.py::PlatformStore.init_schema`.

### `metadata`

System key-value metadata.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `key` | `TEXT PRIMARY KEY` | metadata key |
| `value` | `TEXT NOT NULL` | metadata value |

### `scenes`

Scene registry.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY` | scene id |
| `name` | `TEXT NOT NULL` | scene name |
| `roadnet_id` | `TEXT NOT NULL` | roadnet asset id |
| `roadnet_format` | `TEXT NOT NULL` | roadnet format |
| `roadnet_fmt` | `TEXT NOT NULL` | legacy/compat format |
| `roadnet_source_type` | `TEXT NOT NULL` | builtin/imported/source kind |
| `roadnet_file_name` | `TEXT` | source file name |
| `data_mode` | `TEXT NOT NULL` | online/replay/etc |
| `scene_type` | `TEXT NOT NULL DEFAULT 'intersection'` | scene type |
| `description` | `TEXT NOT NULL DEFAULT ''` | description |
| `status` | `TEXT NOT NULL DEFAULT 'ready'` | lifecycle status |
| `tags_json` | `TEXT NOT NULL DEFAULT '[]'` | tags |
| `semantic_objects_json` | `TEXT NOT NULL DEFAULT '{}'` | semantic/SUMO objects |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `roadnet_assets`

Imported/converted roadnet assets.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `roadnet_id` | `TEXT PRIMARY KEY` | roadnet id |
| `asset_json` | `TEXT NOT NULL` | renderable roadnet asset |
| `upload_meta_json` | `TEXT NOT NULL DEFAULT '{}'` | upload/import metadata |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `devices`

Scene devices.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `TEXT PRIMARY KEY` | device id |
| `scene_id` | `INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE` | owning scene |
| `type` | `TEXT NOT NULL` | device type |
| `name` | `TEXT NOT NULL` | device name |
| `vendor` | `TEXT NOT NULL` | vendor |
| `proto` | `TEXT NOT NULL` | protocol |
| `endpoint` | `TEXT` | endpoint URL/IP |
| `data_config` | `TEXT` | legacy/config text |
| `status` | `TEXT` | status |
| `capabilities_json` | `TEXT NOT NULL DEFAULT '[]'` | capability list |
| `role` | `TEXT` | role |
| `point_ids_json` | `TEXT NOT NULL DEFAULT '[]'` | roadnet point ids |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `data_sources`

Scene data sources.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `TEXT PRIMARY KEY` | source id |
| `scene_id` | `INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE` | owning scene |
| `name` | `TEXT NOT NULL` | source name |
| `source_type` | `TEXT NOT NULL` | online/replay/file/etc |
| `endpoint` | `TEXT` | endpoint/path |
| `status` | `TEXT NOT NULL` | lifecycle status |
| `config_json` | `TEXT NOT NULL DEFAULT '{}'` | config |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `spatial_bindings`

Device/data source to roadnet bindings.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `TEXT PRIMARY KEY` | binding id |
| `scene_id` | `INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE` | owning scene |
| `target_type` | `TEXT NOT NULL` | device/dataSource/etc |
| `target_id` | `TEXT NOT NULL` | target object id |
| `roadnet_element_type` | `TEXT NOT NULL` | lane/node/coordinate/etc |
| `roadnet_element_id` | `TEXT` | roadnet element id |
| `label` | `TEXT` | label |
| `position_json` | `TEXT NOT NULL DEFAULT '{}'` | position |
| `coverage_area_json` | `TEXT NOT NULL DEFAULT '{}'` | coverage area |
| `transform_json` | `TEXT NOT NULL DEFAULT '{}'` | transform/calibration |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `sensor_tasks`

Sensor task intents.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY` | task id |
| `type_name` | `TEXT NOT NULL` | object/state/event perception |
| `algo_name` | `TEXT NOT NULL` | algorithm display name |
| `algo_key` | `TEXT NOT NULL` | algorithm key |
| `status` | `TEXT NOT NULL` | ready/running/done/etc |
| `scene_id` | `INTEGER` | bound scene |
| `scene_name` | `TEXT` | denormalized scene name |
| `parameter_summary` | `TEXT` | parameter summary |
| `data_summary` | `TEXT` | data summary |
| `binding_json` | `TEXT NOT NULL DEFAULT '{}'` | task binding/config |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `control_tasks`

Controller task intents. Shape matches `sensor_tasks`.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY` | task id |
| `type_name` | `TEXT NOT NULL` | control task type |
| `algo_name` | `TEXT NOT NULL` | algorithm display name |
| `algo_key` | `TEXT NOT NULL` | algorithm key |
| `status` | `TEXT NOT NULL` | ready/running/done/etc |
| `scene_id` | `INTEGER` | bound scene |
| `scene_name` | `TEXT` | denormalized scene name |
| `parameter_summary` | `TEXT` | parameter summary |
| `data_summary` | `TEXT` | data summary |
| `binding_json` | `TEXT NOT NULL DEFAULT '{}'` | task binding/config |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `algorithms`

Computer algorithm registry.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `key` | `TEXT PRIMARY KEY` | algorithm key |
| `name` | `TEXT NOT NULL` | display name |
| `domain` | `TEXT NOT NULL` | `sense` or `control` |
| `input` | `TEXT NOT NULL` | input contract |
| `output` | `TEXT NOT NULL` | output contract |
| `metric` | `TEXT NOT NULL` | metric |
| `status` | `TEXT NOT NULL` | registered/disabled/etc |
| `implementation` | `TEXT NOT NULL` | not_connected/result_provider/http/etc |
| `created_at` | `TEXT NOT NULL` | created time |
| `updated_at` | `TEXT NOT NULL` | updated time |

### `task_runtime`

Runtime state for sensor/control tasks.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `task_id` | `INTEGER PRIMARY KEY` | task id |
| `status` | `TEXT NOT NULL` | runtime status |
| `started_at` | `INTEGER` | start timestamp ms |
| `updated_at` | `INTEGER` | update timestamp ms |
| `stopped_at` | `INTEGER` | stop timestamp ms |
| `cursor` | `INTEGER NOT NULL DEFAULT -1` | result cursor |
| `source` | `TEXT NOT NULL` | sensor-runtime/controller-runtime/computer-runtime |
| `error` | `TEXT` | latest error |
| `latest_frame_json` | `TEXT` | latest frame/result envelope |

### `control_commands`

Command Outbox with ACK and audit.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `command_id` | `TEXT PRIMARY KEY` | command id |
| `device_id` | `TEXT NOT NULL` | target device |
| `type` | `TEXT NOT NULL` | green-extension/set-mode/etc |
| `target_phase` | `INTEGER NOT NULL` | target signal phase |
| `requested_seconds` | `INTEGER NOT NULL` | requested duration |
| `status` | `TEXT NOT NULL` | accepted_pending/done/cancelled/etc |
| `ack_json` | `TEXT NOT NULL DEFAULT '{}'` | ACK payload |
| `signal_json` | `TEXT NOT NULL DEFAULT '{}'` | signal snapshot |
| `audit_json` | `TEXT NOT NULL DEFAULT '[]'` | audit trail |
| `created_at` | `INTEGER NOT NULL` | created timestamp ms |
| `updated_at` | `INTEGER NOT NULL` | updated timestamp ms |

### `computer_jobs`

Computer Runner Job store.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `job_id` | `TEXT PRIMARY KEY` | job id |
| `runner_key` | `TEXT NOT NULL` | runner key |
| `algorithm_key` | `TEXT NOT NULL` | algorithm key |
| `status` | `TEXT NOT NULL` | queued/running/succeeded/failed/cancelled/timeout |
| `params_json` | `TEXT NOT NULL DEFAULT '{}'` | job params |
| `result_json` | `TEXT NOT NULL DEFAULT '{}'` | runner result |
| `trace_json` | `TEXT NOT NULL DEFAULT '[]'` | state transition trace |
| `message` | `TEXT NOT NULL DEFAULT ''` | status message |
| `created_at` | `INTEGER NOT NULL` | created timestamp ms |
| `updated_at` | `INTEGER NOT NULL` | updated timestamp ms |
| `stopped_at` | `INTEGER` | terminal timestamp ms |

### `result_records`

ResultStore index.

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `result_id` | `TEXT PRIMARY KEY` | result id |
| `kind` | `TEXT NOT NULL` | perception/control/simulation/etc |
| `scene_id` | `INTEGER` | scene id |
| `task_id` | `INTEGER` | task id |
| `job_id` | `TEXT` | computer job id |
| `status` | `TEXT NOT NULL` | result status |
| `summary` | `TEXT NOT NULL DEFAULT ''` | result summary |
| `artifact_url` | `TEXT NOT NULL DEFAULT ''` | public artifact URL |
| `artifact_path` | `TEXT NOT NULL DEFAULT ''` | local artifact path |
| `metadata_json` | `TEXT NOT NULL DEFAULT '{}'` | metadata |
| `created_at` | `INTEGER NOT NULL` | created timestamp ms |
| `updated_at` | `INTEGER NOT NULL` | updated timestamp ms |
| `expires_at` | `INTEGER` | cleanup timestamp ms |

## Entity Relationships

```mermaid
erDiagram
  scenes ||--o{ devices : owns
  scenes ||--o{ data_sources : owns
  scenes ||--o{ spatial_bindings : owns
  scenes ||--o{ sensor_tasks : binds
  scenes ||--o{ control_tasks : binds
  algorithms ||--o{ computer_jobs : runs
  computer_jobs ||--o{ result_records : produces
  sensor_tasks ||--o{ result_records : produces
  control_tasks ||--o{ result_records : produces
  control_commands ||--o{ result_records : audits
```

Notes:

- `devices`, `data_sources`, and `spatial_bindings` use database foreign keys to `scenes`.
- `sensor_tasks.scene_id` and `control_tasks.scene_id` are nullable to preserve compatibility with older task records.
- `result_records.task_id` can refer to a sensor or control task; `kind` disambiguates.
- `control_commands` links to tasks/scenes/jobs through `ack_json.taskId`, `ack_json.sceneId`, and `ack_json.computerJobId`.
- Object Hub is not a physical table; it is a typed projection built from the physical tables.

## Object Hub Typed Entities

`GET /api/object-hub` currently returns:

```text
Scene
DataSource
Device
AdapterInstance
SensorInstance
ControllerInstance
ComputeResource
Algorithm
RunnerJob
ResultRecord
Command
AckRecord
```

Each entity follows the same public shape:

```text
id
type
version
config
bindings
status
createdAt
updatedAt
```

## Migration Notes

The current implementation intentionally keeps Flask + SQLite as the incremental platform baseline. Schema boundaries are already organized so a later PostgreSQL/Redis/Celery migration can preserve business semantics:

- Move physical tables to PostgreSQL with the same entity names.
- Split `*_json` columns into child tables only when query/index requirements justify it.
- Replace in-process Computer worker with Redis/Celery while preserving `computer_jobs` state transitions.
- Keep `ResultStore` and `Command Outbox` as first-class modules instead of embedding result/ACK state inside page UI state.
