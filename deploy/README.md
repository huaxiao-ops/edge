# Sidecar Deployment

## Redis realtime plane

Redis is an optional realtime transport. PostgreSQL remains the authoritative
business and audit store. Prepare the local-only Redis 7 container with:

```bash
bash deploy/redis-183.sh
```

The generated environment selects `hybrid` mode. A Redis outage automatically
falls back to the in-process bus; set `CLAWTLC_REALTIME_BUS=local` for an
explicit rollback without changing the database.

## PostgreSQL production storage

Prepare PostgreSQL and its pending application environment:

```bash
deploy/postgres-183.sh
```

Create the checksum-verified SQLite rollback archive before maintenance:

```bash
deploy/prepare-sqlite-archive-183.sh
```

Run the maintenance-window migration, switch, deployment, and task resume:

```bash
deploy/cutover-183-postgres.sh
```

After PostgreSQL acceptance, run the following only for an explicit production
rollback. It disables the PostgreSQL application environment, restores SQLite
write access, redeploys, and resumes the captured tasks:

```bash
deploy/rollback-183-sqlite.sh
```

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

Control runtime log writes are sampled and bounded by default. Override these
before deployment only when a different production retention profile is needed:

```bash
export CONTROL_LOG_SAMPLE_INTERVAL_S=5
export CONTROL_LOG_MAX_ROWS_PER_TICK=500
export CONTROL_LOG_MAX_ROWS_PER_RUN=100000
export CONTROL_LOG_RETENTION_DAYS=7
```

Command execution, feedback, signal supply and effect rows are retained in full;
high-frequency perception, candidate and monitoring rows use the sampling window.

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
