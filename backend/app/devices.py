from __future__ import annotations

import json
import os
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from urllib import error as url_error
from urllib import request as url_request
from urllib.parse import quote, urljoin

from .config import PHASE_DURATIONS


class SignalController(ABC):
    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def get_device_status(self, device_id: str = "") -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def extend_green(self, device_id: str, target_phase: int, requested_seconds: int) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def get_control_mode(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def set_control_mode(self, device_id: str, mode: str) -> Dict[str, Any]:
        raise NotImplementedError


class BackendClockSignalController(SignalController):
    def __init__(self) -> None:
        self._started_at = time.monotonic()
        self._control_mode = "backend-clock"

    def get_status(self) -> Dict[str, Any]:
        total_elapsed = int(time.monotonic() - self._started_at)
        phase = self._resolve_phase(total_elapsed)
        return {
            "control_mode": self._control_mode,
            **phase,
            "lamp": self._resolve_lamp(phase["current_phase"], phase["phase_remaining"]),
            "timestamp": int(time.time()),
        }

    def get_device_status(self, device_id: str = "") -> Dict[str, Any]:
        status = self.get_status()
        return {
            "deviceId": device_id or "signal-controller",
            "status": "online",
            "source": "controller-device-layer",
            "signal": status,
            "phase": status["current_phase"],
            "lamp": status["lamp"],
            "updatedAt": status["timestamp"],
        }

    def extend_green(self, device_id: str, target_phase: int, requested_seconds: int) -> Dict[str, Any]:
        return {
            "state": "accepted_pending",
            "duration": 0,
            "message": "设备层已接受绿延请求，等待真实设备 ACK 或回放验证。",
            "receivedAt": int(time.time()),
            "deviceId": device_id or "signal-controller",
            "source": "controller-device-layer",
            "targetPhase": target_phase,
            "requestedSeconds": requested_seconds,
        }

    def get_control_mode(self) -> str:
        return self._control_mode

    def set_control_mode(self, device_id: str, mode: str) -> Dict[str, Any]:
        normalized = str(mode or "").strip() or "auto"
        if normalized not in {"auto", "manual", "flash", "all_red", "off", "backend-clock"}:
            raise ValueError("invalid control mode: %s" % normalized)
        self._control_mode = normalized
        return {
            "state": "accepted",
            "duration": 0,
            "message": "设备层已切换控制模式为 %s。" % normalized,
            "receivedAt": int(time.time()),
            "deviceId": device_id or "signal-controller",
            "source": "controller-device-layer",
            "mode": normalized,
        }

    def _resolve_phase(self, elapsed: int) -> Dict[str, Any]:
        cycle = sum(PHASE_DURATIONS)
        offset = elapsed % cycle
        cursor = 0
        for index, duration in enumerate(PHASE_DURATIONS, start=1):
            if offset < cursor + duration:
                phase_elapsed = offset - cursor
                return {
                    "current_phase": index,
                    "phase_elapsed": phase_elapsed,
                    "phase_duration": duration,
                    "phase_remaining": max(duration - phase_elapsed, 0),
                }
            cursor += duration
        return {
            "current_phase": 1,
            "phase_elapsed": 0,
            "phase_duration": PHASE_DURATIONS[0],
            "phase_remaining": PHASE_DURATIONS[0],
        }

    @staticmethod
    def _resolve_lamp(phase: int, remaining: int) -> str:
        if remaining <= 0:
            return "red"
        if remaining <= 3:
            return "yellow"
        return "green" if phase in {1, 2, 3, 4, 5, 6} else "red"


class HttpSignalController(SignalController):
    def __init__(self, base_url: str, timeout: float = 2.0) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self._last_control_mode = "external-http"

    def get_status(self) -> Dict[str, Any]:
        payload = self._request("GET", "status")
        status = payload.get("status") if isinstance(payload.get("status"), dict) else payload
        return self._normalize_signal_status(status)

    def get_device_status(self, device_id: str = "") -> Dict[str, Any]:
        safe_id = quote(device_id or "signal-controller", safe="")
        payload = self._request("GET", "signals/%s/status" % safe_id)
        status = payload.get("status") if isinstance(payload.get("status"), dict) else payload
        if "signal" in status:
            return status
        signal = self._normalize_signal_status(status.get("signal") if isinstance(status.get("signal"), dict) else status)
        return {
            "deviceId": device_id or status.get("deviceId") or "signal-controller",
            "status": status.get("status") or "online",
            "source": status.get("source") or "external-http-signal-adapter",
            "signal": signal,
            "phase": signal["current_phase"],
            "lamp": signal["lamp"],
            "updatedAt": status.get("updatedAt") or signal["timestamp"],
        }

    def extend_green(self, device_id: str, target_phase: int, requested_seconds: int) -> Dict[str, Any]:
        safe_id = quote(device_id or "signal-controller", safe="")
        payload = self._request(
            "POST",
            "signals/%s/green-extension" % safe_id,
            {
                "deviceId": device_id or "signal-controller",
                "targetPhase": target_phase,
                "requestedSeconds": requested_seconds,
            },
        )
        ack = payload.get("ack") if isinstance(payload.get("ack"), dict) else payload
        return self._normalize_ack(
            ack,
            device_id=device_id,
            fallback={
                "targetPhase": target_phase,
                "requestedSeconds": requested_seconds,
            },
        )

    def get_control_mode(self) -> str:
        try:
            payload = self._request("GET", "mode")
            mode = payload.get("mode") or payload.get("controlMode") or payload.get("control_mode")
            if mode:
                self._last_control_mode = str(mode)
        except Exception:
            pass
        return self._last_control_mode

    def set_control_mode(self, device_id: str, mode: str) -> Dict[str, Any]:
        safe_id = quote(device_id or "signal-controller", safe="")
        payload = self._request(
            "POST",
            "signals/%s/mode" % safe_id,
            {
                "deviceId": device_id or "signal-controller",
                "mode": mode,
            },
        )
        ack = payload.get("ack") if isinstance(payload.get("ack"), dict) else payload
        normalized = self._normalize_ack(ack, device_id=device_id, fallback={"mode": mode})
        if normalized.get("mode"):
            self._last_control_mode = str(normalized["mode"])
        return normalized

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        url = urljoin(self.base_url, path.lstrip("/"))
        req = url_request.Request(url, data=data, method=method.upper(), headers=headers)
        try:
            with url_request.urlopen(req, timeout=self.timeout) as response:
                text = response.read().decode("utf-8")
        except url_error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError("signal adapter HTTP %s: %s" % (exc.code, body or exc.reason))
        except url_error.URLError as exc:
            raise RuntimeError("signal adapter unavailable: %s" % exc.reason)
        if not text:
            return {}
        result = json.loads(text)
        if not isinstance(result, dict):
            raise RuntimeError("signal adapter returned non-object JSON")
        if result.get("ok") is False:
            raise RuntimeError(str(result.get("error") or "signal adapter request failed"))
        return result

    def _normalize_signal_status(self, status: Dict[str, Any]) -> Dict[str, Any]:
        signal = status if isinstance(status, dict) else {}
        current_phase = int(signal.get("current_phase") or signal.get("currentPhase") or signal.get("phase") or signal.get("phaseIndex") or 1)
        phase_elapsed = int(signal.get("phase_elapsed") or signal.get("phaseElapsed") or signal.get("elapsed") or 0)
        phase_duration = int(signal.get("phase_duration") or signal.get("phaseDuration") or signal.get("duration") or 0)
        phase_remaining = int(signal.get("phase_remaining") or signal.get("phaseRemaining") or signal.get("remaining") or 0)
        if phase_duration <= 0:
            phase_duration = PHASE_DURATIONS[current_phase - 1] if 0 < current_phase <= len(PHASE_DURATIONS) else 30
        if phase_remaining <= 0:
            phase_remaining = max(phase_duration - phase_elapsed, 0)
        return {
            "control_mode": str(signal.get("control_mode") or signal.get("controlMode") or self._last_control_mode),
            "current_phase": current_phase,
            "phase_elapsed": phase_elapsed,
            "phase_duration": phase_duration,
            "phase_remaining": phase_remaining,
            "lamp": str(signal.get("lamp") or signal.get("light") or BackendClockSignalController._resolve_lamp(current_phase, phase_remaining)),
            "timestamp": int(signal.get("timestamp") or signal.get("updatedAt") or time.time()),
        }

    def _normalize_ack(self, ack: Dict[str, Any], device_id: str, fallback: Dict[str, Any]) -> Dict[str, Any]:
        source = ack if isinstance(ack, dict) else {}
        return {
            "state": str(source.get("state") or source.get("status") or "accepted_pending"),
            "duration": int(source.get("duration") or source.get("appliedSeconds") or 0),
            "message": str(source.get("message") or source.get("detail") or "外部信号机适配器已接收命令。"),
            "receivedAt": int(source.get("receivedAt") or source.get("timestamp") or time.time()),
            "deviceId": str(source.get("deviceId") or device_id or "signal-controller"),
            "source": str(source.get("source") or "external-http-signal-adapter"),
            **fallback,
            **({"mode": source.get("mode")} if source.get("mode") else {}),
        }


_signal_controller: Optional[SignalController] = None


def get_signal_controller() -> SignalController:
    global _signal_controller
    if _signal_controller is None:
        _signal_controller = create_signal_controller_from_env()
    return _signal_controller


def create_signal_controller_from_env() -> SignalController:
    controller_type = os.environ.get("CLAWTLC_SIGNAL_CONTROLLER", "backend-clock").strip().lower()
    if controller_type in {"http", "external-http", "signal-http"}:
        base_url = os.environ.get("CLAWTLC_SIGNAL_HTTP_BASE_URL", "").strip()
        if not base_url:
            raise RuntimeError("CLAWTLC_SIGNAL_HTTP_BASE_URL is required for HTTP signal controller")
        timeout = float(os.environ.get("CLAWTLC_SIGNAL_HTTP_TIMEOUT", "2.0") or 2.0)
        return HttpSignalController(base_url, timeout=timeout)
    return BackendClockSignalController()


def reset_signal_controller() -> None:
    global _signal_controller
    _signal_controller = None
