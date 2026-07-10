from __future__ import annotations

import argparse
import sys
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent
SRC = PACKAGE_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bus_priority_control.runtime import run_integrated  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run v3_03 integrated bus priority algorithm package.")
    parser.add_argument("--input-mode", choices=["sumo_online_table_loop", "sumo_online", "table_replay"], default="sumo_online_table_loop")
    parser.add_argument("--dry-run", action="store_true", help="Generate commands without real execution.")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--config", default=str(PACKAGE_ROOT / "config" / "v3_03_integrated_config.yaml"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    run_dir = run_integrated(
        input_mode=args.input_mode,
        dry_run=args.dry_run,
        max_steps=args.max_steps,
        output_dir=args.output_dir,
        config_path=args.config,
    )
    print(f"run_summary: {run_dir / 'run_summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
