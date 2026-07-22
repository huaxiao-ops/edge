"""Distributed scene execution coordination.

The API only creates execution requests.  A scheduler assigns a request to a
runner slot, and the runner owns the TraCI process for the lifetime of a
cycle.  PostgreSQL is the durable scheduling authority while Redis leases
prevent two runners from owning the same scene at once.
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional


ACTIVE_STATUSES = {"queued", "starting", "running", "cycle-transition", "stopping"}


def now_ms() -> int:
    return int(time.time() * 1000)


def scene_token_cost(speed_rate: float) -> float:
    if speed_rate <= 1.0:
        return 0.5
    if speed_rate >= 3.0:
        return 2.0
    return 1.0


@dataclass(frozen=True)
class SceneExecution:
    execution_id: str
    scene_id: int
    status: str
    requested_at: int
    updated_at: int
    speed_rate: float
    token_cost: float
    owner_id: str = ""
    runner_slot: Optional[int] = None
    execution_epoch: int = 0
    run_id: str = ""
    message: str = ""
    first_frame_persisted_at: Optional[int] = None
    last_persisted_sequence: int = 0

    @classmethod
    def from_row(cls, row: Any) -> "SceneExecution":
        return cls(
            execution_id=str(row["execution_id"]),
            scene_id=int(row["scene_id"]),
            status=str(row["status"]),
            requested_at=int(row["requested_at"]),
            updated_at=int(row["updated_at"]),
            speed_rate=float(row["speed_rate"] or 2.0),
            token_cost=float(row["token_cost"] or 1),
            owner_id=str(row["owner_id"] or ""),
            runner_slot=int(row["runner_slot"]) if row["runner_slot"] is not None else None,
            execution_epoch=int(row["execution_epoch"] or 0),
            run_id=str(row["run_id"] or ""),
            message=str(row["message"] or ""),
            first_frame_persisted_at=int(row["first_frame_persisted_at"]) if row["first_frame_persisted_at"] is not None else None,
            last_persisted_sequence=int(row["last_persisted_sequence"] or 0),
        )

    def as_dict(self, queue_position: Optional[int] = None) -> Dict[str, Any]:
        return {
            "executionId": self.execution_id,
            "sceneId": self.scene_id,
            "status": self.status,
            "requestedAt": self.requested_at,
            "updatedAt": self.updated_at,
            "speedRate": self.speed_rate,
            "tokenCost": self.token_cost,
            "ownerId": self.owner_id,
            "runnerSlot": self.runner_slot,
            "executionEpoch": self.execution_epoch,
            "runId": self.run_id,
            "message": self.message,
            "firstFramePersisted": self.first_frame_persisted_at is not None,
            "firstFramePersistedAt": self.first_frame_persisted_at,
            "lastPersistedSequence": self.last_persisted_sequence,
            "queuePosition": queue_position,
        }


class SceneExecutionRepository:
    def __init__(self, connect: Any) -> None:
        self.connect = connect

    def request(self, scene_id: int, speed_rate: float = 2.0) -> SceneExecution:
        existing = self.active_for_scene(scene_id)
        if existing:
            return existing
        now = now_ms()
        execution = SceneExecution(
            execution_id="scene-exec-%s" % uuid.uuid4().hex,
            scene_id=int(scene_id),
            status="queued",
            requested_at=now,
            updated_at=now,
            speed_rate=float(speed_rate),
            token_cost=scene_token_cost(float(speed_rate)),
            message="等待仿真资源。",
        )
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO scene_execution_sessions(
                    execution_id, scene_id, status, requested_at, updated_at, speed_rate, token_cost,
                    owner_id, runner_slot, execution_epoch, run_id, message, first_frame_persisted_at,
                    last_persisted_sequence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '', NULL, 0, '', ?, NULL, 0)
                """,
                (
                    execution.execution_id,
                    execution.scene_id,
                    execution.status,
                    execution.requested_at,
                    execution.updated_at,
                    execution.speed_rate,
                    execution.token_cost,
                    execution.message,
                ),
            )
        return execution

    def active_for_scene(self, scene_id: int) -> Optional[SceneExecution]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM scene_execution_sessions
                WHERE scene_id = ? AND status IN ('queued', 'starting', 'running', 'cycle-transition', 'stopping')
                ORDER BY requested_at DESC LIMIT 1
                """,
                (int(scene_id),),
            ).fetchone()
        return SceneExecution.from_row(row) if row else None

    def get(self, execution_id: str) -> Optional[SceneExecution]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM scene_execution_sessions WHERE execution_id = ?", (execution_id,)).fetchone()
        return SceneExecution.from_row(row) if row else None

    def queued(self) -> list[SceneExecution]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM scene_execution_sessions WHERE status = 'queued' ORDER BY requested_at, execution_id").fetchall()
        return [SceneExecution.from_row(row) for row in rows]

    def for_runner(self, runner_slot: int) -> list[SceneExecution]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM scene_execution_sessions
                WHERE runner_slot = ? AND status IN ('starting', 'running', 'cycle-transition')
                ORDER BY requested_at
                """,
                (int(runner_slot),),
            ).fetchall()
        return [SceneExecution.from_row(row) for row in rows]

    def active(self) -> list[SceneExecution]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scene_execution_sessions WHERE status IN ('starting', 'running', 'cycle-transition', 'stopping')"
            ).fetchall()
        return [SceneExecution.from_row(row) for row in rows]

    def assign(self, execution_id: str, owner_id: str, runner_slot: int, run_id: str) -> Optional[SceneExecution]:
        now = now_ms()
        with self.connect() as conn:
            result = conn.execute(
                """
                UPDATE scene_execution_sessions
                SET status = 'starting', owner_id = ?, runner_slot = ?, run_id = ?,
                    execution_epoch = execution_epoch + 1, updated_at = ?, message = '正在启动 SUMO 感知流。'
                WHERE execution_id = ? AND status = 'queued'
                """,
                (owner_id, int(runner_slot), run_id, now, execution_id),
            )
        return self.get(execution_id) if result.rowcount else None

    def update(self, execution_id: str, status: str, *, message: str = "", run_id: Optional[str] = None,
               owner_id: Optional[str] = None, first_frame_persisted: bool = False,
               last_persisted_sequence: Optional[int] = None) -> Optional[SceneExecution]:
        fields = ["status = ?", "updated_at = ?", "message = ?"]
        values: list[Any] = [status, now_ms(), message]
        if run_id is not None:
            fields.append("run_id = ?")
            values.append(run_id)
        if owner_id is not None:
            fields.append("owner_id = ?")
            values.append(owner_id)
        if first_frame_persisted:
            fields.append("first_frame_persisted_at = COALESCE(first_frame_persisted_at, ?)")
            values.append(now_ms())
        if last_persisted_sequence is not None:
            fields.append("last_persisted_sequence = CASE WHEN last_persisted_sequence > ? THEN last_persisted_sequence ELSE ? END")
            values.append(int(last_persisted_sequence))
            values.append(int(last_persisted_sequence))
        values.append(execution_id)
        with self.connect() as conn:
            conn.execute("UPDATE scene_execution_sessions SET %s WHERE execution_id = ?" % ", ".join(fields), tuple(values))
        return self.get(execution_id)

    def requeue(self, execution_id: str, message: str) -> Optional[SceneExecution]:
        """Release a dead runner slot; the next assignment gets a new epoch."""
        now = now_ms()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE scene_execution_sessions
                SET status = 'queued', updated_at = ?, owner_id = '', runner_slot = NULL,
                    run_id = '', message = ?, first_frame_persisted_at = NULL,
                    last_persisted_sequence = 0
                WHERE execution_id = ? AND status IN ('starting', 'running', 'cycle-transition', 'stopping')
                """,
                (now, message, execution_id),
            )
        return self.get(execution_id)

    def stop_scene(self, scene_id: int, message: str = "已停止。") -> Optional[SceneExecution]:
        execution = self.active_for_scene(scene_id)
        if not execution:
            return None
        return self.update(execution.execution_id, "stopped", message=message)

    def queue_position(self, execution: SceneExecution) -> Optional[int]:
        if execution.status != "queued":
            return None
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM scene_execution_sessions WHERE status = 'queued' AND requested_at < ?",
                (execution.requested_at,),
            ).fetchone()
        return int(row["count"] or 0) + 1


class SceneScheduler:
    """Small leader-elected FIFO scheduler used by the scheduler process."""

    def __init__(self, repository: SceneExecutionRepository, bus: Any, *, owner_id: str = "", capacity_tokens: int = 4,
                 runner_count: int = 4) -> None:
        self.repository = repository
        self.bus = bus
        self.owner_id = owner_id or "%s-%s" % (socket.gethostname(), os.getpid())
        self.capacity_tokens = max(1, int(capacity_tokens))
        self.runner_count = max(1, int(runner_count))
        self._next_slot = 0
        self._lock = threading.RLock()

    def tick(self) -> list[SceneExecution]:
        if not self.bus.acquire_scheduler_lease(self.owner_id):
            return []
        assigned: list[SceneExecution] = []
        with self._lock:
            self._requeue_stale_executions()
            active = self.repository.active()
            used = sum(item.token_cost for item in active)
            used_slots = {item.runner_slot for item in active if item.runner_slot is not None}
            for execution in self.repository.queued():
                if used + execution.token_cost > self.capacity_tokens:
                    break
                available_slots = [
                    (self._next_slot + offset) % self.runner_count
                    for offset in range(self.runner_count)
                    if (self._next_slot + offset) % self.runner_count not in used_slots
                ]
                if not available_slots:
                    break
                slot = available_slots[0]
                self._next_slot = (slot + 1) % self.runner_count
                run_id = "sumo-scene-%s-%s" % (execution.scene_id, now_ms())
                claimed = self.repository.assign(execution.execution_id, self.owner_id, slot, run_id)
                if claimed:
                    used += claimed.token_cost
                    used_slots.add(slot)
                    self.bus.publish_execution(claimed.as_dict())
                    assigned.append(claimed)
        return assigned

    def _requeue_stale_executions(self) -> None:
        now = now_ms()
        for execution in self.repository.active():
            liveness = self.bus.latest_liveness(execution.scene_id)
            same_run = str(liveness.get("runId") or "") == str(execution.run_id or "")
            frame_at = int(liveness.get("frameTimestamp") or 0)
            fresh = same_run and frame_at and now - frame_at <= 35_000
            starting = execution.status == "starting" and now - execution.updated_at <= 35_000
            if fresh or starting:
                continue
            self.repository.requeue(execution.execution_id, "场景 runner 心跳超时，已重新排队。")
