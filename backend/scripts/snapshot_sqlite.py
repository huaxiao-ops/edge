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
    parser.add_argument("--reuse-existing", action="store_true")
    parser.add_argument("--full-integrity-check", action="store_true")
    args = parser.parse_args()
    source_path = Path(args.source).resolve()
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    if not args.reuse_existing:
        source = sqlite3.connect("file:%s?mode=ro" % source_path.as_posix(), uri=True)
        target = sqlite3.connect(str(output_path))
        source.backup(target, pages=16_384)
        target.close()
        source.close()
    elif not output_path.is_file():
        raise SystemExit("--reuse-existing 指定的快照文件不存在。")
    target = sqlite3.connect("file:%s?mode=ro" % output_path.as_posix(), uri=True)
    check_name = "integrity_check" if args.full_integrity_check else "quick_check"
    integrity = target.execute("PRAGMA %s" % check_name).fetchone()[0]
    target.close()
    manifest = {
        "source": str(source_path),
        "snapshot": str(output_path),
        "sizeBytes": output_path.stat().st_size,
        "sha256": sha256(output_path),
        "integrityCheck": integrity,
        "integrityCheckMode": check_name,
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
