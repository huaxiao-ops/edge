from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, Mapping, Optional, Protocol, Sequence


SDK_API_VERSION = "1.0"


class AlgorithmContractError(ValueError):
    pass


class AlgorithmDataUnavailable(AlgorithmContractError):
    pass


class AlgorithmDataReader(Protocol):
    def read(self, contract: str, **query: Any) -> Sequence[Mapping[str, Any]]:
        """Read records declared by the manifest dataRequirements."""


class AlgorithmOutputSink(Protocol):
    def emit(self, contract: str, payload: Mapping[str, Any], **metadata: Any) -> Mapping[str, Any]:
        """Validate and persist one manifest-declared output."""


class AlgorithmCommandBus(Protocol):
    def submit(self, command_kind: str, payload: Mapping[str, Any], **metadata: Any) -> Mapping[str, Any]:
        """Submit one idempotent command allowed by manifest permissions."""


class AlgorithmTargetResolver(Protocol):
    def resolve(self, target_key: str) -> Sequence[Mapping[str, Any]]:
        """Resolve one manifest-declared semantic target."""


class AlgorithmRealtimeReader(Protocol):
    def latest_frame(self) -> Mapping[str, Any]:
        """Read the latest authoritative scene frame without a database round trip."""

    def latest_control_tick(self) -> Mapping[str, Any]:
        """Read the latest ordered 1 Hz control frame."""


@dataclass(frozen=True)
class AlgorithmServices:
    data: Optional[AlgorithmDataReader] = None
    outputs: Optional[AlgorithmOutputSink] = None
    commands: Optional[AlgorithmCommandBus] = None
    targets: Optional[AlgorithmTargetResolver] = None
    realtime: Optional[AlgorithmRealtimeReader] = None


@dataclass
class AlgorithmRunContext(Mapping[str, Any]):
    """Stable context passed to plugin lifecycle methods.

    New plugins should use manifest, services, task, scene and runtime. The
    mapping interface and platform_store property keep current built-ins
    compatible while they are migrated away from PlatformStore internals.
    """

    raw: Mapping[str, Any]
    manifest: Mapping[str, Any] = field(default_factory=dict)
    services: AlgorithmServices = field(default_factory=AlgorithmServices)

    @classmethod
    def coerce(
        cls,
        value: "AlgorithmRunContext | Mapping[str, Any]",
        manifest: Optional[Mapping[str, Any]] = None,
    ) -> "AlgorithmRunContext":
        if isinstance(value, cls):
            return value
        raw = dict(value or {})
        service_payload = raw.get("services")
        services = service_payload if isinstance(service_payload, AlgorithmServices) else AlgorithmServices()
        resolved_manifest = manifest or raw.get("manifest") or raw.get("algorithm") or {}
        return cls(raw=raw, manifest=resolved_manifest, services=services)

    @property
    def task(self) -> Mapping[str, Any]:
        return self._mapping("task")

    @property
    def scene(self) -> Mapping[str, Any]:
        return self._mapping("scene")

    @property
    def binding(self) -> Mapping[str, Any]:
        return self._mapping("binding")

    @property
    def runtime(self) -> Mapping[str, Any]:
        return self._mapping("runtime")

    @property
    def frame(self) -> Mapping[str, Any]:
        return self._mapping("frame")

    @property
    def job(self) -> Mapping[str, Any]:
        return self._mapping("job")

    @property
    def parameters(self) -> Mapping[str, Any]:
        task_parameters = self.task.get("params")
        if isinstance(task_parameters, Mapping):
            return task_parameters
        job_parameters = self.job.get("params")
        return job_parameters if isinstance(job_parameters, Mapping) else {}

    @property
    def platform_store(self) -> Any:
        """Compatibility bridge for current built-ins, not part of the plugin contract."""

        store = self.raw.get("store")
        if store is None:
            raise RuntimeError("当前插件未获 legacyStoreAccess；请使用 context.services。")
        return store

    def callback(self, name: str) -> Any:
        return self.raw.get(name)

    def _mapping(self, name: str) -> Mapping[str, Any]:
        value = self.raw.get(name)
        return value if isinstance(value, Mapping) else {}

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.raw)

    def __len__(self) -> int:
        return len(self.raw)


class AlgorithmPlugin(ABC):
    """Base class for trusted in-process Algorithm Catalog plugins."""

    sdk_api_version = SDK_API_VERSION
    manifest: Mapping[str, Any] = {}

    def healthcheck(self) -> Dict[str, Any]:
        return {"ok": True, "message": "插件已加载", "sdkApiVersion": self.sdk_api_version}

    def validate(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        return {"ok": True, "issues": []}

    def start(self, context: AlgorithmRunContext | Mapping[str, Any]) -> Dict[str, Any]:
        return self.on_start(AlgorithmRunContext.coerce(context, self.manifest))

    def tick(self, context: AlgorithmRunContext | Mapping[str, Any]) -> Dict[str, Any]:
        return self.on_tick(AlgorithmRunContext.coerce(context, self.manifest))

    def stop(self, context: AlgorithmRunContext | Mapping[str, Any]) -> Dict[str, Any]:
        return self.on_stop(AlgorithmRunContext.coerce(context, self.manifest))

    def snapshot(self, context: AlgorithmRunContext | Mapping[str, Any]) -> Dict[str, Any]:
        return self.on_snapshot(AlgorithmRunContext.coerce(context, self.manifest))

    @abstractmethod
    def on_start(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        raise NotImplementedError

    def on_tick(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        callback = context.callback("tick")
        return callback() if callable(callback) else self.on_snapshot(context)

    def on_stop(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        callback = context.callback("stop")
        return callback() if callable(callback) else {}

    def on_snapshot(self, context: AlgorithmRunContext) -> Dict[str, Any]:
        callback = context.callback("snapshot")
        return callback() if callable(callback) else dict(context.runtime)


class SensorStreamAlgorithm(AlgorithmPlugin):
    runner_mode = "sensor-stream"


class ControlStreamAlgorithm(AlgorithmPlugin):
    runner_mode = "control-stream"


class BatchAlgorithm(AlgorithmPlugin):
    runner_mode = "batch"
