"""hash_audit.py — provenance / lock / 只读校验（确定性）。

用法：
    python hash_audit.py --workspace <dir> --check provenance|lock|readonly
    python hash_audit.py --workspace <dir> --snapshot <baseline.json>   # 生成只读基线

退出码：0 通过；3 校验失败（只读被破坏）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import (ElError, emit_json, force_utf8_stdio, read_registry,  # noqa: E402
                    read_text, sha256_file, sha256_text)

force_utf8_stdio()


def _el_dir(workspace: Path) -> Path:
    return workspace / ".evidence-ledger"


def check_provenance(workspace: Path) -> dict:
    from elcore import load_provenance
    prov = load_provenance(workspace)
    failures = []
    for f in prov.get("files", []):
        p = workspace / f["path"]
        if not p.exists():
            failures.append({"path": f["path"], "error": "missing"})
            continue
        actual = sha256_file(p)
        if actual != f.get("sha256"):
            failures.append({"path": f["path"], "error": "hash_mismatch",
                             "expected": f.get("sha256"), "actual": actual})
    return {"ok": not failures, "failures": failures,
            "files_checked": len(prov.get("files", []))}


def check_lock(workspace: Path) -> dict:
    lock_path = _el_dir(workspace) / "numbers.lock.json"
    if not lock_path.exists():
        return {"ok": True, "skipped": "no_lock", "failures": []}
    lock = json.loads(read_text(lock_path))
    registry = read_registry(workspace)
    failures = []
    locked = {e["number_id"]: e for e in lock.get("entries", [])}
    for row in registry:
        entry = locked.get(row["number_id"])
        if entry is None:
            failures.append({"number_id": row["number_id"],
                             "error": "not_in_lock"})
            continue
        row_hash = sha256_text(
            json.dumps(row, ensure_ascii=False, sort_keys=True))
        if row_hash != entry.get("row_sha256"):
            failures.append({"number_id": row["number_id"],
                             "error": "row_hash_mismatch",
                             "hint": "登记表被手改且未升版本（R09）"})
    return {"ok": not failures, "failures": failures,
            "lock_version": lock.get("version"),
            "locked_count": len(locked), "registry_count": len(registry)}


def snapshot(workspace: Path, out_path: Path) -> dict:
    """生成只读基线快照（稿件+数据文件哈希）。"""
    from elcore import load_provenance
    prov = load_provenance(workspace)
    entries = {}
    for f in prov.get("files", []):
        p = workspace / f["path"]
        if p.exists():
            entries[f["path"]] = sha256_file(p)
    payload = {"files": entries}
    out_path.write_text(emit_json(payload), encoding="utf-8")
    return payload


def check_readonly(workspace: Path, baseline_path: Path) -> dict:
    baseline = json.loads(read_text(baseline_path))
    failures = []
    for rel, expected in baseline.get("files", {}).items():
        p = workspace / rel
        if not p.exists():
            failures.append({"path": rel, "error": "missing"})
        elif sha256_file(p) != expected:
            failures.append({"path": rel, "error": "modified"})
    return {"ok": not failures, "failures": failures,
            "files_checked": len(baseline.get("files", {}))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 哈希审计（确定性）")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--check", choices=["provenance", "lock", "readonly"])
    parser.add_argument("--snapshot", default=None, help="生成基线快照到该路径")
    parser.add_argument("--baseline", default=None, help="只读对比基线快照路径")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace)
    if args.snapshot:
        payload = snapshot(workspace, Path(args.snapshot))
        sys.stdout.write(emit_json({"ok": True, "snapshot": args.snapshot,
                                    "files": len(payload["files"])}))
        return 0
    if args.check == "provenance":
        payload = check_provenance(workspace)
    elif args.check == "lock":
        payload = check_lock(workspace)
    elif args.check == "readonly":
        if not args.baseline:
            print("ERROR readonly 需要 --baseline", file=sys.stderr)
            return 2
        payload = check_readonly(workspace, Path(args.baseline))
    else:
        print("ERROR 需要 --check 或 --snapshot", file=sys.stderr)
        return 2
    sys.stdout.write(emit_json(payload))
    return 0 if payload.get("ok") else 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
