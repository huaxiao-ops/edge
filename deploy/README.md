# Sidecar Deployment

This deployment is intentionally side-by-side with the current `5000/5001` services.

Ports:

- Backend API: `5010` (internal API, served by waitress)
- Frontend app: `5011` (static files plus same-origin proxy for `/api`, `/media`, `/perception`, `/results`, `/roadnets`)

One-shot deploy on `183`:

```bash
export TMPDIR=/data/tmp
cd /data/ClawTLC/clawtlc-platform
deploy/deploy-183.sh
```

Manual start:

```bash
nohup deploy/run-backend.sh > backend/instance/backend-5010.log 2>&1 &
nohup deploy/run-frontend.sh > backend/instance/frontend-5011.log 2>&1 &
```

Node.js 22 for frontend builds is installed on `183` under `/home/nvidia/.local/share/nodejs`, with shims in `/home/nvidia/.local/bin`.

```bash
export PATH=/home/nvidia/.local/bin:$PATH
cd /data/ClawTLC/clawtlc-platform/frontend
npm ci
VITE_MONITOR_API_BASE=same-origin npm run build
```
