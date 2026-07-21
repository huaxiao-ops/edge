from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.algorithm_catalog import AlgorithmCatalog


def _manifest(key: str, entrypoint: str) -> dict:
    return {
        "schemaVersion": 2,
        "key": key,
        "version": "1.0.0",
        "name": key,
        "domain": "sense",
        "taskTypes": [{"value": "object", "label": "对象感知"}],
        "runner": {
            "mode": "sensor-stream",
            "entrypoint": entrypoint,
            "sdkApiVersion": "1.0",
            "isolation": "in-process",
            "tickIntervalMs": 1000,
        },
        "dataRequirements": [
            {
                "key": "frame",
                "label": "实时帧",
                "contract": "sumo.runtime-frame/v1",
                "source": "runtime",
                "required": True,
                "cardinality": "one",
                "freshnessMs": 5000,
                "alignment": {"mode": "latest", "clock": "simulation-time"},
            }
        ],
        "targets": [
            {
                "key": "vehicles",
                "label": "车辆",
                "entityType": "vehicle",
                "selection": "data-query",
                "cardinality": "many",
                "required": True,
            }
        ],
        "outputs": [
            {
                "key": "objects",
                "label": "对象",
                "contract": "perception.object-state/v1",
                "kind": "perception-record",
                "persistence": "sqlite",
                "renderer": "object-table",
            }
        ],
        "decisionStrategies": [
            {
                "classification": "observed",
                "label": "已识别",
                "tone": "normal",
                "summary": "保持感知",
                "actions": [
                    {"actionType": "observe", "label": "持续感知", "commandKinds": []}
                ],
            }
        ],
        "permissions": {"readContracts": ["sumo.runtime-frame/v1"], "commandKinds": []},
        "parameters": {
            "schema": {"type": "object", "additionalProperties": False, "properties": {}},
            "presets": [],
            "fields": [],
        },
        "summary": {
            "input": "实时帧",
            "target": "车辆",
            "output": "对象状态",
            "metric": "车辆数",
        },
    }


def _write_manifest(root: Path, folder: str, key: str, entrypoint: str, patch: dict | None = None) -> None:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True)
    payload = _manifest(key, entrypoint)
    payload.update(patch or {})
    (path / "algorithm.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )


def run_tests() -> None:
    root = Path(tempfile.mkdtemp(prefix="clawtlc-algorithm-catalog-"))
    entrypoint = "app.algorithm_plugins.runtime:SumoPerceptionPlugin"
    _write_manifest(root, "valid", "valid-sumo", entrypoint)
    _write_manifest(root, "duplicate-a", "duplicate", entrypoint)
    _write_manifest(root, "duplicate-b", "duplicate", entrypoint)
    _write_manifest(root, "broken", "broken", "app.missing_plugin:Missing")
    _write_manifest(root, "duck-typed", "duck-typed", "tests.plugin_fixtures:DuckTypedPlugin")
    _write_manifest(
        root,
        "missing-permission",
        "missing-permission",
        entrypoint,
        {"permissions": {"readContracts": [], "commandKinds": []}},
    )
    _write_manifest(
        root,
        "wrong-sdk",
        "wrong-sdk",
        entrypoint,
        {
            "runner": {
                "mode": "sensor-stream",
                "entrypoint": entrypoint,
                "sdkApiVersion": "0.9",
                "isolation": "in-process",
            }
        },
    )
    _write_manifest(
        root,
        "legacy-store",
        "third-party-legacy-store",
        entrypoint,
        {
            "runner": {
                "mode": "sensor-stream",
                "entrypoint": entrypoint,
                "sdkApiVersion": "1.0",
                "isolation": "in-process",
                "legacyStoreAccess": True,
            }
        },
    )
    unsupported = _manifest("unsupported-contract", entrypoint)
    unsupported["dataRequirements"][0]["contract"] = "custom.unknown/v1"
    unsupported["permissions"]["readContracts"] = ["custom.unknown/v1"]
    _write_manifest(
        root,
        "unsupported-contract",
        "unsupported-contract",
        entrypoint,
        unsupported,
    )

    catalog = AlgorithmCatalog(root)
    assert [item["key"] for item in catalog.list()] == ["valid-sumo"]
    report = catalog.report()
    assert report["discovered"] == 4
    assert report["active"] == 1
    assert len(report["errors"]) == 7
    assert any(
        "legacyStoreAccess 仅保留给平台内置迁移算法" in item["error"]
        for item in report["errors"]
    )
    validated = catalog.validate("valid-sumo")
    assert validated["status"] == "available"
    assert validated["schemaVersion"] == 2
    assert validated["dataRequirements"][0]["contract"] == "sumo.runtime-frame/v1"
    assert validated["resultContracts"] == ["object-table"]
    assert validated["decisionStrategies"][0]["classification"] == "observed"


if __name__ == "__main__":
    run_tests()
    print("algorithm catalog tests passed")
