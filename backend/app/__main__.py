from __future__ import annotations

import argparse
import os

from .main import create_app
from .runtime_processes import run_role


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ClawTLC platform runtime.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=5010, type=int)
    parser.add_argument("--debug", action="store_true")
    parser.add_argument(
        "--role",
        choices=["api", "scheduler", "scene-runner", "persister"],
        default=os.getenv("CLAWTLC_PROCESS_ROLE", "api"),
    )
    parser.add_argument("--runner-slot", default=int(os.getenv("CLAWTLC_RUNNER_SLOT", "0") or 0), type=int)
    args = parser.parse_args()

    os.environ["CLAWTLC_PROCESS_ROLE"] = args.role
    app = create_app()
    if args.role in {"scheduler", "scene-runner", "persister"}:
        run_role(app.config["PLATFORM_STORE"], args.role, args.runner_slot)
        return
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)


if __name__ == "__main__":
    main()
