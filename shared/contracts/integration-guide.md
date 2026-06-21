# Feature Integration Guide

本文档说明新功能怎样接入 ClawTLC 平台。原则是：先落到平台对象，再接模块接口，最后由前端页面消费状态；不要把流程写成某个场景的专用页面。

## Recommended Integration Order

1. `Adapter`: 接入场景、路网、设备、数据源。
2. `Computer`: 登记算法能力和输入输出字段。
3. `Sensor`: 创建感知任务，绑定场景、设备、算法和参数。
4. `Controller`: 读取感知摘要，创建控制任务，生成可审计指令。
5. `Frontend`: 只按对象状态和结果字段展示，不写死场景名。

## Scene Integration

### Minimum Data

```json
{
  "name": "场景名称",
  "roadnetId": "roadnet-key",
  "roadnetFormat": "geojson",
  "roadnetFmt": "GeoJSON 路网",
  "roadnetSourceType": "imported",
  "roadnetFileName": "roadnet.geojson",
  "dataMode": "在线感知",
  "devices": []
}
```

### API Flow

1. 前端收集场景元数据和原始路网文件。
2. 调用 `POST /api/scenes`，使用 `multipart/form-data` 上传 `scene`、`roadnetFile`。
3. Adapter 后端保存原始文件，生成并持久化 `RoadnetAsset`。
4. 调用 `POST /api/scenes/:id/devices` 添加设备。
5. 调用 `POST /api/adapter/scenes/:id/devices/:deviceId/check`，由 Adapter 检查设备连接并写回设备状态。

### UI Expectation

- 场景列表展示所有场景。
- 选中场景后中央路网加载 `roadnetAssets[roadnetId]` 或后端 `/roadnets/:file`。
- 右侧设备栏展示设备类型、能力、endpoint、状态。

## Device Integration

### Device Capability Mapping

| 设备 | 推荐 capability |
| --- | --- |
| 路侧摄像头 | `camera_stream` |
| 雷达 | `radar_fusion` |
| 雷视融合设备 | `camera_stream` + `radar_fusion` |
| 无人机 | `drone_stream` + `camera_stream` |
| RSU | `rsu_v2x` |
| 信号机 | `signal_control` |
| MEC | `edge_compute` |
| 离线数据包 | `data_replay` |

### Device Status

| 状态 | 含义 | 可参与任务运行 |
| --- | --- | --- |
| `待连接` | 已配置但未检查 | 否 |
| `已连接` | 在线设备可达 | 是 |
| `已加载` | 离线资源或节点数据已可用 | 是 |
| `回放中` | 历史数据正在输出 | 是 |
| `在线` | 在线服务可用 | 是 |
| `异常` | 连接失败或数据不可用 | 否 |
| `待联动` | 控制设备已配置但未执行 | 视任务而定 |

## Algorithm Integration

### Registry First

先通过 `AlgorithmSpec` 描述算法：

```json
{
  "key": "custom-state-sensor",
  "name": "交通状态感知",
  "domain": "sense",
  "input": "路侧视频 + 雷达融合流",
  "output": "排队长度 + 速度 + 占有率",
  "metric": "MAE / 延迟",
  "status": "registered",
  "implementation": "not_connected"
}
```

当前 v1 算法注册表来自种子数据。后续实现 `POST /api/algorithms` 后，再由页面提交注册。

### Output Contract

感知算法输出统一转为 `PerceptionResultFrame`：

- 图像：`media.cameraUrl`
- BEV：`media.bevUrl`
- 对象：`layers[type=objects]`
- 轨迹：`layers[type=tracks]`
- 事件：`layers[type=events]`
- 摘要：`summary`

控制算法输出统一转为 `ControlCommand` + `ControlResultFrame`。

## Sensor Task Integration

### Create Task

```json
{
  "task": {
    "typeName": "事件感知",
    "algoName": "交通事件感知",
    "algoKey": "custom-event-detect",
    "sceneId": 5,
    "sceneName": "新建路口场景",
    "parameterSummary": "高灵敏阈值 · 采样 1s",
    "dataSummary": "路侧摄像头流 · 东进口摄像头",
    "binding": {
      "sceneId": 5,
      "deviceIds": ["rtsp-10-0-0-12-live-main"],
      "inputCapabilities": ["camera_stream"],
      "dataSource": "路侧摄像头流",
      "parameterPreset": "高灵敏阈值"
    }
  }
}
```

