from __future__ import annotations

from typing import Any, Dict

from app.algorithm_sdk import AlgorithmRunContext, ControlStreamAlgorithm


class ServiceOnlyControlPlugin(ControlStreamAlgorithm):
    """Example transformed algorithm that only consumes the stable SDK."""

    def healthcheck(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "message": "service-only fixture ready",
            "sdkApiVersion": self.sdk_api_version,
        }

    def on_start(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        return {
            "status": "running",
            "taskId": context.task.get("id"),
            "sceneCount": len(context.services.data.read("platform.scene/v1")),
        }

    def on_tick(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        store_blocked = False
        try:
            _ = context.platform_store
        except RuntimeError:
            store_blocked = True
        objects = list(context.services.data.read("perception.object-state/v1"))
        buses = list(context.services.targets.resolve("targetBuses"))
        metric = context.services.outputs.emit(
            "control.metric/v1",
            {
                "name": "observed-target-buses",
                "value": len(buses),
                "simTimeS": context.frame.get("simTimeS"),
            },
        )
        command = context.services.commands.submit(
            "vehicle.speed-guidance",
            {
                "sourceDecisionId": "fixture-speed-guidance",
                "vehicleId": buses[0].get("vehicleId") or buses[0].get("id"),
                "speedMps": 8.0,
                "durationS": 3.0,
            },
        )
        return {
            "taskId": context.task.get("id"),
            "status": "running",
            "storeBlocked": store_blocked,
            "objectCount": len(objects),
            "targetCount": len(buses),
            "metric": dict(metric),
            "command": dict(command),
        }


class DuckTypedPlugin:
    """Has the old method names but intentionally does not implement the SDK."""

    def healthcheck(self):
        return {"ok": True}

    def start(self, context):
        return {}

    def tick(self, context):
        return {}

    def stop(self, context):
        return {}

    def snapshot(self, context):
        return {}
