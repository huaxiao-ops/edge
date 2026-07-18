from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite snapshot and checksum.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--manifest", default="")
    args = parser.parse_args()
    source_path = Path(args.source).resolve()
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    source = sqlite3.connect("file:%s?mode=ro" % source_path.as_posix(), uri=True)
    target = sqlite3.connect(str(output_path))
    source.backup(target, pages=16_384)
    target.execute("PRAGMA query_only = ON")
    integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
    target.close()
    source.close()
    manifest = {
        "source": str(source_path),
        "snapshot": str(output_path),
        "sizeBytes": output_path.stat().st_size,
        "sha256": sha256(output_path),
        "integrityCheck": integrity,
        "createdAt": int(time.time() * 1000),
        "durationSeconds": round(time.time() - started, 3),
        "readOnlyArchive": True,
    }
    manifest_path = Path(args.manifest).resolve() if args.manifest else output_path.with_suffix(
        output_path.suffix + ".manifest.json"
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0 if integrity == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
