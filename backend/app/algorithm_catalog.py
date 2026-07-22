from __future__ import annotations

import importlib
import json
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from .algorithm_sdk import SDK_API_VERSION, AlgorithmPlugin
from .algorithm_services import PLATFORM_DATA_CONTRACTS, PLATFORM_OUTPUT_CONTRACTS


SUPPORTED_DOMAINS = {"sense", "control", "computer"}
SUPPORTED_RUNNER_MODES = {"sensor-stream", "control-stream", "batch"}
REQUIRED_PLUGIN_METHODS = ("healthcheck", "start", "tick", "stop", "snapshot")
LEGACY_STORE_PLUGIN_KEYS = {
    "sumo-object-perception",
    "sumo-event-perception",
    "sumo-state-perception",
    "station-priority-control",
    "section-priority-control",
}


class AlgorithmManifestError(ValueError):
    pass


class AlgorithmCatalog:
    def __init__(self, root: Optional[Path] = None):
        self.root = (root or (Path(__file__).resolve().parent / "algorithm_plugins")).resolve()
        packaged_schema = Path(__file__).resolve().parent / "algorithm_plugins" / "algorithm.schema.json"
        local_schema = self.root / "algorithm.schema.json"
        self.schema_path = local_schema if local_schema.is_file() else packaged_schema
        self._schema_validator = self._load_schema_validator()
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
                self._validate_schema(payload)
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

    def schema_document(self) -> Dict[str, Any]:
        try:
            return json.loads(self.schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise AlgorithmManifestError("算法 manifest schema 无法读取：%s" % exc) from exc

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
        key = str(payload.get("key") or "").strip()
        domain = str(payload.get("domain") or "").strip()
        runner = payload.get("runner") if isinstance(payload.get("runner"), dict) else {}
        mode = str(runner.get("mode") or "").strip()
        entrypoint = str(runner.get("entrypoint") or "").strip()
        if domain not in SUPPORTED_DOMAINS:
            raise AlgorithmManifestError("domain 必须是 sense、control 或 computer。")
        if mode not in SUPPORTED_RUNNER_MODES:
            raise AlgorithmManifestError("runner.mode 不受支持：%s" % mode)
        if bool(runner.get("legacyStoreAccess")) and key not in LEGACY_STORE_PLUGIN_KEYS:
            raise AlgorithmManifestError(
                "legacyStoreAccess 仅保留给平台内置迁移算法；新插件必须使用 context.services。"
            )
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
        self._validate_parameter_schema(parameters)
        summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
        data_requirements = deepcopy(payload.get("dataRequirements") or [])
        targets = deepcopy(payload.get("targets") or [])
        outputs = deepcopy(payload.get("outputs") or [])
        permissions = deepcopy(payload.get("permissions") or {"readContracts": [], "commandKinds": []})
        self._validate_contract_links(data_requirements, targets, outputs, permissions)
        renderers = [
            str(item.get("renderer") or "")
            for item in outputs
            if isinstance(item, dict) and str(item.get("renderer") or "") not in {"", "none"}
        ]
        return {
            "schemaVersion": int(payload.get("schemaVersion") or 2),
            "order": int(payload.get("order") or 100),
            "key": key,
            "version": str(payload.get("version") or "").strip(),
            "name": str(payload.get("name") or key).strip(),
            "description": str(payload.get("description") or "").strip(),
            "domain": domain,
            "tags": [str(item) for item in payload.get("tags") or [] if str(item).strip()],
            "taskTypes": task_types,
            "runner": deepcopy(runner),
            "runnerMode": mode,
            "parameterPresets": deepcopy(parameters.get("presets") or []),
            "parameterFields": deepcopy(parameters.get("fields") or []),
            "parameterSchema": deepcopy(parameters.get("schema") or {}),
            "dataRequirements": data_requirements,
            "targets": targets,
            "outputs": outputs,
            "decisionStrategies": deepcopy(payload.get("decisionStrategies") or []),
            "evaluation": deepcopy(payload.get("evaluation") or {}),
            "permissions": permissions,
            "input": str(summary.get("input") or payload.get("input") or "").strip(),
            "target": str(summary.get("target") or "").strip(),
            "output": str(summary.get("output") or payload.get("output") or "").strip(),
            "metric": str(summary.get("metric") or payload.get("metric") or "").strip(),
            "features": deepcopy(payload.get("features") or []),
            "stagePoints": deepcopy(payload.get("stagePoints") or {}),
            "resultContracts": list(dict.fromkeys(renderers)),
            "source": "manifest",
        }

    def _load_plugin(self, manifest: Dict[str, Any]) -> Any:
        module_name, attribute = str(manifest["runner"]["entrypoint"]).split(":", 1)
        target = getattr(importlib.import_module(module_name), attribute)
        plugin = target() if isinstance(target, type) else target()
        if not isinstance(plugin, AlgorithmPlugin):
            raise AlgorithmManifestError(
                "插件入口必须继承 SensorStreamAlgorithm、ControlStreamAlgorithm 或 BatchAlgorithm。"
            )
        missing = [name for name in REQUIRED_PLUGIN_METHODS if not callable(getattr(plugin, name, None))]
        if missing:
            raise AlgorithmManifestError("插件缺少生命周期方法：%s" % "、".join(missing))
        plugin_api_version = str(getattr(plugin, "sdk_api_version", "") or "")
        manifest_api_version = str((manifest.get("runner") or {}).get("sdkApiVersion") or "")
        if plugin_api_version != manifest_api_version or plugin_api_version != SDK_API_VERSION:
            raise AlgorithmManifestError(
                "插件 SDK 版本不兼容：manifest=%s，plugin=%s，platform=%s"
                % (manifest_api_version or "-", plugin_api_version or "-", SDK_API_VERSION)
            )
        plugin_mode = str(getattr(plugin, "runner_mode", "") or "")
        if plugin_mode and plugin_mode != str((manifest.get("runner") or {}).get("mode") or ""):
            raise AlgorithmManifestError(
                "插件 runner mode 不匹配：manifest=%s，plugin=%s"
                % ((manifest.get("runner") or {}).get("mode"), plugin_mode)
            )
        plugin.manifest = deepcopy(manifest)
        return plugin

    def _load_schema_validator(self) -> Draft202012Validator:
        try:
            schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            return Draft202012Validator(schema)
        except (OSError, json.JSONDecodeError, SchemaError) as exc:
            raise AlgorithmManifestError("算法 manifest schema 无法加载：%s" % exc) from exc

    def _validate_schema(self, payload: Any) -> None:
        errors = sorted(
            self._schema_validator.iter_errors(payload),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        )
        if not errors:
            return
        error: ValidationError = errors[0]
        path = ".".join(str(part) for part in error.absolute_path) or "$"
        raise AlgorithmManifestError("manifest schema 校验失败 [%s]：%s" % (path, error.message))

    @staticmethod
    def _validate_contract_links(
        data_requirements: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
        outputs: List[Dict[str, Any]],
        permissions: Dict[str, Any],
    ) -> None:
        data_keys = [str(item.get("key") or "") for item in data_requirements if isinstance(item, dict)]
        target_keys = [str(item.get("key") or "") for item in targets if isinstance(item, dict)]
        output_keys = [str(item.get("key") or "") for item in outputs if isinstance(item, dict)]
        if len(data_keys) != len(set(data_keys)):
            raise AlgorithmManifestError("dataRequirements.key 不能重复。")
        if len(target_keys) != len(set(target_keys)):
            raise AlgorithmManifestError("targets.key 不能重复。")
        if len(output_keys) != len(set(output_keys)):
            raise AlgorithmManifestError("outputs.key 不能重复。")
        declared_reads = {
            str(item.get("contract") or "")
            for item in data_requirements
            if isinstance(item, dict) and item.get("contract")
        }
        permitted_reads = {str(item) for item in permissions.get("readContracts") or []}
        missing_permissions = sorted(declared_reads - permitted_reads)
        if missing_permissions:
            raise AlgorithmManifestError(
                "permissions.readContracts 缺少数据契约：%s" % "、".join(missing_permissions)
            )
        unsupported_reads = sorted(declared_reads - PLATFORM_DATA_CONTRACTS)
        if unsupported_reads:
            raise AlgorithmManifestError(
                "平台尚未提供输入数据契约：%s" % "、".join(unsupported_reads)
            )
        declared_outputs = {
            str(item.get("contract") or "")
            for item in outputs
            if isinstance(item, dict) and item.get("contract")
        }
        unsupported_outputs = sorted(declared_outputs - PLATFORM_OUTPUT_CONTRACTS)
        if unsupported_outputs:
            raise AlgorithmManifestError(
                "平台尚未提供输出数据契约：%s" % "、".join(unsupported_outputs)
            )
        for section_name, items in (("dataRequirements", data_requirements), ("outputs", outputs)):
            for item in items:
                payload_schema = item.get("payloadSchema") if isinstance(item, dict) else None
                if not isinstance(payload_schema, dict):
                    continue
                try:
                    Draft202012Validator.check_schema(payload_schema)
                except SchemaError as exc:
                    raise AlgorithmManifestError(
                        "%s.%s.payloadSchema 不是有效 JSON Schema：%s"
                        % (section_name, item.get("key") or "-", exc.message)
                    ) from exc

    @staticmethod
    def _validate_parameter_schema(parameters: Dict[str, Any]) -> None:
        schema = parameters.get("schema") if isinstance(parameters.get("schema"), dict) else {}
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise AlgorithmManifestError("parameters.schema 不是有效 JSON Schema：%s" % exc.message) from exc
        validator = Draft202012Validator(schema)
        for preset in parameters.get("presets") or []:
            if not isinstance(preset, dict):
                continue
            errors = sorted(
                validator.iter_errors(preset.get("defaults") or {}),
                key=lambda item: tuple(str(part) for part in item.absolute_path),
            )
            if not errors:
                continue
            error = errors[0]
            path = ".".join(str(part) for part in error.absolute_path) or "$"
            raise AlgorithmManifestError(
                "参数预设 %s 校验失败 [%s]：%s"
                % (preset.get("key") or "-", path, error.message)
            )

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
