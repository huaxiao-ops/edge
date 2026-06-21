from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .algorithms import AlgorithmConfig, AlgorithmResult, ensure_default_algorithms, get_algorithm


class PerceptionEngine:
    def __init__(self, static_root: Path) -> None:
        ensure_default_algorithms()
        self.static_root = static_root
        self.results_root = static_root / "results"
        self.media_root = static_root / "media"
        self.perception_root = static_root / "perception"
        self.results_root.mkdir(parents=True, exist_ok=True)
        self._running_task_id: Optional[int] = None
        self._stop_flags: Dict[int, threading.Event] = {}
        self._threads: Dict[int, threading.Thread] = {}
        self._progress: Dict[int, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def start_task(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        task_id = int(task.get("id") or 0)
        if task_id <= 0:
            return {"ok": False, "error": "感知任务 ID 无效。"}
        with self._lock:
            if self._running_task_id == task_id:
                return {
                    "ok": True,
                    "task": {
                        "taskId": task_id,
                        "status": "running",
                        "updatedAt": time.time(),
                        "cursor": self._progress.get(task_id, (0, 0))[0],
                        "latestFrame": None,
                        "source": "perception-engine",
                    },
                }
            if self._running_task_id is not None and self._running_task_id != task_id:
                return {"ok": False, "error": "已有任务 (id=%s) 正在运行，请先停止。" % self._running_task_id}

            algo_key = str(task.get("algoKey") or "")
            algorithm = get_algorithm(algo_key) or get_algorithm("gaosubei-traffic-detect")
            if algorithm is None:
                return {"ok": False, "error": "未注册可用感知算法。"}
            input_source = self._resolve_input_source(task, scene)
            if not input_source:
                return {"ok": False, "error": "未找到数据源：%s" % ((task.get("binding") or {}).get("dataSource") or task.get("dataSource") or "")}

            output_dir = self._task_output_dir(task_id, task.get("sceneId"))
            if output_dir.exists():
                shutil.rmtree(output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)

            stop_event = threading.Event()
            self._stop_flags[task_id] = stop_event
            self._running_task_id = task_id
            self._progress[task_id] = (0, 0)
            started_at = time.time()

            def run_algorithm() -> None:
                result = AlgorithmResult(status="error", error="任务未执行。")
                try:
                    def on_progress(current: int, total: int) -> None:
                        self._progress[task_id] = (current, total)
                        if stop_event.is_set():
                            raise InterruptedError("任务被用户停止")

                    result = algorithm.run(
                        AlgorithmConfig(
                            algo_key=algo_key,
                            params=(task.get("binding") or {}).get("parameterValues") or {},
                        ),
                        input_source,
                        output_dir,
                        on_progress,
                    )
                    self._finalize_result(output_dir, task, result, started_at)
                except InterruptedError:
                    self._write_stopped_result(output_dir, task_id)
                except Exception as exc:
                    self._write_error_result(output_dir, task_id, str(exc))
                finally:
                    with self._lock:
                        if self._running_task_id == task_id:
                            self._running_task_id = None
                        self._stop_flags.pop(task_id, None)
                        self._threads.pop(task_id, None)

            thread = threading.Thread(target=run_algorithm, name="clawtlc-perception-%s" % task_id, daemon=True)
            self._threads[task_id] = thread
            thread.start()
            return {
                "ok": True,
                "task": {
                    "taskId": task_id,
                    "status": "running",
                    "startedAt": started_at,
                    "updatedAt": time.time(),
                    "cursor": 0,
                    "latestFrame": None,
                    "source": "perception-engine",
                },
            }

    def stop_task(self, task_id: int) -> Dict[str, Any]:
        with self._lock:
            stop_event = self._stop_flags.get(task_id)
            thread = self._threads.get(task_id)
        if stop_event:
            stop_event.set()
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
        return {"ok": True, "task": {"taskId": task_id, "status": "stopped", "stoppedAt": time.time()}}

    def task_status(self, task: Dict[str, Any]) -> Dict[str, Any]:
        task_id = int(task.get("id") or 0)
        result = self._read_result(task_id, task.get("sceneId"))
        running = self._running_task_id == task_id
        progress = self._progress.get(task_id, (0, 0))
        if result:
            if running:
                result["status"] = "running"
                result["frames"] = progress[0]
                result["totalFrames"] = progress[1]
                result["progressPercent"] = round(progress[0] / max(progress[1], 1) * 100, 1) if progress[1] else 0
            return {
                "taskId": task_id,
                "status": result.get("status") or ("running" if running else "done"),
                "startedAt": result.get("startedAt"),
                "stoppedAt": result.get("stoppedAt"),
                "duration": result.get("duration"),
                "frames": result.get("frames", 0),
                "totalFrames": result.get("totalFrames", 0),
                "progressPercent": result.get("progressPercent", 0),
                "cursor": result.get("frames", 0),
                "latestFrame": result.get("latestFrame"),
                "detectionSummary": result.get("detectionSummary"),
                "source": "perception-engine",
            }
        return {
            "taskId": task_id,
            "status": "running" if running else "ready",
            "frames": progress[0],
            "totalFrames": progress[1],
            "progressPercent": round(progress[0] / max(progress[1], 1) * 100, 1) if progress[1] else 0,
            "source": "perception-engine" if running else "none",
        }

    def task_results(self, task: Dict[str, Any], since: Optional[int], limit: int = 1) -> Dict[str, Any]:
        task_id = int(task.get("id") or 0)
        result = self._read_result(task_id, task.get("sceneId"))
        if not result:
            result = self._fallback_result(task)
        if not result:
            return {
                "task": self.task_status(task),
                "frames": [],
                "nextSince": since if since is not None else -1,
                "empty": True,
            }

        frames = result.get("frames_detail") or []
        frames = frames if isinstance(frames, list) else []
        start = max(0, (since if since is not None else -1) + 1)
        page = frames[start : start + max(1, min(limit, 20))]
        if not page and result.get("latestFrame"):
            page = [result["latestFrame"]]
            start = max(0, int(result.get("frames") or 1) - 1)
        next_since = start + len(page) - 1 if page else (since if since is not None else -1)
        task_snapshot = self.task_status(task)
        task_snapshot["latestFrame"] = result.get("latestFrame") or (page[-1] if page else None)
        task_snapshot["detectionSummary"] = result.get("detectionSummary")
        return {
            "task": task_snapshot,
            "frames": page,
            "nextSince": next_since,
            "empty": len(page) == 0,
        }

    def _task_output_dir(self, task_id: int, scene_id: Any = None) -> Path:
        scene_name = "scene_%s" % scene_id if scene_id not in (None, "") else "scene_default"
        return self.results_root / scene_name / ("task_%s" % task_id)

    def _read_result(self, task_id: int, scene_id: Any = None) -> Optional[Dict[str, Any]]:
        path = self._task_output_dir(task_id, scene_id) / "result.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        self._fix_media_urls(data, self._result_url_prefix(task_id, scene_id))
        return data

    def _result_url_prefix(self, task_id: int, scene_id: Any = None) -> str:
        scene_name = "scene_%s" % scene_id if scene_id not in (None, "") else "scene_default"
        return "/results/%s/task_%s/" % (scene_name, task_id)

    def _resolve_input_source(self, task: Dict[str, Any], scene: Optional[Dict[str, Any]]) -> str:
        binding = task.get("binding") if isinstance(task.get("binding"), dict) else {}
        data_source = str(task.get("dataSource") or binding.get("dataSource") or task.get("dataSummary") or "")
        for source in (scene or {}).get("dataSources") or []:
            if data_source in {str(source.get("id") or ""), str(source.get("name") or "")}:
                endpoint = str(source.get("endpoint") or "").strip()
                if endpoint:
                    endpoint_path = self.static_root / endpoint.lstrip("/").replace("/", "\\")
                    if endpoint_path.is_file():
                        return str(endpoint_path)
        scene_name = str((scene or {}).get("name") or task.get("sceneName") or "")
        text = "%s %s" % (data_source, scene_name)
        mapping = [
            ("高苏北", "gaosubei-flow"),
            ("路侧", "roadside-flow"),
            ("无人机平台", "uav-flow"),
            ("无人机", "uav-flow"),
            ("平台", "platform-flow"),
            ("雷视", "platform-flow"),
            ("离线", "platform-flow"),
        ]
        subdir = "platform-flow"
        for key, value in mapping:
            if key in text:
                subdir = value
                break
        media_dir = self.media_root / subdir
        if not media_dir.is_dir():
            return ""
        preferred = media_dir / "camera-feed.mp4"
        if preferred.is_file():
            return str(preferred)
        candidates = sorted(media_dir.glob("*.mp4")) or sorted(media_dir.glob("*.jpg")) or sorted(media_dir.glob("*.png"))
        return str(candidates[0]) if candidates else ""

    def _fallback_result(self, task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        frame_file = self._fallback_frame_file(task)
        path = self.perception_root / frame_file
        if not path.is_file():
            return None
        try:
            frames = list((json.loads(path.read_text(encoding="utf-8")).get("frames") or []))
        except (OSError, json.JSONDecodeError):
            return None
        self._fix_frames_media(frames)
        latest = dict(frames[0]) if frames else None
        return {
            "taskId": task.get("id"),
            "status": "done",
            "algorithm": frame_file.replace(".json", ""),
            "frames": len(frames),
            "totalFrames": len(frames),
            "progressPercent": 100,
            "detectionSummary": self._summarize_frames(frames),
            "frames_detail": frames,
            "latestFrame": latest,
            "media": latest.get("media", {}) if latest else {},
        }

    def _fallback_frame_file(self, task: Dict[str, Any]) -> str:
        text = "%s %s %s" % (task.get("algoKey") or "", task.get("dataSummary") or "", task.get("sceneName") or "")
        if "无人机" in text or "drone" in text.lower() or "uav" in text.lower():
            return "uav-platform-frames.json"
        if "roadside" in text.lower() or "路侧" in text:
            return "roadside-video-frames.json"
        if "高苏北" in text or "gaosubei" in text.lower():
            return "gaosubei-frames.json"
        return "platform-flow-frames.json"

    def _fix_media_urls(self, data: Dict[str, Any], url_prefix: str) -> None:
        def to_url(value: Any) -> str:
            text = str(value or "").strip()
            if not text or text.startswith("http://") or text.startswith("https://") or text.startswith("data:"):
                return text
            if text.startswith("/"):
                return text
            if "media/" in text:
                rel = text.split("media/", 1)[-1]
                if "/" in rel:
                    return "/" + text.lstrip("/")
                return url_prefix + "media/" + rel
            return url_prefix + text

        for media in [data.get("media"), (data.get("latestFrame") or {}).get("media")]:
            if isinstance(media, dict):
                for key in ["cameraUrl", "bevUrl", "annotatedUrl"]:
                    if key in media:
                        media[key] = to_url(media.get(key))
        for frame in data.get("frames_detail") or []:
            media = frame.get("media") if isinstance(frame, dict) else None
            if isinstance(media, dict):
                for key in ["cameraUrl", "bevUrl"]:
                    if key in media:
                        media[key] = to_url(media.get(key))

    def _fix_frames_media(self, frames: List[Dict[str, Any]]) -> None:
        for frame in frames:
            media = frame.get("media") if isinstance(frame, dict) else None
            if not isinstance(media, dict):
                continue
            for key in ["cameraUrl", "bevUrl"]:
                value = str(media.get(key) or "")
                if value and not value.startswith("/") and not value.startswith("http"):
                    media[key] = "/" + value if value.startswith("media/") else "/media/" + value

    def _finalize_result(self, output_dir: Path, task: Dict[str, Any], result: AlgorithmResult, started_at: float) -> None:
        path = output_dir / "result.json"
        data: Dict[str, Any] = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        data.update(
            {
                "taskId": task.get("id"),
                "status": result.status,
                "startedAt": started_at,
                "stoppedAt": time.time(),
                "duration": round(result.duration_seconds, 3),
                "algorithm": result.algo_name or task.get("algoKey") or "",
                "config": (task.get("binding") or {}).get("parameterValues") or {},
                "dataSource": (task.get("binding") or {}).get("dataSource") or task.get("dataSource") or "",
                "frames": result.frames or data.get("frames", 0),
                "totalFrames": result.frames or data.get("totalFrames", 0),
                "progressPercent": 100 if result.status == "done" else data.get("progressPercent", 0),
                "detectionSummary": result.detection_summary or data.get("detectionSummary") or {},
                "error": result.error,
            }
        )
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_stopped_result(self, output_dir: Path, task_id: int) -> None:
        data = self._safe_existing_result(output_dir)
        data.update({"taskId": task_id, "status": "done", "stoppedAt": time.time(), "stoppedEarly": True})
        (output_dir / "result.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_error_result(self, output_dir: Path, task_id: int, message: str) -> None:
        data = {"taskId": task_id, "status": "error", "error": message, "stoppedAt": time.time(), "frames": 0, "totalFrames": 0}
        (output_dir / "result.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _safe_existing_result(self, output_dir: Path) -> Dict[str, Any]:
        path = output_dir / "result.json"
        if not path.is_file():
            return {}
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return {}

    def _summarize_frames(self, frames: List[Dict[str, Any]]) -> Dict[str, Any]:
        objects: List[Dict[str, Any]] = []
        events: List[Dict[str, Any]] = []
        for frame in frames:
            for layer in frame.get("layers") or []:
                if layer.get("type") == "objects":
                    objects.extend(layer.get("items") or [])
                if layer.get("type") == "events":
                    events.extend(layer.get("items") or [])
        counts: Dict[str, int] = {}
        for item in objects:
            key = str(item.get("type") or "unknown")
            counts[key] = counts.get(key, 0) + 1
        return {"totalObjects": len(objects), "totalEvents": len(events), "byType": counts}
