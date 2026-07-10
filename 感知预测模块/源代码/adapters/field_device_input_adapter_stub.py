from __future__ import annotations


class FieldDeviceInputAdapterStub:
    """Reserved adapter for OBU + radar-video + RSU/MEC + signal controller data.

    It will map field messages to the canonical VehicleState, LaneState, SignalState,
    and StationState structures. This stage intentionally does not connect to live
    field devices.
    """

    def snapshots(self):
        raise NotImplementedError("Field-device live input is reserved for later integration.")

