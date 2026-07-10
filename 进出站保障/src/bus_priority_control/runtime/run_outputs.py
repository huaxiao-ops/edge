from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path


class CsvLog:
    def __init__(self, path: Path, fieldnames: list[str]):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("w", newline="", encoding="utf-8-sig")
        self.writer = csv.DictWriter(self.file, fieldnames=fieldnames, extrasaction="ignore")
        self.writer.writeheader()

    def write(self, row: dict) -> None:
        self.writer.writerow(row)

    def writerows(self, rows: list[dict]) -> None:
        for row in rows:
            self.write(row)

    def close(self) -> None:
        self.file.close()


def create_run_dir(output_root: Path, prefix: str = "") -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = output_root / f"{prefix}{stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir

