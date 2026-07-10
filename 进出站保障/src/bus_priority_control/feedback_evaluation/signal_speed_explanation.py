from __future__ import annotations

from pathlib import Path


def write_signal_speed_explanation(path: Path) -> None:
    path.write_text(
        "# signal_speed_explanation\n\n"
        "偏晚控制优先级为 signal+speed -> signal only -> late speed-only -> monitor_only。\n\n"
        "speed-only 只作为固定绿延不可行、不需要或协议失败后的降级，不是信号主控替代；速度域保持 30-40 km/h，未使用超过 40 km/h 的速度。\n",
        encoding="utf-8",
    )
