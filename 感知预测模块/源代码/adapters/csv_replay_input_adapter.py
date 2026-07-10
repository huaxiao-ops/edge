from __future__ import annotations

import json
from pathlib import Path

from core.models import DataQuality, LaneState, SignalState, VehicleState


def _quality(value):
    if isinstance(value, DataQuality):
        return value
    if isinstance(value, dict):
        return DataQuality(**value)
    return DataQuality()


class CsvReplayInputAdapter:
    """Replay canonical JSONL snapshots without SUMO, XML, or TraCI."""

    def __init__(self, stream_path: Path):
        self.stream_path = Path(stream_path)

    def snapshots(self):
        with self.stream_path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                raw = json.loads(line)
                vehicles = {}
                for k, v in raw["vehicles"].items():
                    v["data_quality"] = _quality(v.get("data_quality"))
                    vehicles[k] = VehicleState(**v)
                lanes = {}
                for k, v in raw["lanes"].items():
                    v["data_quality"] = _quality(v.get("data_quality"))
                    lanes[k] = LaneState(**v)
                sig_raw = raw["signal"]
                sig_raw["data_quality"] = _quality(sig_raw.get("data_quality"))
                signal = SignalState(**sig_raw)
                yield {
                    "sim_time_s": raw["sim_time_s"],
                    "vehicles": vehicles,
                    "lanes": lanes,
                    "signal": signal,
                }
