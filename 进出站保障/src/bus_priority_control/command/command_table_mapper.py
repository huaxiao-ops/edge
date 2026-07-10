from __future__ import annotations

from dataclasses import asdict

from .control_command import ControlCommand


def command_to_table_row(command: ControlCommand, control_task_id: str = "v3_03_control_task") -> dict:
    row = asdict(command)
    row.update(
        command_id=command.source_decision_id or f"{command.start_time_s}:{command.pair_id}:{command.command_type}",
        control_task_id=control_task_id,
        timestamp=command.start_time_s,
        bus_id=command.vehicle_id,
        command_type=command.command_type,
        execution_status="pending",
    )
    return row

