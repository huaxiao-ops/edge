from __future__ import annotations

import base64
import copy
import json
import os
import queue
import threading
import time
import uuid
import zlib
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


def _now_ms() -> int:
    return int(time.time() * 1000)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def is_newer_realtime_frame(candidate: Dict[str, Any], current: Dict[str, Any]) -> bool:
    """Return whether *candidate* may safely replace *current* for one scene.

    Redis Pub/Sub, the local fallback and an initial latest-frame read can race
    during a reconnect.  Treating their arrival order as simulation order lets
    an older frame redraw a map after a newer one.  A cycle has a new run id;
    within a run the sequence is authoritative, with the wall-clock timestamp
    as the fallback for legacy frames that do not carry a sequence.
    """
    if not current:
        return True
    if int(candidate.get("sceneId") or 0) != int(current.get("sceneId") or 0):
        return False

    candidate_epoch = int(candidate.get("executionEpoch") or 0)
    current_epoch = int(current.get("executionEpoch") or 0)
    if candidate_epoch and current_epoch and candidate_epoch != current_epoch:
        return candidate_epoch > current_epoch

    candidate_run = str(candidate.get("runId") or "")
    current_run = str(current.get("runId") or "")
    candidate_timestamp = int(candidate.get("timestamp") or candidate.get("emittedAt") or 0)
    current_timestamp = int(current.get("timestamp") or current.get("emittedAt") or 0)
    if candidate_run != current_run:
        return candidate_timestamp > current_timestamp

    candidate_sequence = int(candidate.get("sequence") or 0)
    current_sequence = int(current.get("sequence") or 0)
    if candidate_sequence != current_sequence:
        return candidate_sequence > current_sequence
    return candidate_timestamp > current_timestamp


def encode_stream_envelope(value: Dict[str, Any]) -> str:
    raw = _json(value).encode("utf-8")
    return base64.b64encode(zlib.compress(raw, level=3)).decode("ascii")


def decode_stream_envelope(value: str) -> Dict[str, Any]:
    return json.loads(zlib.decompress(base64.b64decode(value)).decode("utf-8"))


