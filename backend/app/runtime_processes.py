"""Process entry points for the distributed scene runtime.

The runner deliberately reuses the normal PlatformStore execution path.  This
keeps TraCI and plugin adapters in one owner process while the API is reduced
to scheduling and query duties.
"""
from __future__ import annotations

import os
import socket
import time
from typing import Any

from .scene_execution import SceneScheduler


class SchedulerProcess:
    def __init__(self, store: Any) -> None:
        self.store = store
        self.scheduler = SceneScheduler(
            store.scene_executions,
            store.realtime_bus,
            capacity_tokens=int(os.getenv("CLAWTLC_SCENE_CAPACITY_TOKENS", "4") or 4),
            runner_count=int(os.getenv("CLAWTLC_RUNNER_COUNT", "4") or 4),
        )

    def run_forever(self) -> None:
        while True:
            self.scheduler.tick()
            time.sleep(0.5)


class SceneRunnerProcess:
    def __init__(self, store: Any, runner_slot: int) -> None:
        self.store = store
        self.runner_slot = int(runner_slot)
        self._active_control_ids: set[int] = set()

    def run_forever(self) -> None:
        while True:
            for execution in self.store.scene_executions.for_runner(self.runner_slot):
                self._reconcile(execution)
            time.sleep(0.25)

    def _reconcile(self, execution: Any) -> None:
        scene = self.store.get_scene(execution.scene_id)
        if not scene:
            self.store.scene_executions.update(execution.execution_id, "failed", message="场景不存在。")
            return
        tasks = [
            task
            for task in self.store.list_sensor_tasks()
            if int(task.get("sceneId") or 0) == execution.scene_id
            and self.store._is_sumo_sensor_task(task, scene)
        ]
        enabled = [task for task in tasks if str(task.get("status") or "") in {"queued", "running"}]
        if not enabled:
            self.store.sumo_runtime.stop(execution.scene_id)
            self.store.scene_executions.update(execution.execution_id, "stopped", message="场景感知任务已全部停止。")
            self._stop_inactive_controls(execution.scene_id)
            return
        queued = [task for task in tasks if str(task.get("status") or "") == "queued"]
        for task in queued:
            try:
                self.store.start_sensor_task(int(task["id"]))
            except Exception as exc:
                self.store.scene_executions.update(execution.execution_id, "failed", message=str(exc))
                return
        active_stream = self.store._active_sumo_perception_stream(execution.scene_id)
        if active_stream:
            active_run_id = str(active_stream.get("runId") or execution.run_id)
            if execution.status != "running" or execution.run_id != active_run_id:
                self.store.scene_executions.update(
                    execution.execution_id,
                    "running",
                    message="SUMO 感知流运行中。",
                    run_id=active_run_id,
                )
            # A control runner may start only after the persister has marked the
            # stream's first frame durable.  Until then queued controls remain
            # queued instead of flashing a misleading "no fresh data" error.
            if not self.store._fresh_sumo_perception_stream(execution.scene_id):
                return
            control_tasks = self.store.list_control_tasks(execution.scene_id)
            for task in control_tasks:
                self.store.recover_cycle_waiting_control_task(task)
            for task in self.store.list_control_tasks(execution.scene_id):
                if str(task.get("status") or "") != "queued":
                    continue
                try:
                    self.store.start_control_task(int(task["id"]))
                    self._active_control_ids.add(int(task["id"]))
                except Exception as exc:
                    self.store.update_control_task(int(task["id"]), {"status": "ready"})
                    runtime = self.store.get_control_runtime(int(task["id"]))
                    runtime.update({"status": "ready", "error": str(exc), "runMessage": str(exc)})
                    self.store._save_runtime(runtime)
            self._stop_inactive_controls(execution.scene_id)

    def _stop_inactive_controls(self, scene_id: int) -> None:
        active_task_ids = {
            int(task.get("id") or 0)
            for task in self.store.list_control_tasks(scene_id)
            if str(task.get("status") or "") == "running"
        }
        for task_id in list(self._active_control_ids - active_task_ids):
            task = self.store.get_control_task(task_id)
            if task:
                runtime = self.store.get_control_runtime(task_id)
                self.store._stop_control_plugin(task, runtime)
            self._active_control_ids.discard(task_id)


class PersisterProcess:
    """Consumes one Redis shard and preserves per-scene write order.

    Only the latest frame per scene in a consumed batch is persisted.  This is
    deliberate: latest state, signal state and the first-frame checkpoint are
    high priority, while an overloaded PostgreSQL must never make the runner
    accumulate an unbounded queue of intermediate background-vehicle frames.
    """

    def __init__(self, store: Any, shard: int) -> None:
        self.store = store
        self.shard = int(shard)
        self.group = "clawtlc-persister-%s" % self.shard
        self.consumer = "%s-%s" % (socket.gethostname(), self.shard)

    def run_forever(self) -> None:
        while True:
            entries = self.store.realtime_bus.consume_persistence_frames(
                self.shard,
                self.group,
                self.consumer,
                count=32,
                block_ms=500,
            )
            if not entries:
                time.sleep(0.05)
                continue
            latest_by_scene: dict[int, tuple[str, dict[str, Any]]] = {}
            for message_id, frame in entries:
                latest_by_scene[int(frame.get("sceneId") or 0)] = (message_id, frame)
            try:
                for _, frame in latest_by_scene.values():
                    self.store._persist_live_sumo_frame(frame)
                self.store.realtime_bus.ack_persistence_frames(
                    self.shard,
                    self.group,
                    [message_id for message_id, _ in entries],
                )
            except Exception:
                # Leave the batch pending for the stable consumer to retry.
                time.sleep(0.25)


def run_role(store: Any, role: str, runner_slot: int = 0) -> None:
    if role == "scheduler":
        SchedulerProcess(store).run_forever()
        return
    if role == "scene-runner":
        SceneRunnerProcess(store, runner_slot).run_forever()
        return
    if role == "persister":
        PersisterProcess(store, runner_slot).run_forever()
        return
    raise ValueError("不支持的 runtime role：%s" % role)
