# ClawTLC Platform

边缘交通节点车路协同控制平台的新工程化主线。

## Structure

- `frontend/`: Vite + Vue 3 + Pinia 前端。
- `backend/`: Flask typed API + SQLite v1 后端。
- `shared/contracts/`: 前后端共享接口语义与示例。
- `deploy/`: 旁路部署脚本与运行说明。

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
