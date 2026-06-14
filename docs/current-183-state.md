# 183 Current Deployment State

Checked before creating `clawtlc-platform`.

- Host: `183` / `nvidia-desktop`
- Existing frontend: `0.0.0.0:5001`
- Existing frontend command: `python3 -m http.server 5001 --bind 0.0.0.0 --directory /data/ClawTLC/monitor-vue-min/dist`
- Existing frontend commit: `fbd63d2 feat: unify showcase perception result views`
- Existing backend: `0.0.0.0:5000`
- Existing backend container: `traffic-governance-web`
- Existing backend source: `/data/ClawTLC/temporal-graph-governance/traffic_scene_validator`
- Existing backend is compose-managed and has uncommitted local changes.
- Root partition `/` is full; `/data` has sufficient space. Use `TMPDIR=/data/tmp` for remote commands.

New platform sidecar ports:

- Backend API: `5010`
- Frontend static site: `5011`

Do not stop or overwrite the existing `5000/5001` services during sidecar validation.
