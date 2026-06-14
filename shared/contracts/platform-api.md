# ClawTLC Platform API Contract v1

## Core Objects

- `Scene`: scene metadata, roadnet reference, data mode, devices, data sources.
- `Device`: scene-bound device with endpoint, protocol, status, capabilities.
- `DataSource`: online/offline data source bound to a scene.
- `SensorTask`: perception task bound to scene, devices, algorithm and parameters.
- `AlgorithmSpec`: registered algorithm capability; implementation may be `not_connected`.
- `PerceptionResultFrame`: result frame with `media.cameraUrl`, `media.bevUrl`, `layers`, `summary`.

## Adapter API

- `GET /api/scenes`
- `POST /api/scenes`
- `GET /api/scenes/:id`
- `PATCH /api/scenes/:id`
- `DELETE /api/scenes/:id`
- `POST /api/scenes/:id/devices`
- `PATCH /api/scenes/:id/devices/:deviceId`
- `DELETE /api/scenes/:id/devices/:deviceId`
- `POST /api/devices/check`

## Sensor API

- `GET /api/sensor/tasks`
- `POST /api/sensor/tasks`
- `PATCH /api/sensor/tasks/:id`
- `DELETE /api/sensor/tasks/:id`
- `POST /api/sensor/tasks/:id/start`
- `POST /api/sensor/tasks/:id/stop`
- `GET /api/sensor/tasks/:id/results?since=&limit=`

## Computer API

- `GET /api/algorithms`
- `POST /api/algorithms/:key/infer`

`infer` returns HTTP `501` with `算法服务未接入。` for algorithms whose implementation is not connected.

## Frontend Compatibility

The v1 backend also exposes:

- `/api/monitor/workspace`
- `/api/monitor/workspace/bootstrap`
- `/api/monitor/workspace/scenes`
- `/api/monitor/workspace/tasks`
- `/api/perception/*`

These compatibility routes return the same envelope shape used by the migrated Vue frontend.
