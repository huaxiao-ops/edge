# Adapter API v1

`Adapter` 负责把真实世界或仿真里的交通场景接入平台。它面对的核心对象是 `Scene`；路网、数据源、设备、空间绑定和语义对象都是 `Scene` 的属性，不作为独立业务主线存在。

## Object Ownership

| 对象 | 所属 | 说明 |
| --- | --- | --- |
| `Scene` | Adapter | 平台运行的基本空间单元 |
| `RoadnetAsset` | Adapter | 路网可视化资产，供前端 `StageCanvas` 使用 |
| `Device` | `Scene.devices` | 场景下设备，后续被 Sensor / Controller 任务绑定 |
| `DataSource` | `Scene.dataSources` | 在线或离线数据源，后续被任务引用 |
| `SpatialBinding` | `Scene.spatialBindings` | 设备、数据源、信号机、站点、区段与路网元素的绑定 |
| `SceneContext` | Adapter | 面向 Sensor / Controller 的完整场景上下文 |

## Endpoint Summary

| 方法 | 路径 | 状态 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/scenes` | implemented | 获取场景列表 |
| POST | `/api/scenes` | implemented | 创建内置或导入场景 |
| GET | `/api/adapter/scenes/draft` | implemented | 获取新增场景草稿默认值、路网 accept 与后端校验结果 |
| POST | `/api/adapter/scenes/draft/check` | implemented | 校验新增场景草稿能否保存 |
| POST | `/api/adapter/scenes/draft/view` | implemented | 根据当前草稿生成新增场景弹窗展示模型、摘要和保存门禁 |
| POST | `/api/adapter/scenes/create-plan` | implemented | 把新增场景草稿归一化为后端创建计划 |
| POST | `/api/adapter/scenes/create` | implemented | 按后端创建计划创建场景并返回 workspace |
| POST | `/api/adapter/scenes/sumo/inspect-draft` | implemented | 按新增场景草稿解析 SUMO 包 |
| GET | `/api/scenes/:id` | implemented | 获取单个场景 |
| PATCH | `/api/scenes/:id` | implemented | 修改场景基础字段 |
| DELETE | `/api/scenes/:id` | implemented | 删除场景及挂接任务 |
| GET | `/api/adapter/scenes/:id/context` | implemented | 获取完整 `SceneContext` |
| GET | `/api/adapter/scenes/:id/readiness` | implemented | 获取场景接入检查 |
| GET | `/api/adapter/page/view` | implemented | 获取场景页面展示模型 |
| POST | `/api/scenes/:id/devices` | implemented | 修改 `Scene.devices`，给场景新增设备 |
| PATCH | `/api/scenes/:id/devices/:deviceId` | implemented | 修改 `Scene.devices` 中的设备 |
| POST | `/api/adapter/devices/normalize` | implemented | 规范化未保存设备草稿并返回后端推断能力 |
| POST | `/api/adapter/devices/check` | implemented | 检查未保存设备草稿并返回带状态的 device |
| POST | `/api/adapter/scenes/:id/devices/:deviceId/check` | implemented | 检查场景设备 endpoint 并写回设备状态 |
| DELETE | `/api/scenes/:id/devices/:deviceId` | implemented | 删除 `Scene.devices` 中的设备 |
| POST | `/api/adapter/scenes/:id/data-sources` | implemented | 给场景新增数据源 |
| PATCH | `/api/adapter/scenes/:id/data-sources/:sourceId` | implemented | 修改场景数据源 |
| DELETE | `/api/adapter/scenes/:id/data-sources/:sourceId` | implemented | 删除场景数据源 |
| POST | `/api/adapter/scenes/:id/spatial-bindings` | implemented | 给场景新增空间绑定 |
| PATCH | `/api/adapter/scenes/:id/spatial-bindings/:bindingId` | implemented | 修改空间绑定 |
| DELETE | `/api/adapter/scenes/:id/spatial-bindings/:bindingId` | implemented | 删除空间绑定 |
| POST | `/api/adapter/sumo-packages/inspect` | implemented | 扫描 SUMO 包，不创建场景 |
| POST | `/api/adapter/sumo-packages/import` | implemented | 导入 SUMO 包并注册为场景 |
| GET | `/api/adapter/scenes/:id/sumo/context` | implemented | 获取场景 SUMO 上下文与 TraCI 契约 |
| GET | `/api/adapter/scenes/:id/sumo/results` | implemented | 获取场景结果数据预览和摘要 |
| POST | `/api/devices/check` | implemented | 检查设备 endpoint |
| POST | `/api/adapter/roadnets/import` | planned | 单独导入路网资产 |
| POST | `/api/adapter/roadnets/convert` | implemented | 单独执行路网转换 |

## List Scenes

`GET /api/scenes`

Response:

```json
{
  "ok": true,
  "scenes": [
    {
      "id": 1,
      "name": "高速北 T 形路口",
      "roadnetId": "gaosubei",
      "roadnetFormat": "geojson",
      "roadnetFmt": "GeoJSON 车道线 + 触发区",
      "roadnetSourceType": "builtin",
      "roadnetFileName": null,
      "dataMode": "在线感知",
      "sceneType": "intersection",
      "status": "ready",
      "devices": [],
      "dataSources": [],
      "spatialBindings": [],
      "semanticObjects": {}
    }
  ]
}
```

## Scene Page View

`GET /api/adapter/page/view?activeSceneId=&query=`

后端生成场景页展示模型，包含舞台标题/页脚、场景列表卡片、当前场景摘要、路网详情、设备行、数据源、空间绑定、readiness 项和空列表文案。远端模式下前端应优先渲染该 view，避免自行拼接场景过滤、设备能力标签、接入检查状态和页面摘要。

## Create Scene

### Create Scene Draft

`GET /api/adapter/scenes/draft`

后端按平台配置生成新增场景草稿默认值，并返回路网文件 accept、SUMO 接入方式和初始校验结果。前端弹窗应优先读取该接口，不再把路网格式、SUMO 接入方式和保存门禁写死在组件里。

`POST /api/adapter/scenes/draft/view` 接收当前草稿，返回 `validation`、`summary.roadnet`、`summary.dataSource`、`summary.device`、`summary.check`、设备/告警计数和 `canSave`。远端场景弹窗应优先渲染该 view，避免在组件内自行拼接接入摘要和保存门禁。

Response:

```json
{
  "ok": true,
  "draft": {
    "name": "",
    "roadnetSourceType": "builtin",
    "builtinRoadnetId": "gaosubei",
    "roadnetFormat": "geojson",
    "dataMode": "离线数据",
    "sumoImportMode": "package-path",
    "dataSourceName": "场景数据源",
    "dataSourceType": "online",
    "roadnetAccept": {
      "geojson": ".json,.geojson,application/json",
      "opennet": ".json,application/json",
      "sumo": ".net.xml,.xml,application/xml,text/xml"
    },
    "sumoImportModeOptions": [
      { "value": "package-path", "label": "服务器路径" },
      { "value": "package-zip", "label": "上传 ZIP" },
      { "value": "net-file", "label": "上传 .net.xml" }
    ],
    "validation": {
      "canSave": true,
      "issue": "",
      "issues": [],
      "roadnetAccept": ".json,.geojson,application/json",
      "normalized": {
        "roadnetSourceType": "builtin",
        "roadnetFormat": "geojson",
        "sumoImportMode": "package-path",
        "dataSourceName": "场景数据源",
        "dataSourceType": "online"
      }
    }
  }
}
```

### Check Scene Draft

`POST /api/adapter/scenes/draft/check`

前端提交用户当前输入和文件选择状态，后端返回保存门禁、阻塞原因和规范化摘要。上传文件本体仍由创建接口处理；校验接口只接收 `roadnetFileSelected`、`sumoPackageFileSelected` 和文件名等轻量意图。

Request:

```json
{
  "draft": {
    "roadnetSourceType": "imported",
    "roadnetFormat": "sumo",
    "sumoImportMode": "package-path",
    "sumoPackagePath": "/data/ClawTLC/case-a",
    "roadnetFileSelected": false,
    "sumoPackageFileSelected": false,
    "dataSourceName": "SUMO 场景文件",
    "dataSourceType": "offline"
  }
}
```

Response:

```json
{
  "ok": true,
  "validation": {
    "canSave": true,
    "issue": "",
    "issues": [],
    "roadnetAccept": ".net.xml,.xml,application/xml,text/xml",
    "normalized": {
      "roadnetSourceType": "imported",
      "roadnetFormat": "sumo",
      "sumoImportMode": "package-path",
      "dataSourceName": "SUMO 场景文件",
      "dataSourceType": "offline"
    }
  }
}
```

### Build Scene Create Plan

`POST /api/adapter/scenes/create-plan`

后端把新增场景草稿归一化为创建计划。该接口主要用于预览、调试和 UI 摘要；正式创建应使用 `POST /api/adapter/scenes/create`，由后端按同一 plan 完成落库或导入。

Request:

```json
{
  "draft": {
    "name": "嘉定 SUMO 场景",
    "roadnetSourceType": "imported",
    "roadnetFormat": "sumo",
    "sumoImportMode": "package-path",
    "sumoPackagePath": "/data/ClawTLC/sumo-packages/case-a",
    "dataMode": "离线场景数据",
    "dataSourceName": "SUMO 场景文件",
    "dataSourceType": "offline",
    "devices": []
  }
}
```

Response:

```json
{
  "ok": true,
  "plan": {
    "mode": "sumo-package",
    "scene": {
      "name": "嘉定 SUMO 场景",
      "dataMode": "离线场景数据",
      "roadnetFormat": "sumo",
      "roadnetSourceType": "imported",
      "devices": [],
      "dataSourceDraft": {
        "name": "SUMO 场景文件",
        "endpoint": "",
        "sourceType": "offline"
      }
    },
    "packagePath": "/data/ClawTLC/sumo-packages/case-a",
    "requiresRoadnetFile": false,
    "requiresSumoPackagePath": true,
    "requiresSumoPackageZip": false,
    "validation": {
      "canSave": true,
      "issue": "",
      "issues": []
    }
  }
}
```

### Create Scene From Draft

`POST /api/adapter/scenes/create`

统一新增场景入口。前端提交草稿和可选文件，由 Adapter 后端生成 create plan，并按 `builtin`、`sumo-package` 或 `imported-roadnet` 完成创建，最后返回 `scene`、`plan` 和最新 `workspace`。这使新增场景的创建分支、路网 ID、`roadnetFmt`、数据源规范化和 SUMO 导入模式都归 Adapter 所有。

JSON Request，用于内置路网或 SUMO package-path：

```json
{
  "draft": {
    "name": "新建路口场景",
    "roadnetSourceType": "builtin",
    "builtinRoadnetId": "gaosubei",
    "roadnetFormat": "geojson",
    "dataMode": "在线感知",
    "dataSourceName": "RTSP",
    "dataSourceEndpoint": "rtsp://example/live",
    "dataSourceType": "online",
    "devices": []
  }
}
```

Multipart Request，用于上传 SUMO zip 或普通路网文件：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `draft` | JSON string | 是 | 新增场景草稿 |
| `roadnetFile` | file | 普通导入或 SUMO `net-file` 必填 | 路网文件 |
| `sumoPackageZip` | file | SUMO `package-zip` 必填 | SUMO 包 zip |

Response:

```json
{
  "ok": true,
  "mode": "builtin",
  "scene": {
    "id": 5,
    "name": "新建路口场景",
    "roadnetId": "gaosubei",
    "roadnetFormat": "geojson",
    "roadnetFmt": "GeoJSON 车道线 + 触发区"
  },
  "plan": {},
  "workspace": {}
}
```

### Inspect SUMO Draft

`POST /api/adapter/scenes/sumo/inspect-draft`

面向新增场景弹窗的 SUMO 解析入口。前端提交当前场景草稿和可选 `sumoPackageZip`，后端复用 create plan 决定 package-path 或 package-zip，并返回 manifest、plan 和摘要。前端不再自行判断“服务器路径还是 zip”或拼装底层 inspect 请求。

JSON Request:

```json
{
  "draft": {
    "roadnetSourceType": "imported",
    "roadnetFormat": "sumo",
    "sumoImportMode": "package-path",
    "sumoPackagePath": "/data/ClawTLC/sumo-packages/case-a",
    "dataSourceName": "SUMO 场景文件",
    "dataSourceType": "offline"
  }
}
```

Multipart Request:

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `draft` | JSON string | 是 | 新增场景草稿 |
| `sumoPackageZip` | file | `sumoImportMode=package-zip` 时必填 | SUMO 包 zip |

Response:

```json
{
  "ok": true,
  "manifest": {},
  "plan": {},
  "summary": {
    "label": "1 个配置 · 6 条车道 · 3 个路口 · 0 张结果表",
    "primaryScenario": {},
    "warnings": []
  }
}
```

### JSON 创建

用于选择已有路网创建场景。若需要上传新路网，使用 Multipart 导入创建，由 Adapter 后端生成 `RoadnetAsset`。

`POST /api/scenes`

Request:

```json
{
  "scene": {
    "name": "新建路口场景",
    "roadnetId": "custom-roadnet-001",
    "roadnetFormat": "geojson",
    "roadnetFmt": "GeoJSON 路网",
    "roadnetSourceType": "imported",
    "roadnetFileName": "roadnet.geojson",
    "dataMode": "在线感知",
    "sceneType": "intersection",
    "devices": [
      {
        "type": "路侧摄像头",
        "name": "东进口摄像头",
        "vendor": "海康威视",
        "proto": "RTSP",
        "endpoint": "rtsp://10.0.0.12/live/main",
        "dataConfig": "1080p 主码流",
        "status": "待连接",
        "capabilities": ["camera_stream"],
        "role": "视频感知输入"
      }
    ],
    "dataSources": [
      {
        "name": "路侧视频数据源",
        "sourceType": "online",
        "endpoint": "rtsp://10.0.0.12/live/main",
        "status": "ready"
      }
    ],
    "spatialBindings": [],
    "semanticObjects": {}
  }
}
```

Response:

```json
{
  "ok": true,
  "scene": {
    "id": 5,
    "name": "新建路口场景",
    "roadnetId": "custom-roadnet-001",
    "roadnetFormat": "geojson",
    "roadnetFmt": "GeoJSON 路网",
    "roadnetSourceType": "imported",
    "roadnetFileName": "roadnet.geojson",
    "dataMode": "在线感知",
    "sceneType": "intersection",
    "devices": [],
    "dataSources": [],
    "spatialBindings": [],
    "semanticObjects": {}
  }
}
```

### Multipart 导入创建

用于“新增场景”弹窗一次性提交路网文件和场景元数据。Adapter 后端负责保存原始文件、转换并持久化 `RoadnetAsset`。

`POST /api/scenes`

`multipart/form-data` 字段：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `scene` | JSON string | 是 | `Scene` 元数据 |
| `roadnetFile` | file | 是 | 原始路网文件 |
| `asset` | JSON string | 否 | 旧版兼容字段；新前端不提交，后端会从 `roadnetFile` 生成 |

`scene` 示例：

```json
{
  "name": "导入场景",
  "roadnetId": "roadnet-20260614-001",
  "roadnetFormat": "sumo",
  "roadnetFmt": "SUMO 路网 (.net.xml)",
  "dataMode": "在线感知"
}
```

后端会保存原始文件到 `backend/instance/uploads/:roadnetId/`，从 `roadnetFile` 生成 `RoadnetAsset`，并存入 SQLite 的 `roadnet_assets`。若旧客户端仍提交 `asset`，后端会按兼容路径直接入库。

## Get Scene

`GET /api/scenes/:id`

Response:

```json
{
  "ok": true,
  "scene": {}
}
```

场景不存在时返回 `404`：

```json
{
  "ok": false,
  "error": "场景不存在。"
}
```

## Update Scene

`PATCH /api/scenes/:id`

Request:

```json
{
  "scene": {
    "name": "路口场景 A",
    "dataMode": "离线数据"
  }
}
```

可修改字段：`name`、`roadnetId`、`roadnetFormat`、`roadnetFmt`、`roadnetSourceType`、`roadnetFileName`、`dataMode`、`sceneType`、`description`、`status`、`tags`、`devices`、`dataSources`、`spatialBindings`、`semanticObjects`。

注意：当前实现使用合并后的场景整体重写，传入 `devices`、`dataSources` 或 `spatialBindings` 时会以提交内容为准。

## Delete Scene

`DELETE /api/scenes/:id`

Response:

```json
{
  "ok": true
}
```

删除规则：

- 删除 `scenes` 记录。
- 级联删除该场景下设备。
- 删除该场景关联的 `sensor_tasks`、`control_tasks`。
- 若路网资产没有被其他场景引用，删除 `roadnet_assets` 与上传文件目录。

## Add Device

`POST /api/scenes/:id/devices`

Request:

```json
{
  "device": {
    "type": "无人机",
    "name": "感知无人机 DJI",
    "vendor": "DJI",
    "proto": "MAVLink",
    "endpoint": "192.168.11.36",
    "dataConfig": "目的地：融合感知区 · 高度：90m",
    "status": "待连接",
    "capabilities": ["drone_stream", "camera_stream"],
    "role": "低空补盲感知"
  }
}
```

Response:

```json
{
  "ok": true,
  "device": {
    "id": "192-168-11-36",
    "type": "无人机",
    "name": "感知无人机 DJI",
    "vendor": "DJI",
    "proto": "MAVLink",
    "endpoint": "192.168.11.36",
    "status": "待连接",
    "capabilities": ["drone_stream", "camera_stream"]
  }
}
```

设备 `id` 生成优先级：`device.id` -> `endpoint` -> `name` -> `device`，冲突时追加序号。

## Update Device

`PATCH /api/scenes/:id/devices/:deviceId`

Request:

```json
{
  "device": {
    "status": "已连接",
    "dataConfig": "目的地：融合感知区 · 高度：120m"
  }
}
```

Response:

```json
{
  "ok": true,
  "device": {}
}
```

## Delete Device

`DELETE /api/scenes/:id/devices/:deviceId`

Response:

```json
{
  "ok": true
}
```

当前 v1 不阻止删除已被任务绑定的设备。前端应在删除前提示影响；后续后端可增加引用检查。

## Check Device

`POST /api/devices/check`

兼容路径：`POST /api/monitor/devices/check`

该兼容接口只做一次 endpoint 探测，不修改场景设备。

Request:

```json
{
  "endpoint": "rtsp://10.0.0.12/live/main",
  "proto": "RTSP"
}
```

Response success:

```json
{
  "ok": true,
  "status": "已连接",
  "message": "设备连接成功。",
  "detail": {
    "host": "10.0.0.12",
    "port": 554
  }
}
```

Response failure:

```json
{
  "ok": false,
  "status": "异常",
  "message": "设备连接失败。",
  "detail": {
    "host": "10.0.0.12",
    "port": 554,
    "error": "timed out"
  }
}
```

连接检查当前只做 TCP 探测，不验证 RTSP/GB28181/NTCIP 业务协议握手。

### Normalize Device Draft

`POST /api/adapter/devices/normalize`

该接口用于新增场景弹窗或设备编辑器里的未保存设备草稿。Adapter 统一清洗设备字段，并按 `type/proto/dataConfig/name` 推断 `capabilities`；前端只展示返回结果，不自行维护能力推断规则。

Response:

```json
{
  "ok": true,
  "device": {
    "name": "东进口摄像头",
    "status": "待连接",
    "capabilities": ["camera_stream"]
  }
}
```

### Check Device Draft

`POST /api/adapter/devices/check`

该接口用于新增场景弹窗里的未保存设备草稿。Adapter 会先执行同一套设备规范化，再检查草稿 endpoint，并返回带 `status` 和 `capabilities` 的 `device`；因为设备尚未保存，不写入场景表。

Request:

```json
{
  "device": {
    "type": "路侧摄像头",
    "name": "东进口摄像头",
    "proto": "RTSP",
    "endpoint": "rtsp://10.0.0.12/live/main"
  }
}
```

Response:

```json
{
  "ok": true,
  "device": {
    "name": "东进口摄像头",
    "status": "已连接"
  },
  "check": {
    "ok": true,
    "status": "已连接",
    "message": "设备连接成功。"
  }
}
```

### Check Scene Device

`POST /api/adapter/scenes/:id/devices/:deviceId/check`

兼容路径：`POST /api/scenes/:id/devices/:deviceId/check`

该接口由 Adapter 读取场景内设备 endpoint，执行 TCP 探测，并把 `Device.status` 持久化为 `已连接`、`异常` 或 `待连接`。

Response:

```json
{
  "ok": true,
  "device": {
    "id": "north-camera",
    "status": "已连接"
  },
  "check": {
    "ok": true,
    "status": "已连接",
    "message": "设备连接成功。",
    "detail": {
      "host": "10.0.0.12",
      "port": 554
    }
  }
}
```

## Scene Context

`GET /api/adapter/scenes/:id/context`

`SceneContext` 是 Adapter 对外最重要的对象，Sensor 和 Controller 后续都应该消费它，而不是直接猜场景里的设备或路网。

Response:

```json
{
  "ok": true,
  "context": {
    "scene": {},
    "roadnetAsset": {},
    "devices": [],
    "dataSources": [],
    "spatialBindings": [],
    "semanticObjects": {},
    "readiness": {
      "roadnetReady": true,
      "deviceReady": true,
      "dataReady": true,
      "bindingReady": false,
      "sensorReady": true,
      "controllerReady": true,
      "issues": [
        {
          "key": "binding",
          "level": "warning",
          "message": "场景空间绑定未配置。"
        }
      ]
    }
  }
}
```

## Adapter Readiness

`GET /api/adapter/scenes/:id/readiness`

Response:

```json
{
  "ok": true,
  "readiness": {
    "roadnetReady": true,
    "deviceReady": true,
    "dataReady": true,
    "bindingReady": false,
    "sensorReady": true,
    "controllerReady": false,
    "issues": [
      {
        "key": "binding",
        "level": "warning",
        "message": "场景空间绑定未配置。"
      },
      {
        "key": "controller",
        "level": "warning",
        "message": "控制设备能力未配置。"
      }
    ]
  }
}
```

v1 readiness 是静态检查：只判断场景配置是否足以支撑感知/控制任务，不启动算法、不执行控制。

## Data Sources

数据源是 `Scene.dataSources`，不是独立模块。

### Add Data Source

`POST /api/adapter/scenes/:id/data-sources`

Request:

```json
{
  "dataSource": {
    "name": "场景结果数据",
    "sourceType": "offline",
    "endpoint": "/data/sumo/result",
    "config": {
      "format": "tripinfo + fcd",
      "timeRange": "07:30-08:30"
    }
  }
}
```

Response:

```json
{
  "ok": true,
  "dataSource": {
    "id": "scene-result-data",
    "sceneId": 3,
    "name": "场景结果数据",
    "sourceType": "offline",
    "endpoint": "/data/sumo/result",
    "status": "ready",
    "config": {}
  }
}
```

`DataSource.status` 由 Adapter 后端归一化：有 `endpoint` 时为 `ready`，缺少 `endpoint` 时为 `pending`；只有后端或设备适配器应写入 `error` / `disabled` 等异常状态。前端不应手工选择接入状态。

### Update / Delete Data Source

- `PATCH /api/adapter/scenes/:id/data-sources/:sourceId`
- `DELETE /api/adapter/scenes/:id/data-sources/:sourceId`

## Spatial Bindings

空间绑定是 Adapter 把场景属性挂到路网坐标的桥。没有空间绑定时，感知对象、公交站点、信号机和路网之间容易出现位置关系不合理。

### Binding Candidates

`GET /api/adapter/scenes/:id/binding-candidates`

Adapter 从场景设备、数据源、语义对象和路网资产中生成可绑定候选。候选项保留 `type/id/label/detail/source` 供界面展示，同时返回 `bindingDraft`，前端选中候选时直接合并到 `SpatialBinding` 草稿，不自行维护类型映射规则。

Response:

```json
{
  "ok": true,
  "candidates": {
    "sceneId": 3,
    "targets": [
      {
        "type": "device",
        "id": "north-camera",
        "label": "北进口摄像头",
        "detail": "rtsp://10.0.0.12/live/main",
        "source": "scene.devices",
        "bindingDraft": {
          "targetType": "device",
          "targetId": "north-camera",
          "label": "北进口摄像头"
        }
      }
    ],
    "roadnetElements": [
      {
        "type": "lane",
        "id": "lane-1",
        "label": "lane-1",
        "detail": "center_line",
        "source": "roadnet.laneLines",
        "bindingDraft": {
          "roadnetElementType": "lane",
          "roadnetElementId": "lane-1"
        }
      }
    ]
  }
}
```

### Add Spatial Binding

`POST /api/adapter/scenes/:id/spatial-bindings`

Request:

```json
{
  "spatialBinding": {
    "targetType": "device",
    "targetId": "192-168-11-28",
    "roadnetElementType": "junction",
    "roadnetElementId": "junction-9",
    "label": "雷视融合9-1覆盖区",
    "position": {
      "x": 522,
      "y": 318
    },
    "coverageArea": {
      "type": "polygon",
      "points": [[480, 280], [610, 282], [630, 380], [470, 372]]
    },
    "transform": {}
  }
}
```

Response:

```json
{
  "ok": true,
  "spatialBinding": {
    "id": "雷视融合9-1覆盖区",
    "sceneId": 3,
    "targetType": "device",
    "targetId": "192-168-11-28",
    "roadnetElementType": "junction",
    "roadnetElementId": "junction-9",
    "label": "雷视融合9-1覆盖区",
    "position": {},
    "coverageArea": {},
    "transform": {}
  }
}
```

### Update / Delete Spatial Binding

- `PATCH /api/adapter/scenes/:id/spatial-bindings/:bindingId`
- `DELETE /api/adapter/scenes/:id/spatial-bindings/:bindingId`

## Roadnet Import Field Contract

### GeoJSON

根对象必须是 `FeatureCollection`。

| 几何类型 | 平台解释 |
| --- | --- |
| `LineString` / `MultiLineString` | 车道线、边界线、中心线 |
| `Polygon` / `MultiPolygon` | 车道面、路口面、触发区 |
| `Point` / `MultiPoint` | 关注点 |

推荐属性：

| 字段 | 说明 |
| --- | --- |
| `lane_id` / `laneId` | 车道 ID |
| `kind` / `type` / `role` | `center_line`、`boundary_left`、`boundary_right`、`lane_area`、`trigger` |
| `name` / `label` | 展示名称 |
| `center` | 触发区中心点，可省略 |

### SUMO `.net.xml`

读取规则：

- 根节点必须是 `net`。
- 读取 `edge/lane` 的 `id`、`index`、`width`、`shape`。
- 根据 lane centerline 和 width 生成车道面与边界线。
- 读取 `junction` 的 `shape` 作为路口区域与触发区。
- 忽略 `crossing`、`walkingarea`，保留可渲染 internal lane。

### OpenNet JSON

支持字段：

| 字段 | 说明 |
| --- | --- |
| `lanes[]` / `laneList[]` / `laneInfos[]` | 车道列表 |
| `lane.id` / `lane_id` / `laneId` | 车道 ID |
| `centerLine` / `center_line` / `geometry` / `shape` | 车道中心线 |
| `leftBoundary` / `rightBoundary` | 左右边界 |
| `polygon` / `laneArea` / `area` | 车道面 |
| `triggerAreas` / `junctions` / `conflictAreas` | 触发区 |
| `focusPoints` / `hotspots` / `intersections` | 关注点 |

坐标支持 `[x, y]`、`{x, y}`、`{lng, lat}`、`{longitude, latitude}`。

## SUMO Package Import

SUMO 包接入是 Adapter 支持的一种场景文件格式，不是预设场景或专题页面。平台接收目录或 zip，扫描 `.sumocfg`、`.net.xml`、`.rou.xml`、`.add.xml` 和结果表，自动生成 `SceneContext`。导入成功后前端按普通场景展示路网、设备、数据源、空间绑定和 TraCI 接口；结果表作为内部数据源保留，供后续 Sensor / Controller 消费。

### Inspect SUMO Package

`POST /api/adapter/sumo-packages/inspect`

JSON request:

```json
{
  "packagePath": "D:/Research/LocalCode1/03_v2_v2基线与单车综合控制交付包(1)/03_v2_v2基线与单车综合控制交付包"
}
```

Multipart request:

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `packageZip` | file | 是 | SUMO 包 zip |

Response:

```json
{
  "ok": true,
  "manifest": {
    "packageId": "03-v2-v2",
    "name": "03 v2 v2基线与单车综合控制交付包",
    "scenarioCount": 2,
    "primaryScenarioId": "03-v2-single-bus-integrated-control",
    "roadnetStats": {
      "edgeCount": 911,
      "laneCount": 1830,
      "junctionCount": 311,
      "trafficLightCount": 26
    },
    "routeStats": {
      "vehicleCount": 20,
      "routeCount": 1
    },
    "additionalStats": {
      "busStopCount": 4,
      "detectorCount": 3
    },
    "resultTables": []
  }
}
```

### Import SUMO Package

`POST /api/adapter/sumo-packages/import`

JSON request:

```json
{
  "packagePath": "/data/ClawTLC/sumo-packages/bus-priority-v2",
  "scene": {
    "name": "公交优先场景"
  }
}
```

Response:

```json
{
  "ok": true,
  "scene": {
    "id": 6,
    "name": "公交优先场景",
    "roadnetFormat": "sumo",
    "roadnetFmt": "场景文件路网",
    "dataMode": "离线场景数据"
  },
  "manifest": {},
  "workspace": {}
}
```

导入后 Adapter 写入：

| 字段 | 内容 |
| --- | --- |
| `RoadnetAsset` | 从 `.net.xml` 生成的可视化路网 |
| `Scene.devices` | `TraCI 场景接口`，能力包含 `data_replay`、`vehicle_probe`、`signal_control` |
| `Scene.dataSources` | 场景文件和隐藏的场景结果数据 |
| `Scene.spatialBindings` | 公交站、检测器、信号机与 lane/junction 的绑定 |
| `Scene.semanticObjects.sumo` | manifest、主配置、结果索引、TraCI 契约 |

### SUMO Context For Sensor / Controller

`GET /api/adapter/scenes/:id/sumo/context`

```json
{
  "ok": true,
  "context": {
    "scene": {},
    "roadnetAsset": {},
    "sumo": {
      "manifest": {},
      "primaryScenario": {},
      "resultTables": [],
      "resultSummary": {},
      "traciContract": {
        "status": "not_connected",
        "sumocfgPath": "/data/ClawTLC/.../03_v2_single_bus_integrated_control.sumocfg",
        "commandSpec": {
          "program": "sumo",
          "args": ["-c", "...sumocfg"],
          "cwd": "/data/ClawTLC/..."
        },
        "supportedOperations": [
          "simulationStep",
          "vehicle.getIDList",
          "vehicle.slowDown",
          "trafficlight.setPhaseDuration"
        ]
      }
    }
  }
}
```

`status: not_connected` 表示本轮只定义 TraCI 契约；真实 runner 后续由 Sensor / Controller 接入，不在 Adapter 中伪造运行成功。

### Scene Result Data

`GET /api/adapter/scenes/:id/sumo/results`

```json
{
  "ok": true,
  "results": {
    "summary": {
      "tableCount": 61,
      "baseline_sum": "2868.00",
      "control_sum": "2380.00",
      "official_efficiency": "17.02%",
      "pairRows": 19,
      "actionRows": 40,
      "signalPriorityRows": 20
    },
    "tables": [
      {
        "name": "action_log",
        "path": "05_关键结果表/action_log.csv",
        "type": "csv",
        "rows": 40,
        "columns": ["run_id", "scenario_id", "action_id"],
        "preview": []
      }
    ]
  }
}
```

## Adapter State Rules

| 动作 | 前置条件 | 后置状态 |
| --- | --- | --- |
| 新增场景 | 路网格式合法 | `Scene` 写入，路网资产可被前端加载 |
| 新增设备 | 场景存在 | `Device.status` 默认为提交值或 `待连接` |
| 检查设备 | `endpoint` 非空 | Adapter 返回 `已连接` 或 `异常`，并写回 `Device.status`；兼容通用检查接口不落库 |
| 删除场景 | 场景存在 | 场景、设备、任务、孤立路网资产被清理 |

## Planned Adapter Extensions

### Roadnet Asset Import

`POST /api/adapter/roadnets/import`

用于只导入路网，不立即创建场景。

Planned response:

```json
{
  "ok": true,
  "roadnet": {
    "roadnetId": "roadnet-001",
    "format": "geojson",
    "asset": {}
  }
}
```

### Roadnet Convert

`POST /api/adapter/roadnets/convert`

已实现。用于后端转换 GeoJSON/SUMO/OpenNet，返回可渲染的 `RoadnetAsset`，不创建场景、不持久化上传文件。前端本地解析只保留为 local/offline 模式兜底。

### Data Source CRUD

Planned paths only if we later split the API surface again:

- `POST /api/adapter/scenes/:id/data-sources`
- `PATCH /api/adapter/scenes/:id/data-sources/:sourceId`
- `DELETE /api/adapter/scenes/:id/data-sources/:sourceId`
