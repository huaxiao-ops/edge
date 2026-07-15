from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class VehicleControlMemory:
    bus_id: str
    hold_total_s: float = 0.0
    hold_issued: bool = False
    hold_until_s: float | None = None
    speed_active: bool = False
    speed_target_mps: float | None = None
    speed_start_s: float | None = None
    speed_end_s: float | None = None
    signal_requested: bool = False
    frozen: bool = False

    def refresh(self, sim_time_s: float) -> None:
        if self.speed_active and self.speed_end_s is not None and sim_time_s >= self.speed_end_s:
            self.speed_active = False
            self.speed_target_mps = None
            self.speed_start_s = None
            self.speed_end_s = None

    def record_hold(self, sim_time_s: float, duration_s: float) -> None:
        duration = max(float(duration_s), 0.0)
        self.hold_issued = True
        self.hold_total_s += duration
        self.hold_until_s = sim_time_s + duration

    def record_speed(self, sim_time_s: float, target_speed_mps: float | None, duration_s: float) -> None:
        self.speed_active = True
        self.speed_target_mps = target_speed_mps
        self.speed_start_s = sim_time_s
        self.speed_end_s = sim_time_s + max(float(duration_s), 0.0)


@dataclass
class PairControlMemory:
    pair_id: str
    last_status: str = ""
    status_since_s: float = 0.0
    flip_count: int = 0
    controlled: bool = False
    first_control_time_s: float | None = None
    first_control_action: str = ""
    expected_headway_after_control_s: float | None = None
    baseline_headway_at_decision_s: float | None = None
    final_evaluated: bool = False
    frozen: bool = False
    vehicle_controlled_stages: set[str] = field(default_factory=set)
    last_command_attempt_s: dict[str, float] = field(default_factory=dict)
    successful_actions_by_stage: dict[str, list[str]] = field(default_factory=dict)

    def update_status(self, sim_time_s: float, status: str) -> float:
        if not self.last_status:
            self.last_status = status
            self.status_since_s = sim_time_s
            return 1.0
        if status != self.last_status:
            self.flip_count += 1
            self.last_status = status
            self.status_since_s = sim_time_s
        return max(sim_time_s - self.status_since_s + 1.0, 1.0)

    @staticmethod
    def normalize_stage(stage: str | None) -> str:
        return stage or "unknown_stage"

    def is_vehicle_stage_locked(self, stage: str | None) -> bool:
        return self.normalize_stage(stage) in self.vehicle_controlled_stages

    def mark_vehicle_stage_controlled(self, stage: str | None, action_type: str) -> None:
        stage_key = self.normalize_stage(stage)
        self.vehicle_controlled_stages.add(stage_key)
        self.successful_actions_by_stage.setdefault(stage_key, []).append(action_type)
        self.controlled = True

    def record_command_attempt(self, stage: str | None, command_type: str, sim_time_s: float) -> None:
        self.last_command_attempt_s[self._attempt_key(stage, command_type)] = sim_time_s

    def retry_ready(self, stage: str | None, command_type: str, sim_time_s: float, interval_s: float) -> bool:
        last_attempt = self.last_command_attempt_s.get(self._attempt_key(stage, command_type))
        return last_attempt is None or sim_time_s - last_attempt >= max(float(interval_s), 0.0)

    def freeze_if_terminal(self, stage: str | None) -> None:
        if self.normalize_stage(stage) == "arrived_j9_downstream_stop":
            self.frozen = True

    @classmethod
    def _attempt_key(cls, stage: str | None, command_type: str) -> str:
        return f"{cls.normalize_stage(stage)}:{command_type}"


@dataclass
class SignalCycleMemory:
    requested_cycles: set[str] = field(default_factory=set)
    pending_debt_s: float = 0.0
    debt_source_cycle: str = ""
    applied_phase_keys: set[str] = field(default_factory=set)
    last_phase: int | None = None
    cycle_sequence: int = 0

    def observe(self, signal: object) -> None:
        phase = getattr(signal, "current_phase", None)
        if phase is None:
            return
        phase = int(phase)
        if self.last_phase == 8 and phase == 0:
            self.cycle_sequence += 1
        self.last_phase = phase

    def cycle_key(self, signal: object) -> str:
        signal_id = getattr(signal, "signal_id", "J9")
        return f"{signal_id}:cycle_{self.cycle_sequence}"
