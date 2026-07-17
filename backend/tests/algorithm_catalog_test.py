from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.algorithm_catalog import AlgorithmCatalog


def _write_manifest(root: Path, folder: str, key: str, entrypoint: str) -> None:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / "algorithm.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "key": key,
                "version": "1.0.0",
                "name": key,
                "domain": "sense",
                "taskTypes": [{"value": "object", "label": "对象感知"}],
                "runner": {"mode": "sensor-stream", "entrypoint": entrypoint},
                "parameters": {"presets": [], "fields": []},
                "resultContracts": ["object-table"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def run_tests() -> None:
    root = Path(tempfile.mkdtemp(prefix="clawtlc-algorithm-catalog-"))
    entrypoint = "app.algorithm_plugins.runtime:SumoPerceptionPlugin"
    _write_manifest(root, "valid", "valid-sumo", entrypoint)
    _write_manifest(root, "duplicate-a", "duplicate", entrypoint)
    _write_manifest(root, "duplicate-b", "duplicate", entrypoint)
    _write_manifest(root, "broken", "broken", "app.missing_plugin:Missing")

    catalog = AlgorithmCatalog(root)
    assert [item["key"] for item in catalog.list()] == ["valid-sumo"]
    report = catalog.report()
    assert report["discovered"] == 3
    assert report["active"] == 1
    assert len(report["errors"]) == 2
    assert catalog.validate("valid-sumo")["status"] == "available"


if __name__ == "__main__":
    run_tests()
    print("algorithm catalog tests passed")
