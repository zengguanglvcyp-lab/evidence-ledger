"""report.py — 从台账与 manifest 确定性渲染审计报告（可重放）。

渲染器不做任何判定；统计由明细逐条复算。
同输入重渲染除时间戳外逐字节一致。

用法：
    python report.py --workspace <dir> --audit <audit_id> [--out <path>]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import (RULES_VERSION, ElError, emit_json, force_utf8_stdio,  # noqa: E402
                    el_dir, load_ledger, read_text, sha256_text)

force_utf8_stdio()

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "pending": 3, "rejected": 4}

_SEV_MAP = {"R01": "P0", "R02": "P1", "R03": "P0", "R04": "P0",
            "R05": "P0", "R06": "P0", "R07": "P0", "R08": "P1",
            "R09": "P0", "R10": "P0"}


def compute_counts(claims: list[dict]) -> dict:
    """统计由明细复算，不得手填。"""
    counts = {"P0": [], "P1": [], "P2": [], "pending": [], "rejected": []}
    for claim in claims:
        state = (claim.get("adjudication") or {}).get("state", "pending")
        if state == "rejected":
            counts["rejected"].append(claim)
            continue
        status = claim.get("status", "pending")
        if status == "pending" or not claim.get("violations"):
            counts["pending"].append(claim)
            continue
        counts[_claim_severity(claim)].append(claim)
    return counts


def _claim_severity(claim: dict) -> str:
    severity = claim.get("severity")
    if severity in SEVERITY_ORDER:
        return severity
    rules = claim.get("violations") or []
    return min((_SEV_MAP[r] for r in rules if r in _SEV_MAP), default="P2")


def _claim_sort_key(claim):
    anchor = claim.get("anchor") or {}
    return (str(anchor.get("locator", "")), claim.get("id", ""))


def render(ledger: dict, manifest: dict, audit_id: str, generated_at: str) -> str:
    claims = ledger.get("claims", [])
    counts = compute_counts(claims)

    def short(h):
        return (h or "")[:12]

    lines = []
    lines.append("<!-- machine-readable")
    lines.append(f"profile: {ledger.get('profile', '')}")
    lines.append(f"audit_id: {audit_id}")
    lines.append(f"manuscript_sha256: {short((ledger.get('manuscript') or {}).get('sha256', ''))}")
    lines.append(f"registry_lock_sha256: {short(ledger.get('registry_lock', ''))}")
    for sev in ("P0", "P1", "P2"):
        lines.append(f"total_{sev.lower()}: {len(counts[sev])}")
    lines.append(f"total_pending: {len(counts['pending'])}")
    lines.append(f"open_p0: {len(counts['P0'])}")
    lines.append("-->")
    lines.append("")
    lines.append("# 证据审计报告")
    lines.append("")
    lines.append(f"- 审计 ID：{audit_id}")
    lines.append(f"- 档案：{ledger.get('profile', '')}　规则集：{ledger.get('ruleset', RULES_VERSION)}")
    ms_path = (ledger.get("manuscript") or {}).get("path", "")
    lines.append(f"- 稿件：{ms_path}（sha256 {short((ledger.get('manuscript') or {}).get('sha256', ''))}）")
    lines.append(f"- 登记表：{'locked' if ledger.get('registry_lock') else 'unlocked'}"
                 f"（lock sha256 {short(ledger.get('registry_lock', ''))}）")
    degraded = manifest.get("degraded", [])
    lines.append(f"- 降级标注：{'无' if not degraded else '；'.join(degraded)}")
    lines.append("- 渲染时间：" + generated_at)
    lines.append("")

    lines.append("## 摘要")
    lines.append("")
    lines.append("| 级别 | 缺陷（未关闭） | 待核 | 已驳回 |")
    lines.append("|---|---|---|---|")
    for sev in ("P0", "P1", "P2"):
        lines.append(f"| {sev} | {len(counts[sev])} | — | — |")
    lines.append(f"| 待核 | — | {len(counts['pending'])} | — |")
    lines.append(f"| 已驳回 | — | — | {len(counts['rejected'])} |")
    lines.append("")

    sections = [
        ("P0", "P0 缺陷", "结论不可辩护或可能不成立"),
        ("P1", "P1 缺陷", "需补限定/口径"),
        ("P2", "P2 事项", "登记规范与可读性"),
    ]
    for sev, title, _note in sections:
        lines.append(f"## {title}")
        lines.append("")
        if not counts[sev]:
            lines.append("（无）")
            lines.append("")
            continue
        for claim in sorted(counts[sev], key=_claim_sort_key):
            lines.extend(_render_claim(claim))

    lines.append("## 待核（不计入缺陷）")
    lines.append("")
    if counts["pending"]:
        lines.append("| ID | 规则 | 原因 | 锚点 |")
        lines.append("|---|---|---|---|")
        for claim in sorted(counts["pending"], key=_claim_sort_key):
            anchor = claim.get("anchor") or {}
            lines.append(
                f"| {claim.get('id', '')} | {','.join(claim.get('violations') or ['—'])} "
                f"| {claim.get('pending_reason') or '锚点/等级/类型待确认'} "
                f"| {anchor.get('file', '')} {anchor.get('locator', '')} |")
        lines.append("")
    else:
        lines.append("（无）")
        lines.append("")

    lines.append("## 已驳回（不再上报）")
    lines.append("")
    if counts["rejected"]:
        lines.append("| ID | 规则 | 驳回理由 | 裁决时间 |")
        lines.append("|---|---|---|---|")
        for claim in sorted(counts["rejected"], key=_claim_sort_key):
            adj = claim.get("adjudication") or {}
            lines.append(
                f"| {claim.get('id', '')} | {','.join(claim.get('violations') or ['—'])} "
                f"| {adj.get('note', '')} | {adj.get('at', '')} |")
        lines.append("")
    else:
        lines.append("（无）")
        lines.append("")

    lines.append("## 审计清单")
    lines.append("")
    scripts = manifest.get("scripts", {})
    lines.append("- 脚本版本：" + " / ".join(
        f"{k} {v}" for k, v in sorted(scripts.items())))
    lines.append(f"- 规则集：{ledger.get('ruleset', RULES_VERSION)}")
    model = manifest.get("model", {})
    lines.append(f"- 模型：{model.get('id', '')}"
                 f"（temperature={model.get('temperature', 0)}，语义段由 agent 按规则卡执行）")
    inputs = manifest.get("inputs", [])
    lines.append("- 输入哈希：" + "；".join(
        f"{i.get('path', '')}={short(i.get('sha256', ''))}" for i in inputs))
    lines.append("")
    return "\n".join(lines) + "\n"


def _render_claim(claim: dict) -> list[str]:
    anchor = claim.get("anchor") or {}
    rules = ",".join(claim.get("violations") or [])
    sev = _claim_severity(claim)
    adj = claim.get("adjudication") or {}
    state_label = {"pending": "待裁决", "confirmed": "已确认",
                   "rejected": "已驳回", "deferred": "延后"}.get(
        adj.get("state", "pending"), "待裁决")
    out = []
    out.append(f"### [{sev}][{rules}] {claim.get('id', '')}")
    out.append("")
    out.append(f"- 锚点：`{anchor.get('file', '')}` {anchor.get('locator', '')}")
    out.append(f"- 原文：\"{anchor.get('quote', '')}\"")
    out.append(f"- 状态：{claim.get('status', '')}　裁决：{state_label}"
               + (f"（{adj.get('note', '')}）" if adj.get("note") else ""))
    evidence = claim.get("evidence") or []
    if evidence:
        ev_str = "；".join(
            f"{e.get('ref', '')}（等级 {e.get('level', '?')}）" for e in evidence)
        out.append(f"- 证据：{ev_str}")
    else:
        out.append("- 证据：无（不可追溯）")
    out.append(f"- 修复建议：{claim.get('fix_hint') or '按规则卡 needed_evidence 补齐'}")
    out.append(f"- 关闭条件：{claim.get('close_condition') or '见规则卡关闭条件'}")
    out.append("")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 报告渲染（确定性）")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--audit", required=True, help="audit_id")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    workspace = Path(args.workspace)
    ledger = load_ledger(workspace)
    manifest_path = el_dir(workspace) / "audits" / args.audit / "manifest.json"
    if not manifest_path.exists():
        print(f"ERROR audit_not_found {args.audit}", file=sys.stderr)
        return 2
    manifest = json.loads(read_text(manifest_path))
    generated_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    report = render(ledger, manifest, args.audit, generated_at)
    out_path = Path(args.out) if args.out else None
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")
        sys.stdout.write(emit_json({"ok": True, "report": str(out_path),
                                    "sha256": sha256_text(report)}))
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
