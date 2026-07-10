from __future__ import annotations


class FieldDeviceInputAdapterStub:
    """Future adapter for OBU/RSU/radar-video/MEC/signal-controller inputs."""

    def step(self) -> dict:
        raise NotImplementedError("Field device inputs should be mapped to perceived_* tables before control.")