### Run Task

1. 前端按 `binding.sceneId` 找场景。
2. 找到 `binding.deviceIds` 对应设备。
3. 检查设备状态是否可运行。
4. 调用 `POST /api/sensor/tasks/:id/start`。
5. 每 1s 调用 `GET /api/sensor/tasks/:id/results?since=:cursor&limit=1`。
6. 页面用 `cameraUrl + bevUrl` 展示结果。

### Stop Task

调用 `POST /api/sensor/tasks/:id/stop`，并停止前端轮询。

## Controller Integration

当前可以通过工作区兼容接口保存控制任务；专用控制接口按 `controller-api.md` 实现。

### Link From Sensor

控制任务建议绑定上游感知任务：

```json
{
  "typeName": "绿灯延长",
  "algoKey": "signal-opt",
  "sceneId": 5,
  "binding": {
    "sceneId": 5,
    "upstreamSensorTaskId": 12,
    "signalDeviceId": "signal-10-0-0-6",
    "deviceIds": ["signal-10-0-0-6"],
    "inputCapabilities": ["signal_control"]
  }
}
```

### Command Rules

- 所有下发动作必须生成 `ControlCommand`。
- 指令要有 `status`、`issuedAt`、`ackAt`、`trace`。
- 失败、超时、拒绝都必须明确返回，不可只改前端状态。

## Frontend Integration

### API Clients

现有前端调用位置：

- `frontend/src/lib/workspaceApi.ts`: 工作区、场景、任务兼容接口。
- `frontend/src/lib/deviceApi.ts`: 设备连接检查。
- `frontend/src/lib/perceptionApi.ts`: 感知算法、运行、停止、结果轮询。
- `frontend/src/lib/localRoadnetImport.ts`: local/offline 模式兜底路网解析；远程导入以 Adapter 后端转换为准。
- `frontend/src/lib/sceneRuntime.ts`: 场景运行态、设备能力、任务可运行判断。

新增功能优先补 API client，再让页面调用 client，不要在组件里直接拼散落的 `fetch`。

### Asset URL

前端使用 `resolveMonitorAssetUrl()` 处理后端静态资源：

- `/perception/file.jpg` -> `${API_BASE}/perception/file.jpg`
- `/media/file.mp4` -> `${API_BASE}/media/file.mp4`
- `/roadnets/file.json` -> `${API_BASE}/roadnets/file.json`

## Error Handling

接口错误应按以下层级展示：

| 场景 | 后端返回 | 前端展示 |
| --- | --- | --- |
| 对象不存在 | `404` + `error` | 保持页面可用，提示重新选择 |
| 参数不合法 | `400` + `error` | 保留输入，让用户修改 |
| 算法未接入 | `501` + `error` | 显示“待接入”或“接口已预留” |
| 设备不可达 | `ok=false` + `status=异常` | 不允许运行相关任务 |
| 任务无结果 | `empty=true` | 显示可操作空态，不白屏 |

## Smoke Test Examples

```bash
curl http://127.0.0.1:5010/api/health
curl http://127.0.0.1:5010/api/scenes
curl http://127.0.0.1:5010/api/algorithms
curl http://127.0.0.1:5010/api/sensor/tasks
```

Create task:

```bash
curl -X POST http://127.0.0.1:5010/api/sensor/tasks \
  -H "Content-Type: application/json" \
  -d '{"task":{"typeName":"对象感知","algoName":"路侧视频感知","algoKey":"roadside-video-detect","sceneId":4,"sceneName":"路侧视频感知场景","binding":{"sceneId":4,"deviceIds":["rtsp://192.168.41.20/intersection/main"],"inputCapabilities":["camera_stream"]}}}'
```

Run and fetch:

```bash
curl -X POST http://127.0.0.1:5010/api/sensor/tasks/5/start
curl "http://127.0.0.1:5010/api/sensor/tasks/5/results?limit=1"
curl -X POST http://127.0.0.1:5010/api/sensor/tasks/5/stop
```
