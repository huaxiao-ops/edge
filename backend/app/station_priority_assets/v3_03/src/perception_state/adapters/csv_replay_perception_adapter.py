from __future__ import annotations

import json
from pathlib import Path

from perception_state.table_interface.csv_perception_result_reader import CsvPerceptionResultReader


class CsvReplayPerceptionAdapter(CsvPerceptionResultReader):
    """Replay perception result tables from a folder of CSV files."""

    def __init__(self, table_dir: str | Path):
        super().__init__(table_dir)


class CanonicalJsonlReplayAdapter:
    """Optional helper for old canonical JSONL replay files."""

    def __init__(self, jsonl_path: str | Path):
        self.jsonl_path = Path(jsonl_path)
        self._rows = [json.loads(line) for line in self.jsonl_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self._index = 0

    def step(self) -> dict | None:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row
