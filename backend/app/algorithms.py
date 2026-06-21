from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol


@dataclass
class AlgorithmConfig:
    algo_key: str = ""
    model_path: str = ""
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AlgorithmResult:
    status: str = "done"
    frames: int = 0
    duration_seconds: float = 0.0
    detection_summary: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    source_media: str = ""
    annotated_media: str = ""
    bev_media: str = ""
    result_json_path: str = ""
    algo_name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "frames": self.frames,
            "durationSeconds": self.duration_seconds,
            "detectionSummary": self.detection_summary,
            "error": self.error,
            "media": {
                "cameraUrl": self.source_media,
                "bevUrl": self.annotated_media or self.bev_media,
            },
        }


class PerceptionAlgorithm(Protocol):
    @property
    def algo_key(self) -> str:
        ...

    @property
    def algo_name(self) -> str:
        ...

    def run(
        self,
        config: AlgorithmConfig,
        input_source: str,
        output_dir: Path,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> AlgorithmResult:
        ...


_ALGORITHMS: Dict[str, PerceptionAlgorithm] = {}


def register_algorithm(algo_key: str, algorithm: PerceptionAlgorithm) -> None:
    _ALGORITHMS[algo_key] = algorithm


def get_algorithm(algo_key: str) -> Optional[PerceptionAlgorithm]:
    return _ALGORITHMS.get(algo_key)


def list_algorithm_keys() -> List[str]:
    return sorted(_ALGORITHMS.keys())


def ensure_default_algorithms() -> None:
    if not _ALGORITHMS:
        mock = MockYOLO()
        register_algorithm(mock.algo_key, mock)
        register_algorithm("roadside-video-detect", mock)
        register_algorithm("bev-lss", mock)


class MockYOLO:
    @property
    def algo_key(self) -> str:
        return "gaosubei-traffic-detect"

    @property
    def algo_name(self) -> str:
        return "YOLOv8-s 交通目标检测"

    def run(
        self,
        config: AlgorithmConfig,
        input_source: str,
        output_dir: Path,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> AlgorithmResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        media_dir = output_dir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)

        source_path = Path(input_source)
        if not source_path.is_file():
            return AlgorithmResult(status="error", error="输入文件不存在: %s" % input_source, algo_name=self.algo_name)

        frames = self._load_preset_frames(source_path)
        if not frames:
            return AlgorithmResult(status="error", error="未能加载预置感知帧数据", algo_name=self.algo_name)

        source_media_rel = ""
        annotated_media_rel = ""
        if source_path.is_file():
            source_dest = media_dir / ("source_%s" % source_path.name)
            shutil.copy2(str(source_path), str(source_dest))
            source_media_rel = "media/%s" % source_dest.name
        annotated_media_rel = self._copy_annotated_media(source_path, media_dir)

        start = time.time()
        total = len(frames)
        for index, _frame in enumerate(frames, start=1):
            if progress_callback:
                progress_callback(index, total)
            if index == 1 or index == total or index % 4 == 0:
                self._write_result(output_dir, frames[:index], total, source_media_rel, annotated_media_rel, source_path, final=index == total)
            time.sleep(0.02)

        elapsed = time.time() - start
        summary = _summarize_frames(frames)
        self._write_result(output_dir, frames, total, source_media_rel, annotated_media_rel, source_path, final=True)
        return AlgorithmResult(
            status="done",
            frames=total,
            duration_seconds=elapsed,
            detection_summary=summary,
            source_media=source_media_rel,
            annotated_media=annotated_media_rel,
            result_json_path=str(output_dir / "result.json"),
            algo_name=self.algo_name,
        )

    def _load_preset_frames(self, source_path: Path) -> List[Dict[str, Any]]:
        parent_name = source_path.parent.name
        frame_map = {
            "platform-flow": "platform-flow-frames.json",
            "gaosubei-flow": "gaosubei-frames.json",
            "roadside-flow": "roadside-video-frames.json",
            "uav": "uav-platform-frames.json",
            "uav-flow": "uav-platform-frames.json",
            "drone-feed": "drone-object-frames.json",
        }
        filename = frame_map.get(parent_name, "platform-flow-frames.json")
        candidates = [
            source_path.parents[2] / "perception" / filename if len(source_path.parents) > 2 else Path(),
            source_path.parent.parent.parent / "perception" / filename,
        ]
        for path in candidates:
            if path.is_file():
                try:
                    return list((json.loads(path.read_text(encoding="utf-8")).get("frames") or []))
                except (OSError, json.JSONDecodeError):
                    return []
        return []

    def _copy_annotated_media(self, source_path: Path, media_dir: Path) -> str:
        for name in ["detection-result.mp4", "annotated.mp4", "bev-result.mp4"]:
            candidate = source_path.parent / name
            if candidate.is_file() and candidate != source_path:
                dest = media_dir / ("annotated_%s" % name)
                shutil.copy2(str(candidate), str(dest))
                return "media/%s" % dest.name
        return ""

    def _write_result(
        self,
        output_dir: Path,
        frames: List[Dict[str, Any]],
        total_frames: int,
        source_media_rel: str,
        annotated_media_rel: str,
        source_path: Path,
        final: bool,
    ) -> None:
        latest = _latest_frame(frames)
        result = {
            "taskId": 0,
            "status": "done" if final else "running",
            "startedAt": None,
            "stoppedAt": time.time() if final else None,
            "duration": None,
            "frames": len(frames),
            "totalFrames": total_frames,
            "progressPercent": round(len(frames) / max(total_frames, 1) * 100, 1),
            "algorithm": self.algo_name,
            "config": {},
            "dataSource": str(source_path),
            "detectionSummary": _summarize_frames(frames),
            "latestFrame": latest,
            "frames_detail": frames,
            "media": {
                "cameraUrl": source_media_rel,
                "bevUrl": annotated_media_rel,
            },
        }
        if latest:
            media = dict(latest.get("media") or {})
            if source_media_rel and not media.get("cameraUrl"):
                media["cameraUrl"] = source_media_rel
            if annotated_media_rel and not media.get("bevUrl"):
                media["bevUrl"] = annotated_media_rel
            latest["media"] = media
        (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def _layer_items(frame: Dict[str, Any], layer_type: str) -> List[Dict[str, Any]]:
    for layer in frame.get("layers") or []:
        if isinstance(layer, dict) and layer.get("type") == layer_type:
            return list(layer.get("items") or [])
    return []


def _latest_frame(frames: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not frames:
        return None
    frame = dict(frames[-1])
    frame["frameId"] = frame.get("frameId") or frame.get("index") or len(frames)
    frame["objectCount"] = len(_layer_items(frame, "objects"))
    frame["eventCount"] = len(_layer_items(frame, "events"))
    frame["objects"] = _layer_items(frame, "objects")
    frame["events"] = _layer_items(frame, "events")
    return frame


def _summarize_frames(frames: List[Dict[str, Any]]) -> Dict[str, Any]:
    objects: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    for frame in frames:
        objects.extend(_layer_items(frame, "objects"))
        events.extend(_layer_items(frame, "events"))
    counts: Dict[str, int] = {}
    for item in objects:
        key = str(item.get("type") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return {
        "totalObjects": len(objects),
        "totalEvents": len(events),
        "byType": counts,
    }
