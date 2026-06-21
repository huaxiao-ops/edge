# ClawTLC Platform

边缘交通节点车路协同控制平台的新工程化主线。

## Structure

- `frontend/`: Vite + Vue 3 + Pinia 前端。
- `backend/`: Flask typed API + SQLite v1 后端。
- `shared/contracts/`: 前后端共享接口语义与示例。
- `deploy/`: 旁路部署脚本与运行说明。

## Interface Docs

- `shared/contracts/platform-api.md`: 平台对象、枚举、统一响应和端点总览。
- `shared/contracts/adapter-api.md`: 场景、路网、设备、数据源接入。
- `shared/contracts/sensor-api.md`: 感知任务、运行态、结果帧和双视图结果。
- `shared/contracts/controller-api.md`: 控制任务、控制指令、ACK 与预留接口。
- `shared/contracts/computer-api.md`: 算法库、推理入口和计算资源预留接口。
- `shared/contracts/integration-guide.md`: 新功能接入顺序和前后端调用建议。
- `docs/redbox-feature-checklist.md`: 红框功能与接口状态对照清单。

## Local Run

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m app --port 5010
```

```powershell
cd frontend
npm install
$env:VITE_MONITOR_API_BASE='http://127.0.0.1:5010'
npm run dev -- --host 127.0.0.1 --port 5011
```
## Backend Smoke

```powershell
cd backend
python -m compileall app tests
python tests\smoke_view_models.py
```

`smoke_view_models.py` uses a temporary SQLite instance and validates the Adapter, Sensor, Controller, and Computer page view models plus the Adapter/Sensor/Controller draft view models.