class RealtimeSubscription:
    def __init__(self, close_callback: Optional[Callable[[], None]] = None) -> None:
        self.queue: queue.Queue = queue.Queue(maxsize=1)
        self.closed = False
        self._close_callback = close_callback

    def put(self, item: Dict[str, Any]) -> None:
        if self.closed:
            return
        try:
            self.queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self.queue.put_nowait(copy.deepcopy(item))
        except queue.Full:
            pass

    def get(self, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        if self.closed:
            return None
        try:
            return self.queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self._close_callback:
            self._close_callback()


class LocalRealtimeBus:
    def __init__(self, epoch: str = "") -> None:
        self.transport_epoch = epoch or uuid.uuid4().hex
        self._lock = threading.RLock()
        self._frames: Dict[int, Dict[str, Any]] = {}
        self._control_ticks: Dict[int, Dict[str, Any]] = {}
        self._runtimes: Dict[str, Dict[str, Any]] = {}
        self._subscribers: Dict[int, List[RealtimeSubscription]] = {}
        self._commands: Dict[str, Dict[str, Any]] = {}
        self._acks: Dict[str, Dict[str, Any]] = {}
        self._leases: Dict[int, Dict[str, Any]] = {}

    def publish_frame(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        envelope = self._frame_envelope(frame)
        scene_id = int(envelope["sceneId"])
        with self._lock:
            self._frames[scene_id] = envelope
            subscribers = list(self._subscribers.get(scene_id) or [])
        payload = dict(envelope["payload"])
        payload["transportEpoch"] = envelope["transportEpoch"]
        for subscription in subscribers:
            subscription.put(payload)
        return envelope

    def publish_control_tick(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        envelope = self._frame_envelope(frame)
        with self._lock:
            self._control_ticks[int(envelope["sceneId"])] = envelope
        return envelope

    def latest_frame(self, scene_id: int) -> Dict[str, Any]:
        with self._lock:
            envelope = copy.deepcopy(self._frames.get(int(scene_id)) or {})
        if not envelope:
            return {}
        payload = dict(envelope.get("payload") or {})
        payload["transportEpoch"] = envelope.get("transportEpoch")
        return payload

    def latest_control_tick(self, scene_id: int) -> Dict[str, Any]:
        with self._lock:
            envelope = copy.deepcopy(self._control_ticks.get(int(scene_id)) or {})
        return dict(envelope.get("payload") or {}) if envelope else {}

    def publish_runtime(self, runtime: Dict[str, Any]) -> None:
        task_key = str(runtime.get("runtimeKey") or runtime.get("taskId") or "")
        if task_key:
            with self._lock:
                self._runtimes[task_key] = copy.deepcopy(runtime)

    def latest_runtime(self, task_id: Any) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._runtimes.get(str(task_id)) or {})

    def subscribe(self, scene_id: int) -> RealtimeSubscription:
        scene_id = int(scene_id)
        subscription = RealtimeSubscription()

        def close() -> None:
            with self._lock:
                values = self._subscribers.get(scene_id) or []
                if subscription in values:
                    values.remove(subscription)

        subscription._close_callback = close
        with self._lock:
            self._subscribers.setdefault(scene_id, []).append(subscription)
            latest = copy.deepcopy(self._frames.get(scene_id) or {})
        if latest:
            payload = dict(latest.get("payload") or {})
            payload["transportEpoch"] = latest.get("transportEpoch")
            subscription.put(payload)
        return subscription

    def submit_command(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        command_id = str(envelope.get("commandId") or "")
        if not command_id:
            raise ValueError("实时控制命令缺少 commandId。")
        with self._lock:
            existing = self._commands.get(command_id)
            if existing:
                return copy.deepcopy(existing)
            self._commands[command_id] = copy.deepcopy(envelope)
            if len(self._commands) > 100000:
                self._commands.pop(next(iter(self._commands)))
        return envelope

    def ack_command(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        command_id = str(envelope.get("commandId") or "")
        if command_id:
            with self._lock:
                self._acks[command_id] = copy.deepcopy(envelope)
                if len(self._acks) > 100000:
                    self._acks.pop(next(iter(self._acks)))
        return envelope

    def acquire_scene_lease(self, scene_id: int, owner_id: str, ttl_s: int = 10) -> bool:
        now = time.monotonic()
        with self._lock:
            current = self._leases.get(int(scene_id)) or {}
            if current and current.get("ownerId") != owner_id and float(current.get("expiresAt") or 0) > now:
                return False
            self._leases[int(scene_id)] = {"ownerId": owner_id, "expiresAt": now + max(1, ttl_s)}
        return True

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": "local",
                "transportEpoch": self.transport_epoch,
                "latestSceneCount": len(self._frames),
                "runtimeCount": len(self._runtimes),
                "commandCount": len(self._commands),
            }

    def rotate_epoch(self, epoch: str) -> None:
        with self._lock:
            self.transport_epoch = epoch
            for values in (self._frames, self._control_ticks):
                for envelope in values.values():
                    envelope["transportEpoch"] = epoch

    def _frame_envelope(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "schemaVersion": 1,
            "transportEpoch": self.transport_epoch,
            "sceneId": int(frame.get("sceneId") or 0),
            "runId": str(frame.get("runId") or ""),
            "sequence": int(frame.get("sequence") or 0),
            "simTimeS": float(frame.get("simTimeS") or 0),
            "emittedAt": int(frame.get("timestamp") or _now_ms()),
            "payload": copy.deepcopy(frame),
        }


class RedisRealtimeBus:
    def __init__(self, url: str, epoch: str, prefix: str = "clawtlc:v1") -> None:
        try:
            import redis  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Redis Python client 未安装。") from exc
        self.transport_epoch = epoch
        self.prefix = prefix.rstrip(":")
        self.client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=0.25,
            socket_timeout=0.5,
            health_check_interval=10,
        )
        self.client.ping()

    def publish_frame(self, envelope: Dict[str, Any], ttl_s: int) -> None:
        scene_id = int(envelope.get("sceneId") or 0)
        raw = _json(envelope)
        pipe = self.client.pipeline(transaction=False)
        pipe.setex(f"{self.prefix}:scene:{scene_id}:frame:latest", max(1, ttl_s), raw)
        pipe.publish(f"{self.prefix}:scene:{scene_id}:frames", raw)
        pipe.execute()

    def publish_liveness(self, payload: Dict[str, Any], ttl_s: int = 35) -> None:
        scene_id = int(payload.get("sceneId") or 0)
        if not scene_id:
            return
        self.client.setex(f"{self.prefix}:scene:{scene_id}:liveness", max(1, ttl_s), _json(payload))

    def latest_liveness(self, scene_id: int) -> Dict[str, Any]:
        raw = self.client.get(f"{self.prefix}:scene:{int(scene_id)}:liveness")
        return json.loads(raw) if raw else {}

    def publish_execution(self, execution: Dict[str, Any]) -> None:
        scene_id = int(execution.get("sceneId") or 0)
        if scene_id:
            self.client.setex(f"{self.prefix}:scene:{scene_id}:execution", 120, _json(execution))

    def acquire_scheduler_lease(self, owner_id: str, ttl_s: int = 10) -> bool:
        key = f"{self.prefix}:scheduler:leader"
        current = self.client.get(key)
        if current == owner_id:
            self.client.expire(key, ttl_s)
            return True
        return bool(self.client.set(key, owner_id, nx=True, ex=ttl_s))

    def publish_control_tick(self, envelope: Dict[str, Any]) -> None:
        scene_id = int(envelope.get("sceneId") or 0)
        raw = _json(envelope)
        stream_envelope = encode_stream_envelope(envelope)
        pipe = self.client.pipeline(transaction=False)
        pipe.setex(f"{self.prefix}:scene:{scene_id}:control:latest", 10, raw)
        pipe.xadd(
            f"{self.prefix}:scene:{scene_id}:control:ticks",
            {"encoding": "zlib+base64", "envelope": stream_envelope},
            maxlen=600,
            approximate=True,
        )
        pipe.execute()

    def publish_runtime(self, runtime: Dict[str, Any]) -> None:
        task_key = str(runtime.get("runtimeKey") or runtime.get("taskId") or "")
        if task_key:
            self.client.setex(f"{self.prefix}:task:{task_key}:runtime", 15, _json(runtime))

    def latest_runtime(self, task_id: Any) -> Dict[str, Any]:
        raw = self.client.get(f"{self.prefix}:task:{str(task_id)}:runtime")
        return json.loads(raw) if raw else {}

    def latest_frame(self, scene_id: int) -> Dict[str, Any]:
        raw = self.client.get(f"{self.prefix}:scene:{int(scene_id)}:frame:latest")
        envelope = json.loads(raw) if raw else {}
        return dict(envelope.get("payload") or {})

    def submit_command(self, envelope: Dict[str, Any]) -> None:
        self.client.xadd(
            f"{self.prefix}:control:commands",
            {"envelope": _json(envelope)},
            maxlen=100000,
            approximate=True,
        )

    def ack_command(self, envelope: Dict[str, Any]) -> None:
        self.client.xadd(
            f"{self.prefix}:control:acks",
            {"envelope": _json(envelope)},
            maxlen=100000,
            approximate=True,
        )

    def acquire_scene_lease(self, scene_id: int, owner_id: str, ttl_s: int = 10) -> bool:
        key = f"{self.prefix}:scene:{int(scene_id)}:owner"
        current = self.client.get(key)
        if current == owner_id:
            self.client.expire(key, ttl_s)
            return True
        return bool(self.client.set(key, owner_id, nx=True, ex=ttl_s))

    def submit_persistence_frame(self, shard: int, frame: Dict[str, Any]) -> None:
        """Append a compressed persistence frame to its stable scene shard.

        The persister intentionally coalesces frames by scene before writing to
        PostgreSQL.  The stream therefore preserves ordering and recovery
        evidence without allowing a slow database to backpressure TraCI.
        """
        self.client.xadd(
            f"{self.prefix}:persistence:{int(shard)}",
            {"encoding": "zlib+base64", "envelope": encode_stream_envelope(frame)},
            maxlen=512,
            approximate=True,
        )

    def consume_persistence_frames(
        self,
        shard: int,
        group: str,
        consumer: str,
        *,
        count: int = 16,
        block_ms: int = 500,
    ) -> List[tuple[str, Dict[str, Any]]]:
        stream = f"{self.prefix}:persistence:{int(shard)}"
        try:
            self.client.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        # Reclaim pending entries for the stable shard consumer before reading
        # new data.  A persister restart must not strand the first-frame marker
        # behind an unacknowledged Stream entry.
        rows = self.client.xreadgroup(group, consumer, {stream: "0"}, count=count, block=1)

        def decode_rows(source: Any) -> List[tuple[str, Dict[str, Any]]]:
            values: List[tuple[str, Dict[str, Any]]] = []
            for _, entries in source or []:
                for message_id, payload in entries or []:
                    encoded = str(payload.get("envelope") or "")
                    if encoded:
                        values.append((str(message_id), decode_stream_envelope(encoded)))
            return values

        values = decode_rows(rows)
        if values:
            return values
        rows = self.client.xreadgroup(group, consumer, {stream: ">"}, count=count, block=block_ms)
        return decode_rows(rows)

    def ack_persistence_frames(self, shard: int, group: str, message_ids: List[str]) -> None:
        if not message_ids:
            return
        stream = f"{self.prefix}:persistence:{int(shard)}"
        self.client.xack(stream, group, *message_ids)

    def subscribe(self, scene_id: int) -> RealtimeSubscription:
        subscription = RealtimeSubscription()
        pubsub = self.client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(f"{self.prefix}:scene:{int(scene_id)}:frames")
        stop = threading.Event()

        def listen() -> None:
            try:
                while not stop.is_set():
                    message = pubsub.get_message(timeout=0.5)
                    if not message:
                        continue
                    envelope = json.loads(message.get("data") or "{}")
                    payload = dict(envelope.get("payload") or {})
                    payload["transportEpoch"] = envelope.get("transportEpoch")
                    subscription.put(payload)
            except Exception:
                pass
            finally:
                try:
                    pubsub.close()
                except Exception:
                    pass

        def close() -> None:
            stop.set()
            try:
                pubsub.close()
            except Exception:
                pass

        subscription._close_callback = close
        threading.Thread(target=listen, name=f"redis-scene-{scene_id}", daemon=True).start()
        latest = self.latest_frame(scene_id)
        if latest:
            subscription.put(latest)
        return subscription


class HybridRealtimeBus:
    def __init__(self) -> None:
        requested = os.getenv("CLAWTLC_REALTIME_BUS", "hybrid").strip().lower() or "hybrid"
        if requested not in {"hybrid", "local", "redis"}:
            requested = "hybrid"
        self.requested_mode = requested
        self.transport_epoch = uuid.uuid4().hex
        self.local = LocalRealtimeBus(self.transport_epoch)
        self.redis_url = os.getenv("CLAWTLC_REDIS_URL", "redis://127.0.0.1:6379/0")
        self.max_frame_age_ms = max(1000, int(os.getenv("CLAWTLC_REDIS_MAX_FRAME_AGE_MS", "5000") or 5000))
        self.command_ttl_s = max(1, int(os.getenv("CLAWTLC_REDIS_COMMAND_TTL_S", "60") or 60))
        self.redis: Optional[RedisRealtimeBus] = None
        self._lock = threading.RLock()
        self._redis_available = False
        self._last_redis_latency_ms: Optional[float] = None
        self._last_error = ""
        self._fallback_count = 0
        self._last_recovered_at: Optional[int] = None
        self._last_failed_at: Optional[int] = None
        self._pending_frames: Dict[int, Dict[str, Any]] = {}
        self._pending_events: queue.Queue = queue.Queue(maxsize=1024)
        self._liveness: Dict[int, Dict[str, Any]] = {}
        self._executions: Dict[int, Dict[str, Any]] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._connect_redis(initial=True)
        self._writer = threading.Thread(target=self._writer_loop, name="realtime-bus-writer", daemon=True)
        self._writer.start()

    def publish_frame(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        envelope = self.local.publish_frame(frame)
        self.publish_liveness(
            {
                "sceneId": envelope["sceneId"],
                "runId": envelope["runId"],
                "executionEpoch": frame.get("executionEpoch") or "",
                "sequence": envelope["sequence"],
                "simTimeS": envelope["simTimeS"],
                "frameTimestamp": envelope["emittedAt"],
            }
        )
        if self.requested_mode != "local":
            with self._lock:
                self._pending_frames[int(envelope["sceneId"])] = envelope
            self._wake.set()
        return envelope

    def publish_liveness(self, payload: Dict[str, Any]) -> None:
        scene_id = int(payload.get("sceneId") or 0)
        if not scene_id:
            return
        body = {**dict(payload), "updatedAt": _now_ms()}
        with self._lock:
            self._liveness[scene_id] = body
        self._enqueue("liveness", body)

    def latest_liveness(self, scene_id: int) -> Dict[str, Any]:
        if self._redis_available and self.redis:
            try:
                value = self.redis.latest_liveness(scene_id)
                if value:
                    return value
            except Exception as exc:
                self._mark_failed(exc)
        with self._lock:
            return copy.deepcopy(self._liveness.get(int(scene_id)) or {})

    def publish_execution(self, execution: Dict[str, Any]) -> None:
        scene_id = int(execution.get("sceneId") or 0)
        if not scene_id:
            return
        with self._lock:
            self._executions[scene_id] = copy.deepcopy(execution)
        self._enqueue("execution", dict(execution))

    def acquire_scheduler_lease(self, owner_id: str, ttl_s: int = 10) -> bool:
        if self._redis_available and self.redis:
            try:
                return self.redis.acquire_scheduler_lease(owner_id, ttl_s)
            except Exception as exc:
                self._mark_failed(exc)
        return self.local.acquire_scene_lease(-1, owner_id, ttl_s)

    def publish_control_tick(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        envelope = self.local.publish_control_tick(frame)
        self._enqueue("control_tick", envelope)
        return envelope

    def publish_runtime(self, runtime: Dict[str, Any]) -> None:
        self.local.publish_runtime(runtime)
        self._enqueue("runtime", copy.deepcopy(runtime))

    def latest_frame(self, scene_id: int) -> Dict[str, Any]:
        if self._redis_available and self.redis:
            started = time.monotonic()
            try:
                frame = self.redis.latest_frame(scene_id)
                self._last_redis_latency_ms = (time.monotonic() - started) * 1000.0
                if frame:
                    return frame
            except Exception as exc:
                self._mark_failed(exc)
        return self.local.latest_frame(scene_id)

    def latest_local_frame(self, scene_id: int) -> Dict[str, Any]:
        return self.local.latest_frame(scene_id)

    def latest_control_tick(self, scene_id: int) -> Dict[str, Any]:
        return self.local.latest_control_tick(scene_id)

    def latest_runtime(self, task_id: Any) -> Dict[str, Any]:
        if self._redis_available and self.redis:
            try:
                runtime = self.redis.latest_runtime(task_id)
                if runtime:
                    # In the multi-process runtime, the API process can retain
                    # an older local startup snapshot while the scene runner is
                    # publishing the authoritative control runtime to Redis.
                    # Prefer the shared snapshot and use local state only when
                    # Redis is unavailable or has not received one yet.
                    return runtime
            except Exception as exc:
                self._mark_failed(exc)
        return self.local.latest_runtime(task_id)

    def subscribe(self, scene_id: int) -> RealtimeSubscription:
        if self._redis_available and self.redis:
            try:
                return _FallbackSubscription(self.redis.subscribe(scene_id), self.local.subscribe(scene_id), self)
            except Exception as exc:
                self._mark_failed(exc)
        return self.local.subscribe(scene_id)

    def submit_command(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        body = {
            **dict(envelope),
            "transportEpoch": self.transport_epoch,
            "expiresAt": int(envelope.get("expiresAt") or (_now_ms() + self.command_ttl_s * 1000)),
        }
        stored = self.local.submit_command(body)
        self._enqueue("command", stored)
        return stored

    def ack_command(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        body = {**dict(envelope), "transportEpoch": self.transport_epoch}
        stored = self.local.ack_command(body)
        self._enqueue("ack", stored)
        return stored

    def validate_command(self, envelope: Dict[str, Any], *, scene_id: int, run_id: str) -> None:
        if str(envelope.get("transportEpoch") or "") != self.transport_epoch:
            raise RuntimeError("控制命令来自已失效的 transport epoch。")
        if int(envelope.get("sceneId") or 0) != int(scene_id):
            raise RuntimeError("控制命令场景不匹配。")
        envelope_run_id = str(envelope.get("runId") or "")
        if run_id and envelope_run_id and envelope_run_id != str(run_id):
            raise RuntimeError("控制命令 SUMO runId 已失效。")
        if int(envelope.get("expiresAt") or 0) < _now_ms():
            raise RuntimeError("控制命令已过期。")

    def acquire_scene_lease(self, scene_id: int, owner_id: str, ttl_s: int = 10) -> bool:
        local_ok = self.local.acquire_scene_lease(scene_id, owner_id, ttl_s)
        if not local_ok:
            return False
        if self._redis_available and self.redis:
            try:
                return self.redis.acquire_scene_lease(scene_id, owner_id, ttl_s)
            except Exception as exc:
                self._mark_failed(exc)
        return True

    def submit_persistence_frame(self, frame: Dict[str, Any], shard: int) -> bool:
        """Return False when the caller must use its in-process fallback."""
        if not (self._redis_available and self.redis):
            return False
        try:
            started = time.monotonic()
            self.redis.submit_persistence_frame(shard, frame)
            self._last_redis_latency_ms = (time.monotonic() - started) * 1000.0
            return True
        except Exception as exc:
            self._mark_failed(exc)
            return False

    def consume_persistence_frames(
        self,
        shard: int,
        group: str,
        consumer: str,
        *,
        count: int = 16,
        block_ms: int = 500,
    ) -> List[tuple[str, Dict[str, Any]]]:
        if not (self._redis_available and self.redis):
            return []
        try:
            return self.redis.consume_persistence_frames(shard, group, consumer, count=count, block_ms=block_ms)
        except Exception as exc:
            self._mark_failed(exc)
            return []

    def ack_persistence_frames(self, shard: int, group: str, message_ids: List[str]) -> None:
        if not (self._redis_available and self.redis):
            return
        try:
            self.redis.ack_persistence_frames(shard, group, message_ids)
        except Exception as exc:
            self._mark_failed(exc)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            pending_frames = len(self._pending_frames)
            available = self._redis_available
        return {
            "configuredMode": self.requested_mode,
            "mode": "redis" if available else "local",
            "transportEpoch": self.transport_epoch,
            "redisAvailable": available,
            "redisLatencyMs": round(self._last_redis_latency_ms, 3) if self._last_redis_latency_ms is not None else None,
            "fallbackCount": self._fallback_count,
            "lastRecoveredAt": self._last_recovered_at,
            "lastFailedAt": self._last_failed_at,
            "lastError": self._last_error,
            "queueDepth": self._pending_events.qsize() + pending_frames,
            "local": self.local.status(),
        }

    def close(self) -> None:
        self._stop.set()
        self._wake.set()

    def _enqueue(self, kind: str, payload: Dict[str, Any]) -> None:
        if self.requested_mode == "local":
            return
        try:
            self._pending_events.put_nowait((kind, payload))
        except queue.Full:
            self._mark_failed(RuntimeError("Redis 实时写入队列已满。"))
        self._wake.set()

    def _connect_redis(self, initial: bool = False) -> bool:
        if self.requested_mode == "local":
            return False
        started = time.monotonic()
        try:
            client = RedisRealtimeBus(self.redis_url, self.transport_epoch)
            with self._lock:
                recovered = not self._redis_available and not initial
                self.redis = client
                self._redis_available = True
                self._last_error = ""
                self._last_redis_latency_ms = (time.monotonic() - started) * 1000.0
                if recovered:
                    self.transport_epoch = uuid.uuid4().hex
                    self.local.rotate_epoch(self.transport_epoch)
                    client.transport_epoch = self.transport_epoch
                    for envelope in self._pending_frames.values():
                        envelope["transportEpoch"] = self.transport_epoch
                    retained_events = []
                    while True:
                        try:
                            kind, payload = self._pending_events.get_nowait()
                        except queue.Empty:
                            break
                        if kind in {"runtime", "control_tick"}:
                            if isinstance(payload, dict) and "transportEpoch" in payload:
                                payload["transportEpoch"] = self.transport_epoch
                            retained_events.append((kind, payload))
                    for event in retained_events:
                        self._pending_events.put_nowait(event)
                    self._last_recovered_at = _now_ms()
            return True
        except Exception as exc:
            self._mark_failed(exc, count=not initial)
            return False

    def _mark_failed(self, exc: Exception, count: bool = True) -> None:
        with self._lock:
            was_available = self._redis_available
            self._redis_available = False
            self._last_error = str(exc)
            self._last_failed_at = _now_ms()
            if count and was_available:
                self._fallback_count += 1

    def _writer_loop(self) -> None:
        retry_at = 0.0
        while not self._stop.is_set():
            self._wake.wait(0.25)
            self._wake.clear()
            if not self._redis_available:
                if time.monotonic() >= retry_at:
                    self._connect_redis()
                    retry_at = time.monotonic() + 2.0
                if not self._redis_available:
                    continue
            redis_bus = self.redis
            if redis_bus is None:
                continue
            with self._lock:
                frames = list(self._pending_frames.values())
                self._pending_frames.clear()
            try:
                started = time.monotonic()
                for envelope in frames:
                    redis_bus.publish_frame(envelope, max(1, self.max_frame_age_ms // 1000))
                for _ in range(128):
                    try:
                        kind, payload = self._pending_events.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "control_tick":
                        redis_bus.publish_control_tick(payload)
                    elif kind == "runtime":
                        redis_bus.publish_runtime(payload)
                    elif kind == "command":
                        redis_bus.submit_command(payload)
                    elif kind == "ack":
                        redis_bus.ack_command(payload)
                    elif kind == "liveness":
                        redis_bus.publish_liveness(payload)
                    elif kind == "execution":
                        redis_bus.publish_execution(payload)
                self._last_redis_latency_ms = (time.monotonic() - started) * 1000.0
            except Exception as exc:
                with self._lock:
                    for envelope in frames:
                        self._pending_frames[int(envelope.get("sceneId") or 0)] = envelope
                self._mark_failed(exc)


class _FallbackSubscription(RealtimeSubscription):
    def __init__(self, primary: RealtimeSubscription, fallback: RealtimeSubscription, bus: HybridRealtimeBus) -> None:
        super().__init__()
        self.primary = primary
        self.fallback = fallback
        self.bus = bus
        self._stop = threading.Event()
        self._last_event_id = ""
        self._last_frame: Dict[str, Any] = {}
        self._last_primary_at = time.monotonic()
        threading.Thread(target=self._pump, name="hybrid-realtime-subscription", daemon=True).start()

    def _pump(self) -> None:
        while not self._stop.is_set():
            frame = self.primary.get(timeout=0.1)
            if frame:
                self._last_primary_at = time.monotonic()
                self._forward(frame)
            local = self.fallback.get(timeout=0.01)
            if local and (not self.bus._redis_available or time.monotonic() - self._last_primary_at > 0.75):
                self._forward(local)

    def _forward(self, frame: Dict[str, Any]) -> None:
        event_id = str(frame.get("eventId") or "%s:%s" % (frame.get("runId"), frame.get("sequence")))
        if event_id and event_id == self._last_event_id:
            return
        if not is_newer_realtime_frame(frame, self._last_frame):
            return
        self._last_event_id = event_id
        self._last_frame = dict(frame)
        self.put(frame)

    def close(self) -> None:
        self._stop.set()
        self.primary.close()
        self.fallback.close()
        super().close()


class SceneFanoutHub:
    def __init__(self, bus: HybridRealtimeBus) -> None:
        self.bus = bus
        self._lock = threading.RLock()
        self._scenes: Dict[int, Dict[str, Any]] = {}

    def subscribe(self, scene_id: int) -> RealtimeSubscription:
        scene_id = int(scene_id)
        client = RealtimeSubscription()
        with self._lock:
            state = self._scenes.get(scene_id)
            if state is None:
                state = {
                    "clients": [],
                    "upstream": self.bus.subscribe(scene_id),
                    "stop": threading.Event(),
                    "lastFrame": {},
                }
                self._scenes[scene_id] = state
                threading.Thread(
                    target=self._pump,
                    args=(scene_id, state),
                    name=f"scene-fanout-{scene_id}",
                    daemon=True,
                ).start()
            state["clients"].append(client)

        def close() -> None:
            self._remove(scene_id, client)

        client._close_callback = close
        latest = self.bus.latest_frame(scene_id)
        if latest and self._accept_frame(scene_id, state, latest):
            client.put(latest)
        return client

    def _accept_frame(self, scene_id: int, state: Dict[str, Any], frame: Dict[str, Any]) -> bool:
        with self._lock:
            if self._scenes.get(scene_id) is not state:
                return False
            previous = state.get("lastFrame") if isinstance(state.get("lastFrame"), dict) else {}
            if not is_newer_realtime_frame(frame, previous):
                return False
            state["lastFrame"] = dict(frame)
            return True

    def _pump(self, scene_id: int, state: Dict[str, Any]) -> None:
        upstream = state["upstream"]
        while not state["stop"].is_set():
            frame = upstream.get(timeout=1.0)
            if not frame:
                continue
            if not self._accept_frame(scene_id, state, frame):
                continue
            with self._lock:
                clients = list(state.get("clients") or [])
            for client in clients:
                client.put(frame)
        upstream.close()

    def _remove(self, scene_id: int, client: RealtimeSubscription) -> None:
        with self._lock:
            state = self._scenes.get(scene_id)
            if not state:
                return
            clients = state.get("clients") or []
            if client in clients:
                clients.remove(client)
            if clients:
                return
            self._scenes.pop(scene_id, None)
            state["stop"].set()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "activeScenes": len(self._scenes),
                "clientCount": sum(len(item.get("clients") or []) for item in self._scenes.values()),
            }

    def client_count(self, scene_id: int) -> int:
        with self._lock:
            state = self._scenes.get(int(scene_id)) or {}
            return len(state.get("clients") or [])


class LatestFrameWorker:
    def __init__(self, handler: Callable[[Dict[str, Any]], None]) -> None:
        self.handler = handler
        self._lock = threading.RLock()
        self._pending: Dict[int, Dict[str, Any]] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.processed = 0
        self.coalesced = 0
        self.failed = 0
        self.last_duration_ms = 0.0
        self.last_error = ""
        threading.Thread(target=self._run, name="perception-persistence", daemon=True).start()

    def submit(self, frame: Dict[str, Any]) -> None:
        scene_id = int(frame.get("sceneId") or 0)
        with self._lock:
            if scene_id in self._pending:
                self.coalesced += 1
            self._pending[scene_id] = copy.deepcopy(frame)
        self._wake.set()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            depth = len(self._pending)
        return {
            "queueDepth": depth,
            "processed": self.processed,
            "coalesced": self.coalesced,
            "failed": self.failed,
            "lastDurationMs": round(self.last_duration_ms, 3),
            "lastError": self.last_error,
        }

    def close(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(0.5)
            self._wake.clear()
            with self._lock:
                frames = list(self._pending.values())
                self._pending.clear()
            for frame in frames:
                started = time.monotonic()
                try:
                    self.handler(frame)
                    self.processed += 1
                    self.last_error = ""
                except Exception as exc:
                    self.failed += 1
                    self.last_error = str(exc)
                finally:
                    self.last_duration_ms = (time.monotonic() - started) * 1000.0


class ShardedLatestFrameWorker:
    """Latest-frame worker with per-scene ordering and cross-scene parallelism."""

    def __init__(self, handler: Callable[[Dict[str, Any]], None], worker_count: int = 1, name: str = "frame-worker") -> None:
        self.handler = handler
        self.worker_count = max(1, int(worker_count))
        self.name = name
        self._locks = [threading.RLock() for _ in range(self.worker_count)]
        self._pending: list[Dict[int, Dict[str, Any]]] = [{} for _ in range(self.worker_count)]
        self._wake = [threading.Event() for _ in range(self.worker_count)]
        self._stop = threading.Event()
        self.processed = 0
        self.coalesced = 0
        self.failed = 0
        self.last_duration_ms = 0.0
        self.last_error = ""
        self._metric_lock = threading.RLock()
        self._threads = [
            threading.Thread(target=self._run, args=(shard,), name=f"{name}-{shard}", daemon=True)
            for shard in range(self.worker_count)
        ]
        for thread in self._threads:
            thread.start()

    def _shard(self, scene_id: int) -> int:
        return abs(int(scene_id)) % self.worker_count

    def submit(self, frame: Dict[str, Any]) -> None:
        scene_id = int(frame.get("sceneId") or 0)
        shard = self._shard(scene_id)
        with self._locks[shard]:
            if scene_id in self._pending[shard]:
                with self._metric_lock:
                    self.coalesced += 1
            self._pending[shard][scene_id] = copy.deepcopy(frame)
        self._wake[shard].set()

    def status(self) -> Dict[str, Any]:
        depths = []
        for shard, lock in enumerate(self._locks):
            with lock:
                depths.append(len(self._pending[shard]))
        with self._metric_lock:
            return {
                "queueDepth": sum(depths),
                "shards": self.worker_count,
                "shardDepths": depths,
                "processed": self.processed,
                "coalesced": self.coalesced,
                "failed": self.failed,
                "lastDurationMs": round(self.last_duration_ms, 3),
                "lastError": self.last_error,
            }

    def close(self) -> None:
        self._stop.set()
        for wake in self._wake:
            wake.set()

    def _run(self, shard: int) -> None:
        while not self._stop.is_set():
            self._wake[shard].wait(0.5)
            self._wake[shard].clear()
            with self._locks[shard]:
                frames = list(self._pending[shard].values())
                self._pending[shard].clear()
            for frame in frames:
                started = time.monotonic()
                try:
                    self.handler(frame)
                    with self._metric_lock:
                        self.processed += 1
                        self.last_error = ""
                except Exception as exc:
                    with self._metric_lock:
                        self.failed += 1
                        self.last_error = str(exc)
                finally:
                    with self._metric_lock:
                        self.last_duration_ms = (time.monotonic() - started) * 1000.0


class RealtimeCommandRuntimeProxy:
    """Mirrors built-in adapter commands to the realtime command/ACK streams."""

    def __init__(self, runtime: Any, bus: HybridRealtimeBus) -> None:
        self.runtime = runtime
        self.bus = bus

    def __getattr__(self, name: str) -> Any:
        return getattr(self.runtime, name)

    def extend_green(self, scene_id: int, signal_id: str, target_phase: int, seconds: int, command_key: str = ""):
        return self._execute(
            "signal.green-extension",
            scene_id,
            command_key,
            {"signalId": signal_id, "targetPhase": target_phase, "requestedSeconds": seconds},
            lambda: self.runtime.extend_green(scene_id, signal_id, target_phase, seconds, command_key),
        )

    def set_phase_duration(self, scene_id: int, signal_id: str, target_phase: int, duration_s: float, command_key: str = ""):
        return self._execute(
            "signal.phase-duration",
            scene_id,
            command_key,
            {"signalId": signal_id, "targetPhase": target_phase, "durationS": duration_s},
            lambda: self.runtime.set_phase_duration(scene_id, signal_id, target_phase, duration_s, command_key),
        )

    def slow_down(self, scene_id: int, vehicle_id: str, speed_mps: float, duration_s: float, command_key: str = ""):
        return self._execute(
            "vehicle.speed-guidance",
            scene_id,
            command_key,
            {"vehicleId": vehicle_id, "speedMps": speed_mps, "durationS": duration_s},
            lambda: self.runtime.slow_down(scene_id, vehicle_id, speed_mps, duration_s, command_key),
        )

    def hold_vehicle(self, scene_id: int, vehicle_id: str, stop_id: str, duration_s: float, command_key: str = ""):
        return self._execute(
            "vehicle.station-hold",
            scene_id,
            command_key,
            {"vehicleId": vehicle_id, "stopId": stop_id, "durationS": duration_s},
            lambda: self.runtime.hold_vehicle(scene_id, vehicle_id, stop_id, duration_s, command_key),
        )

    def change_lane(self, scene_id: int, vehicle_id: str, lane_index: int, duration_s: float, command_key: str = ""):
        return self._execute(
            "vehicle.lane-change",
            scene_id,
            command_key,
            {"vehicleId": vehicle_id, "laneIndex": lane_index, "durationS": duration_s},
            lambda: self.runtime.change_lane(scene_id, vehicle_id, lane_index, duration_s, command_key),
        )

    def _execute(
        self,
        kind: str,
        scene_id: int,
        command_key: str,
        payload: Dict[str, Any],
        execute: Callable[[], Dict[str, Any]],
    ) -> Dict[str, Any]:
        frame = self.bus.latest_frame(scene_id)
        command_id = str(command_key or uuid.uuid4().hex)
        control_run_id = command_id.split(":", 1)[0]
        envelope = self.bus.submit_command(
            {
                "commandId": command_id,
                "controlRunId": control_run_id,
                "sourceDecisionId": command_id,
                "sceneId": int(scene_id),
                "runId": str(frame.get("runId") or ""),
                "kind": kind,
                "payload": payload,
            }
        )
        self.bus.validate_command(envelope, scene_id=scene_id, run_id=str(frame.get("runId") or ""))
        try:
            result = execute()
        except Exception as exc:
            self.bus.ack_command(
                {
                    **envelope,
                    "accepted": False,
                    "executed": False,
                    "executedAt": _now_ms(),
                    "rejectReason": str(exc),
                }
            )
            raise
        self.bus.ack_command(
            {
                **envelope,
                "accepted": str(result.get("state") or "") not in {"error", "rejected"},
                "executed": str(result.get("state") or "") in {"applied", "done", "accepted"},
                "executedAt": _now_ms(),
                "result": result,
                "rejectReason": str(result.get("rejectReason") or ""),
            }
        )
        return result
