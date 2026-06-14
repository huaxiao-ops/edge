# Sidecar Deployment

This deployment is intentionally side-by-side with the current `5000/5001` services.

Ports:

- Backend API: `5010`
- Frontend static site: `5011`

Commands on `183`:

```bash
export TMPDIR=/data/tmp
cd /data/ClawTLC/clawtlc-platform
nohup deploy/run-backend.sh > backend/instance/backend-5010.log 2>&1 &
nohup deploy/run-frontend.sh > backend/instance/frontend-5011.log 2>&1 &
```

The `183` host currently has no usable Node/NPM in PATH, so build `frontend/dist` locally and upload it with the repo.
