from __future__ import annotations

import os
import time

from app.realtime_bus import (
    HybridRealtimeBus,
    LatestFrameWorker,
    LocalRealtimeBus,
    SceneFanoutHub,
    decode_stream_envelope,
    encode_stream_envelope,
    is_newer_realtime_frame,
)


def test_control_stream_envelope_round_trip_and_compression() -> None:
    envelope = {
        "sceneId": 5,
        "runId": "run-a",
        "sequence": 12,
        "vehicles": [
            {"vehicleId": "background-%s" % index, "speedMps": 12.5, "laneId": "201_0"}
            for index in range(1000)
        ],
    }
    encoded = encode_stream_envelope(envelope)
    assert decode_stream_envelope(encoded) == envelope
    assert len(encoded) < len(str(envelope)) // 4


def test_local_latest_and_single_slot_subscription() -> None:
    bus = LocalRealtimeBus("epoch-a")
    subscription = bus.subscribe(5)
    for sequence in range(1, 5):
        bus.publish_frame(
            {
                "sceneId": 5,
                "runId": "run-a",
                "sequence": sequence,
                "simTimeS": float(sequence),
                "eventId": "run-a:%s" % sequence,
            }
        )
    latest = subscription.get(timeout=0.1)
    assert latest and latest["sequence"] == 4
    assert bus.latest_frame(5)["sequence"] == 4
    subscription.close()


def test_realtime_frame_order_rejects_stale_fallback_and_accepts_new_cycle() -> None:
    current = {"sceneId": 5, "runId": "run-a", "executionEpoch": 3, "sequence": 20, "timestamp": 2000}
    assert not is_newer_realtime_frame({**current, "sequence": 19, "timestamp": 2200}, current)
    assert not is_newer_realtime_frame({**current, "runId": "run-old", "timestamp": 1900}, current)
    assert is_newer_realtime_frame({**current, "runId": "run-b", "sequence": 1, "timestamp": 2100}, current)
    assert is_newer_realtime_frame({**current, "executionEpoch": 4, "runId": "run-c", "sequence": 1, "timestamp": 1999}, current)


def test_scene_fanout_uses_one_upstream() -> None:
    previous = os.environ.get("CLAWTLC_REALTIME_BUS")
    os.environ["CLAWTLC_REALTIME_BUS"] = "local"
    try:
        bus = HybridRealtimeBus()
        hub = SceneFanoutHub(bus)
        first = hub.subscribe(9)
        second = hub.subscribe(9)
        bus.publish_frame({"sceneId": 9, "runId": "r", "sequence": 1, "simTimeS": 1})
        assert first.get(timeout=1)["sequence"] == 1
        assert second.get(timeout=1)["sequence"] == 1
        assert hub.status() == {"activeScenes": 1, "clientCount": 2}
        first.close()
        second.close()
        bus.close()
    finally:
        if previous is None:
            os.environ.pop("CLAWTLC_REALTIME_BUS", None)
        else:
            os.environ["CLAWTLC_REALTIME_BUS"] = previous


def test_command_epoch_expiry_and_idempotency() -> None:
    previous = os.environ.get("CLAWTLC_REALTIME_BUS")
    os.environ["CLAWTLC_REALTIME_BUS"] = "local"
    try:
        bus = HybridRealtimeBus()
        command = bus.submit_command(
            {
                "commandId": "cmd-1",
                "controlRunId": "control-1",
                "sourceDecisionId": "decision-1",
                "sceneId": 5,
                "runId": "run-1",
                "kind": "signal.green-extension",
                "payload": {"requestedSeconds": 8},
            }
        )
        duplicate = bus.submit_command({**command, "payload": {"requestedSeconds": 99}})
        assert duplicate["payload"]["requestedSeconds"] == 8
        bus.validate_command(command, scene_id=5, run_id="run-1")
        expired = {**command, "commandId": "cmd-2", "expiresAt": int(time.time() * 1000) - 1}
        try:
            bus.validate_command(expired, scene_id=5, run_id="run-1")
            raise AssertionError("expired command should fail")
        except RuntimeError as exc:
            assert "过期" in str(exc)
        bus.close()
    finally:
        if previous is None:
            os.environ.pop("CLAWTLC_REALTIME_BUS", None)
        else:
            os.environ["CLAWTLC_REALTIME_BUS"] = previous


def test_hybrid_runtime_prefers_shared_snapshot_over_stale_local_cache() -> None:
    previous = os.environ.get("CLAWTLC_REALTIME_BUS")
    os.environ["CLAWTLC_REALTIME_BUS"] = "local"
    try:
        bus = HybridRealtimeBus()

        class SharedRuntime:
            @staticmethod
            def latest_runtime(task_id: int):
                return {"taskId": task_id, "controlRunId": "runner-current", "status": "running"}

        bus.local.publish_runtime({"taskId": 7, "controlRunId": "api-stale", "status": "queued"})
        bus.redis = SharedRuntime()
        bus._redis_available = True
        assert bus.latest_runtime(7)["controlRunId"] == "runner-current"
        bus.close()
    finally:
        if previous is None:
            os.environ.pop("CLAWTLC_REALTIME_BUS", None)
        else:
            os.environ["CLAWTLC_REALTIME_BUS"] = previous


def test_latest_frame_worker_coalesces_slow_writes() -> None:
    handled = []

    def handler(frame):
        handled.append(frame["sequence"])
        time.sleep(0.03)

    worker = LatestFrameWorker(handler)
    for sequence in range(1, 20):
        worker.submit({"sceneId": 5, "sequence": sequence})
    deadline = time.time() + 2
    while time.time() < deadline and (not handled or handled[-1] != 19):
        time.sleep(0.02)
    assert handled and handled[-1] == 19
    assert worker.status()["coalesced"] > 0
    worker.close()


if __name__ == "__main__":
    test_control_stream_envelope_round_trip_and_compression()
    test_local_latest_and_single_slot_subscription()
    test_realtime_frame_order_rejects_stale_fallback_and_accepts_new_cycle()
    test_scene_fanout_uses_one_upstream()
    test_command_epoch_expiry_and_idempotency()
    test_hybrid_runtime_prefers_shared_snapshot_over_stale_local_cache()
    test_latest_frame_worker_coalesces_slow_writes()
    print("realtime bus tests passed")
