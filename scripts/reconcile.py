"""reconcile.py — 稿件数字 ↔ 登记表对账 + R03/R04 可判定部分（确定性）。

用法：
    python reconcile.py --workspace <dir> --extraction <extraction_numbers.json> --out <reconcile.json>

输出：
- 逐抽取数字：matched / mismatched / unregistered（附候选登记条目）
- R03 可判定部分：同名指标多套 definition/denominator/base_year（登记表内部冲突）
- R09 未登记计数
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import (ElError, emit_json, force_utf8_stdio, parse_value,  # noqa: E402
                    read_registry, registry_path)

force_utf8_stdio()


def _value_matches(extracted, entry_value: str) -> bool:
    pv = parse_value(entry_value)
    if pv is None or extracted.get("value_num") is None:
        return False
    x = extracted["value_num"]
    kind, a, b = pv
    if kind == "num":
        return abs(x - a) < 1e-9
    return a - 1e-9 <= x <= b + 1e-9


def reconcile(extraction: dict, registry: list[dict]) -> dict:
    active = [r for r in registry if r.get("status") == "active"]
    results = []
    counts = {"matched": 0, "mismatched": 0, "unregistered": 0}
    for num in extraction.get("numbers", []):
        matched_ids = [r["number_id"] for r in active
                       if _value_matches(num, r.get("value", ""))]
        if matched_ids:
            status = "matched"
            counts["matched"] += 1
        elif num.get("metric_hint"):
            # 确定性阶段仅在 agent 提供 metric_hint 时可判 mismatch：
            # 同名指标在登记表存在但值不同 → 稿件数值与登记表不一致（R09/矛盾）
            same_metric = [r for r in active
                           if r.get("metric_name") == num["metric_hint"]]
            if same_metric:
                status = "mismatched"
                counts["mismatched"] += 1
                matched_ids = [r["number_id"] for r in same_metric][:5]
            else:
                status = "unregistered"
                counts["unregistered"] += 1
        else:
            # 无指标归属信息：确定性阶段不猜，记未登记（R09）
            status = "unregistered"
            counts["unregistered"] += 1
        results.append({
            "local_id": num.get("local_id"),
            "file": num.get("file"),
            "line": num.get("line"),
            "value_raw": num.get("value_raw"),
            "status": status,
            "entries": matched_ids,
        })

    r03_conflicts = _registry_conflicts(active)
    return {
        "summary": counts,
        "numbers": results,
        "r03_registry_conflicts": r03_conflicts,
        "r09_unregistered": counts["unregistered"],
        "registry_size": len(registry),
        "active_size": len(active),
    }


def _registry_conflicts(active: list[dict]) -> list[dict]:
    """R03 可判定部分：同名指标出现多套口径；R04：同名指标多版本。"""
    by_metric = {}
    for r in active:
        by_metric.setdefault(r.get("metric_name", ""), []).append(r)
    conflicts = []
    for metric, rows in sorted(by_metric.items()):
        if len(rows) < 2:
            continue
        defs = {(r.get("definition", ""), r.get("denominator", ""),
                 r.get("base_year", "")) for r in rows}
        if len(defs) > 1:
            conflicts.append({
                "metric_name": metric,
                "entries": [r["number_id"] for r in rows],
                "distinct_definitions": sorted(
                    {"definition=" + r.get("definition", "") +
                     "; denominator=" + r.get("denominator", "") +
                     "; base_year=" + r.get("base_year", "") for r in rows}),
                "rule": "R03",
            })
        versions = {r.get("frozen_version", "") for r in rows}
        if len(versions) > 1:
            conflicts.append({
                "metric_name": metric,
                "entries": [r["number_id"] for r in rows],
                "distinct_frozen_versions": sorted(versions),
                "rule": "R04",
                "note": "同名指标存在多版本；是否构成混表由语义段结合上下文判定",
            })
    return conflicts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 数字对账（确定性）")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--extraction", required=True, help="extraction_numbers.json 路径")
    parser.add_argument("--out", required=True, help="reconcile.json 输出路径")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace)
    extraction = json.loads(Path(args.extraction).read_text(encoding="utf-8"))
    registry = read_registry(workspace)
    if not registry_path(workspace).exists():
        print("WARN no_registry: 全部数字将记为 R09 未登记", file=sys.stderr)
    payload = reconcile(extraction, registry)
    Path(args.out).write_text(emit_json(payload), encoding="utf-8")
    sys.stdout.write(emit_json({
        "ok": True,
        "summary": payload["summary"],
        "r03_registry_conflicts": len(payload["r03_registry_conflicts"]),
    }))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
