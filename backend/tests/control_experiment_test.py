from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["CLAWTLC_REALTIME_BUS"] = "local"

from app.store import PlatformStore


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="control-experiment-") as temp:
        root = Path(temp)
        store = PlatformStore(root / "platform.sqlite3", root / "static", root / "uploads")
        task = store.create_control_task({
            "typeName": "区段保障",
            "algoKey": "section-priority-control",
            "sceneId": 1,
            "parameterPreset": "section-priority-standard",
            "parameterValues": {"fixedExtensionS": 15, "distanceTriggerM": 180},
            "binding": {"sceneId": 1},
        })
        starts = []
        def fake_start(task_id, **kwargs):
            starts.append(task_id)
            return {"taskId": task_id, "status": "running"}
        store.start_control_task = fake_start  # type: ignore[method-assign]
        try:
            store.create_control_experiment({
                "name": "invalid",
                "baseTaskId": task["id"],
                "cyclesPerVariant": 1,
                "variants": [
                    {"label": "reference", "parameterValues": {"fixedExtensionS": 15}},
                    {"label": "invalid", "parameterValues": {"fixedExtensionS": 90}},
                ],
            })
            raise AssertionError("out-of-range experiment parameters must be rejected")
        except ValueError as exc:
            assert "固定绿延" in str(exc)
        assert starts == []
        experiment = store.create_control_experiment({
            "name": "two variants",
            "baseTaskId": task["id"],
            "cyclesPerVariant": 1,
            "variants": [
                {"label": "reference", "parameterValues": {"fixedExtensionS": 15}},
                {"label": "short extension", "parameterValues": {"fixedExtensionS": 10}},
            ],
        })
        assert starts == [task["id"]]
        assert experiment["status"] == "pending"
        first = store._prepare_experiment_next_cycle(task, {}, {})
        assert first["experimentParameterValues"]["fixedExtensionS"] == 15
        second = store._prepare_experiment_next_cycle(
            task,
            {**first, "controlRunId": "run-one"},
            {"cycleResultStatus": "complete"},
        )
        assert second["experimentParameterValues"]["fixedExtensionS"] == 10
        done = store._prepare_experiment_next_cycle(
            task,
            {**second, "controlRunId": "run-two"},
            {"cycleResultStatus": "complete"},
        )
        assert done["done"] is True
        finished = store.get_control_experiment(experiment["experimentId"])
        assert finished["status"] == "completed"
        assert [item["completedCycles"] for item in finished["variants"]] == [1, 1]
    print(json.dumps({"ok": True, "variants": 2, "status": "completed"}))


if __name__ == "__main__":
    main()
