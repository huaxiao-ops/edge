from __future__ import annotations

import importlib
import json
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SUPPORTED_DOMAINS = {"sense", "control"}
SUPPORTED_RUNNER_MODES = {"sensor-stream", "control-stream", "batch"}
REQUIRED_PLUGIN_METHODS = ("healthcheck", "start", "tick", "stop", "snapshot")


class AlgorithmManifestError(ValueError):
    pass


class AlgorithmCatalog:
    def __init__(self, root: Optional[Path] = None):
        self.root = (root or (Path(__file__).resolve().parent / "algorithm_plugins")).resolve()
        self._lock = threading.RLock()
        self._manifests: Dict[str, Dict[str, Any]] = {}
        self._plugins: Dict[str, Any] = {}
        self._errors: List[Dict[str, str]] = []
        self._last_scan: Dict[str, Any] = {}
        self.rescan()

    def rescan(self) -> Dict[str, Any]:
        candidates: Dict[str, List[Tuple[Path, Dict[str, Any]]]] = {}
        errors: List[Dict[str, str]] = []
        for path in sorted(self.root.rglob("algorithm.json")) if self.root.exists() else []:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                manifest = self._normalize_manifest(payload, path)
                candidates.setdefault(manifest["key"], []).append((path, manifest))
            except (OSError, json.JSONDecodeError, AlgorithmManifestError) as exc:
                errors.append({"path": str(path), "error": str(exc)})

        manifests: Dict[str, Dict[str, Any]] = {}
        plugins: Dict[str, Any] = {}
        for key, entries in candidates.items():
            if len(entries) != 1:
                errors.append(
                    {
                        "path": ", ".join(str(path) for path, _manifest in entries),
                        "error": "算法 key 重复：%s" % key,
                    }
                )
                continue
            path, manifest = entries[0]
            try:
                plugin = self._load_plugin(manifest)
                health = self._plugin_health(plugin)
                manifest["health"] = health
                manifest["status"] = "available" if health.get("ok") else "degraded"
                manifest["manifestPath"] = str(path)
                manifests[key] = manifest
                plugins[key] = plugin
            except (ImportError, AttributeError, TypeError, AlgorithmManifestError) as exc:
                errors.append({"path": str(path), "error": str(exc)})

        with self._lock:
            self._manifests = manifests
            self._plugins = plugins
            self._errors = errors
            self._last_scan = {
                "root": str(self.root),
                "discovered": len(candidates),
                "active": len(manifests),
                "available": len([item for item in manifests.values() if item.get("status") == "available"]),
                "degraded": len([item for item in manifests.values() if item.get("status") == "degraded"]),
                "errors": deepcopy(errors),
            }
            return deepcopy(self._last_scan)

    def list(self, domain: str = "", include_degraded: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            items = [
                deepcopy(item)
                for item in self._manifests.values()
                if (not domain or item.get("domain") == domain)
                and (include_degraded or item.get("status") == "available")
            ]
        return sorted(
            items,
            key=lambda item: (
                str(item.get("domain") or ""),
                int(item.get("order") or 100),
                str(item.get("key") or ""),
            ),
        )

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            manifest = self._manifests.get(str(key or ""))
            return deepcopy(manifest) if manifest else None

    def plugin(self, key: str) -> Any:
        with self._lock:
            return self._plugins.get(str(key or ""))

    def validate(self, key: str) -> Dict[str, Any]:
        with self._lock:
            manifest = self._manifests.get(str(key or ""))
            plugin = self._plugins.get(str(key or ""))
        if not manifest or plugin is None:
            raise AlgorithmManifestError("算法不存在或 manifest 校验失败。")
        health = self._plugin_health(plugin)
        with self._lock:
            self._manifests[key]["health"] = health
            self._manifests[key]["status"] = "available" if health.get("ok") else "degraded"
            return deepcopy(self._manifests[key])

    def report(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._last_scan)

    def task_type_options(self, domain: str) -> List[Dict[str, str]]:
        options: List[Dict[str, str]] = []
        seen = set()
        for manifest in self.list(domain, include_degraded=False):
            for item in manifest.get("taskTypes") or []:
                value = str(item.get("value") or item.get("key") or "").strip()
                label = str(item.get("label") or value).strip()
                if value and value not in seen:
                    seen.add(value)
                    options.append({"value": value, "label": label})
        return options

    def algorithm_entries(self, domain: str = "", include_degraded: bool = True) -> List[Dict[str, Any]]:
        return [self._compatibility_entry(item) for item in self.list(domain, include_degraded)]

    def _normalize_manifest(self, payload: Any, path: Path) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise AlgorithmManifestError("manifest 必须是 JSON 对象。")
        required = ("key", "version", "name", "domain", "runner")
        missing = [key for key in required if not payload.get(key)]
        if missing:
            raise AlgorithmManifestError("manifest 缺少字段：%s" % "、".join(missing))
        key = str(payload.get("key") or "").strip()
        domain = str(payload.get("domain") or "").strip()
        runner = payload.get("runner") if isinstance(payload.get("runner"), dict) else {}
        mode = str(runner.get("mode") or "").strip()
        entrypoint = str(runner.get("entrypoint") or "").strip()
        if domain not in SUPPORTED_DOMAINS:
            raise AlgorithmManifestError("domain 必须是 sense 或 control。")
        if mode not in SUPPORTED_RUNNER_MODES:
            raise AlgorithmManifestError("runner.mode 不受支持：%s" % mode)
        if ":" not in entrypoint:
            raise AlgorithmManifestError("runner.entrypoint 必须是 module:attribute。")
        task_types = []
        for item in payload.get("taskTypes") or []:
            if not isinstance(item, dict):
                continue
            value = str(item.get("value") or item.get("key") or "").strip()
            label = str(item.get("label") or value).strip()
            if value:
                task_types.append({"value": value, "label": label})
        if mode in {"sensor-stream", "control-stream"} and not task_types:
            raise AlgorithmManifestError("持续算法必须声明 taskTypes。")
        parameters = payload.get("parameters") if isinstance(payload.get("parameters"), dict) else {}
        summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
        return {
            "schemaVersion": int(payload.get("schemaVersion") or 1),
            "order": int(payload.get("order") or 100),
            "key": key,
            "version": str(payload.get("version") or "").strip(),
            "name": str(payload.get("name") or key).strip(),
            "domain": domain,
            "taskTypes": task_types,
            "runner": {"mode": mode, "entrypoint": entrypoint},
            "runnerMode": mode,
            "parameterPresets": deepcopy(parameters.get("presets") or []),
            "parameterFields": deepcopy(parameters.get("fields") or []),
            "input": str(summary.get("input") or payload.get("input") or "").strip(),
            "output": str(summary.get("output") or payload.get("output") or "").strip(),
            "metric": str(summary.get("metric") or payload.get("metric") or "").strip(),
            "features": deepcopy(payload.get("features") or []),
            "stagePoints": deepcopy(payload.get("stagePoints") or {}),
            "resultContracts": [str(item) for item in payload.get("resultContracts") or [] if str(item).strip()],
            "source": "manifest",
        }

    def _load_plugin(self, manifest: Dict[str, Any]) -> Any:
        module_name, attribute = str(manifest["runner"]["entrypoint"]).split(":", 1)
        target = getattr(importlib.import_module(module_name), attribute)
        plugin = target() if isinstance(target, type) else target()
        missing = [name for name in REQUIRED_PLUGIN_METHODS if not callable(getattr(plugin, name, None))]
        if missing:
            raise AlgorithmManifestError("插件缺少生命周期方法：%s" % "、".join(missing))
        return plugin

    def _plugin_health(self, plugin: Any) -> Dict[str, Any]:
        try:
            result = plugin.healthcheck()
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
        if isinstance(result, dict):
            return {
                "ok": bool(result.get("ok")),
                "message": str(result.get("message") or ("可用" if result.get("ok") else "健康检查失败")),
                **{key: value for key, value in result.items() if key not in {"ok", "message"}},
            }
        return {"ok": bool(result), "message": "可用" if result else "健康检查失败"}

    @staticmethod
    def _compatibility_entry(manifest: Dict[str, Any]) -> Dict[str, Any]:
        return {
            **deepcopy(manifest),
            "implementation": str((manifest.get("runner") or {}).get("entrypoint") or ""),
            "runnerMode": str((manifest.get("runner") or {}).get("mode") or ""),
        }


_DEFAULT_CATALOG: Optional[AlgorithmCatalog] = None
_DEFAULT_LOCK = threading.Lock()


def get_algorithm_catalog() -> AlgorithmCatalog:
    global _DEFAULT_CATALOG
    if _DEFAULT_CATALOG is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_CATALOG is None:
                _DEFAULT_CATALOG = AlgorithmCatalog()
    return _DEFAULT_CATALOG
