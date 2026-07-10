from __future__ import annotations


def execution_to_feedback_row(command_row: dict, execution_result: dict) -> dict:
    status = execution_result.get("execution_status", "")
    return {
        "feedback_id": f"fb_{command_row.get('command_id','')}",
        "command_id": command_row.get("command_id", ""),
        "timestamp": command_row.get("timestamp", ""),
        "executor_type": execution_result.get("executor_type", ""),
        "accepted_flag": status in {"accepted", "assumed_accepted", "dry_run"},
        "rejected_reason": execution_result.get("reject_reason", ""),
        "actual_start_time_s": command_row.get("timestamp", ""),
        "actual_duration_s": command_row.get("duration_s", ""),
        "actual_speed_mps": execution_result.get("executed_speed_mps", ""),
        "executed_extension_s": execution_result.get("executed_extension_s", ""),
        "feedback_status": status,
    }

