from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = sqlite3.connect("file:%s?mode=ro" % Path(args.sqlite).resolve().as_posix(), uri=True)
    source.row_factory = sqlite3.Row
    payload = {
        "sensorTaskIds": [
            int(row["id"])
            for row in source.execute("SELECT id FROM sensor_tasks WHERE status = 'running' ORDER BY id")
        ],
        "controlTaskIds": [
            int(row["id"])
            for row in source.execute("SELECT id FROM control_tasks WHERE status = 'running' ORDER BY id")
        ],
    }
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    source.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
