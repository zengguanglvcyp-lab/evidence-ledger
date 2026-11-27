"""el.py — evidence-ledger 命令入口与流水线编排。

意图：init / lock / audit / finalize / diff / report / adjudicate / verify
- 只写 <workspace>/.evidence-ledger/（写路径白名单）
- 原稿只读；运行前后哈希校验
- 退出码：0 成功；2 输入不满足；3 只读/写路径失败；4 版本不兼容

audit 分三段：
  段1（本命令）：确定性抽取+对账 → audits/<id>/extraction_numbers.json、reconcile.json、manifest
  段2（agent）：语义抽取与规则判定 → extraction.json、semantic.jsonl（契约见 references/workflow.md）
  段3（finalize 命令）：R00 锚点自检 → 台账更新、报告渲染
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reconcile  # noqa: E402
import scan_numbers  # noqa: E402
from elcore import (RULES_VERSION, RULE_SEVERITY, SCRIPT_VERSION,  # noqa: E402
                    ElError, dump_yaml, el_dir, empty_registry_text, emit_json,
                    force_utf8_stdio, level_ids, load_ledger,
                    load_profile_locked, load_provenance, now_iso, parse_yaml,
                    quote_hash, read_registry, read_text, rel_posix,
                    require_init, resolve_anchor_in_text, save_ledger,
                    save_provenance, sha256_file, sha256_text,
                    validate_extraction_entry, validate_semantic_line,
                    validate_profile, write_text)

force_utf8_stdio()

SUPPORTED_SUFFIXES = {".md", ".markdown", ".tex"}
DOCX_HINT = "docx 不在 MVP 范围：请先转换 pandoc paper.docx -o paper.md"


def _el_path(workspace: Path, *parts: str) -> Path:
    """写路径白名单：只允许落在 .evidence-ledger/ 下。"""
    root = el_dir(workspace).resolve()
    target = root.joinpath(*parts).resolve()
    if not str(target).startswith(str(root)):
        raise ElError(f"写路径越界：{target}", 3)
    return target


# ---------------------------------------------------------------- init

def cmd_init(args) -> int:
    workspace = Path(args.workspace).resolve()
    if not workspace.exists():
        raise ElError(f"工作区不存在：{workspace}", 2)
    profile_file = _resolve_profile(workspace, args.profile)
    profile = parse_yaml(read_text(profile_file))
    validate_profile(profile)

    d = el_dir(workspace)
    if (d / "provenance.yaml").exists() and not args.force:
        raise ElError("工作区已初始化（如需重建请加 --force）", 2)
    d.mkdir(parents=True, exist_ok=True)
    (d / "audits").mkdir(exist_ok=True)
    (d / "reports").mkdir(exist_ok=True)

    # 登记工作区内的稿件/数据文件（跳过 .evidence-ledger 自身）
    files = []
    for path in sorted(workspace.rglob("*")):
        if not path.is_file():
            continue
        rel = rel_posix(path, workspace)
        if rel.startswith(".evidence-ledger/"):
            continue
        suffix = path.suffix.lower()
        if suffix in SUPPORTED_SUFFIXES:
            role = "manuscript"
        elif suffix == ".csv" and path.name != "numbers.csv":
            role = "data"
        elif suffix == ".csv":
            continue  # 登记表本身不进 provenance
        elif suffix in (".yaml", ".yml", ".json") and ("prereg" in rel or "threshold" in rel):
            role = "prereg"
        else:
            role = "other"
        files.append({
            "path": rel, "role": role,
            "sha256": sha256_file(path), "size": path.stat().st_size,
            "mtime": datetime.fromtimestamp(
                path.stat().st_mtime).isoformat(timespec="seconds"),
            "encoding": "utf-8", "imported_at": now_iso(),
        })

    prov = {"version": 1, "created_at": now_iso(), "files": files}
    save_provenance(workspace, prov)

    profile_lock = {
        "id": profile["id"], "version": profile["version"],
        "source": rel_posix(profile_file, workspace),
        "locked_at": now_iso(), "ruleset": RULES_VERSION,
    }
    write_text(d / "profile.lock", dump_yaml(profile_lock))

    registry = d / "numbers.csv"
    if not registry.exists():
        registry.write_text(empty_registry_text(), encoding="utf-8")

    ledger = {
        "ledger_version": 1,
        "profile": f"{profile['id']}@{profile['version']}",
        "ruleset": RULES_VERSION,
        "manuscript": {"path": "", "sha256": ""},
        "registry_lock": "",
        "claims": [],
    }
    save_ledger(workspace, ledger)
    sys.stdout.write(emit_json({
        "ok": True, "profile": profile["id"],
        "files_registered": len(files),
        "evidence_levels": level_ids(profile),
        "note": "请编辑 .evidence-ledger/numbers.csv 登记正式数字后运行 lock",
    }))
    return 0


def _resolve_profile(workspace: Path, profile_id: str) -> Path:
    candidates = [
        workspace / "profiles" / f"{profile_id}.yaml",
        workspace / f"{profile_id}.yaml",
        Path(__file__).resolve().parent.parent / "profiles" / f"{profile_id}.yaml",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise ElError(f"profile 不存在：{profile_id}", 2)


# ---------------------------------------------------------------- lock

def cmd_lock(args) -> int:
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    registry = read_registry(workspace)
    if not registry:
        raise ElError("登记表为空：请先登记正式数字再 lock（无登记表可跳过 lock 降级审计）", 2)
    entries = []
    for row in registry:
        row_hash = sha256_text(json.dumps(row, ensure_ascii=False, sort_keys=True))
        entries.append({"number_id": row["number_id"], "row_sha256": row_hash})
    lock = {
        "version": 1, "locked_at": now_iso(),
        "registry_sha256": sha256_file(el_dir(workspace) / "numbers.csv"),
        "entries": entries,
    }
    lock_path = el_dir(workspace) / "numbers.lock.json"
    lock_path.write_text(emit_json(lock), encoding="utf-8")
    ledger = load_ledger(workspace)
    ledger["registry_lock"] = sha256_text(lock_path.read_text(encoding="utf-8"))
    save_ledger(workspace, ledger)
    sys.stdout.write(emit_json({"ok": True, "locked_numbers": len(entries),
                                "lock_file": ".evidence-ledger/numbers.lock.json"}))
    return 0


# ---------------------------------------------------------------- audit（确定性段）

def cmd_audit(args) -> int:
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    profile_lock = load_profile_locked(workspace)
    manuscript = (workspace / args.manuscript).resolve()
    if not manuscript.exists():
        raise ElError(f"稿件不存在：{args.manuscript}", 2)
    if manuscript.suffix.lower() == ".docx":
        raise ElError(DOCX_HINT, 2)
    if manuscript.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ElError(f"不支持的稿件格式：{manuscript.suffix}"
                      f"（支持 {sorted(SUPPORTED_SUFFIXES)}）", 2)

    rel = rel_posix(manuscript, workspace)
    ms_sha = sha256_file(manuscript)

    # 只读基线：审计前快照
    snapshot_path = _el_path(workspace, "readonly_baseline.json")
    prov = load_provenance(workspace)
    known = {f["path"]: f for f in prov.get("files", [])}
    if rel not in known:
        prov.setdefault("files", []).append({
            "path": rel, "role": "manuscript", "sha256": ms_sha,
            "size": manuscript.stat().st_size, "mtime": "",
            "encoding": "utf-8", "imported_at": now_iso(),
        })
        save_provenance(workspace, prov)
    baseline = {"files": {rel: ms_sha}}
    write_text(snapshot_path, emit_json(baseline))

    ledger0 = load_ledger(workspace)
    ledger0["manuscript"] = {"path": rel, "sha256": ms_sha}
    save_ledger(workspace, ledger0)

    audit_id = f"{datetime.now().strftime('%Y%m%d-%H%M')}-{ms_sha[:6]}"
    audit_dir = _el_path(workspace, "audits", audit_id)
    if audit_dir.exists():
        sys.stdout.write(emit_json({"ok": True, "audit_id": audit_id,
                                    "note": "同输入重复审计，复用现有 audit_id"}))
        return 0
    audit_dir.mkdir(parents=True)

    # 步骤2：数字抽取（确定性）
    extraction = scan_numbers.scan_text(read_text(manuscript), rel)
    extraction_payload = {"file": rel, "count": len(extraction),
                          "numbers": extraction}
    write_text(audit_dir / "extraction_numbers.json", emit_json(extraction_payload))

    # 步骤3：对账（确定性）
    registry = read_registry(workspace)
    has_registry = bool(registry)
    recon = reconcile.reconcile(extraction_payload, registry)
    degraded = []
    if not has_registry:
        degraded.append("无登记表：R09 为全量噪声，仅供结构检查")

    # 步骤3b：R07 阈值比对 + R08 图表扫描（确定性可判定部分）
    import check_figures  # noqa: E402
    import check_thresholds  # noqa: E402
    prereg_rel = next((f["path"] for f in prov.get("files", [])
                       if f.get("role") == "prereg"), None)
    prereg_data = None
    if prereg_rel:
        prereg_data = parse_yaml(read_text(workspace / prereg_rel))
    thresholds_payload = check_thresholds.check(prereg_data, read_text(manuscript))
    write_text(audit_dir / "thresholds.json", emit_json(thresholds_payload))
    figures_payload = check_figures.scan_text(read_text(manuscript))
    write_text(audit_dir / "figure_findings.json", emit_json(figures_payload))
    if not thresholds_payload["prereg_found"]:
        degraded.append("无预注册/阈值文件：R07 只报 P2 无预注册记录")
    if figures_payload["degraded_manual_check"]:
        degraded.append("稿件无代码块且提及图表：R08 转人工确认清单")

    manifest = {
        "audit_id": audit_id,
        "profile": f"{profile_lock['id']}@{profile_lock['version']}",
        "ruleset": RULES_VERSION,
        "inputs": [{"path": rel, "sha256": ms_sha}],
        "registry_lock_sha256": load_ledger(workspace).get("registry_lock", ""),
        "scripts": {"scan_numbers": SCRIPT_VERSION, "reconcile": SCRIPT_VERSION,
                    "resolve_anchor": SCRIPT_VERSION, "hash_audit": SCRIPT_VERSION,
                    "report": SCRIPT_VERSION, "check_thresholds": SCRIPT_VERSION,
                    "check_figures": SCRIPT_VERSION},
        "model": {"id": "pending_finalize", "temperature": 0},
        "degraded": degraded,
        "stage": "deterministic_done",
        "started_at": now_iso(),
    }
    write_text(audit_dir / "manifest.json", emit_json(manifest))
    write_text(audit_dir / "reconcile.json", emit_json(recon))

    sys.stdout.write(emit_json({
        "ok": True, "audit_id": audit_id,
        "numbers_extracted": len(extraction),
        "summary": recon["summary"],
        "r03_registry_conflicts": len(recon["r03_registry_conflicts"]),
        "degraded": degraded,
        "next": "语义段：按 references/workflow.md 第 4-6 步由 agent 执行，"
                "产出 extraction.json 与 semantic.jsonl 后运行 finalize",
    }))
    return 0


# ---------------------------------------------------------------- finalize（R00 + 落盘 + 渲染）

def cmd_finalize(args) -> int:
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    audit_id = args.audit
    audit_dir = _el_path(workspace, "audits", audit_id)
    extraction_path = audit_dir / "extraction.json"
    semantic_path = audit_dir / "semantic.jsonl"
    if not extraction_path.exists() or not semantic_path.exists():
        raise ElError(
            "语义段产物缺失：需要 audits/<id>/extraction.json 与 semantic.jsonl"
            "（见 references/workflow.md 第 4-6 步）", 2)

    claims = json.loads(read_text(extraction_path))
    semantic = [json.loads(line) for line in
                read_text(semantic_path).splitlines() if line.strip()]
    # P2-1 schema 校验：语义段产物格式违规 → 退出码 2（不静默降级）
    for idx, entry in enumerate(claims, start=1):
        validate_extraction_entry(entry, idx)
    for line_no, obj in enumerate(semantic, start=1):
        validate_semantic_line(obj, line_no)
    sem_by_claim = {}
    for s in semantic:
        sem_by_claim.setdefault(s.get("claim_id"), []).append(s)

    ledger = load_ledger(workspace)
    manuscript_rel = (ledger.get("manuscript") or {}).get("path")
    ms_path = workspace / manuscript_rel
    ms_text = read_text(ms_path)
    anchor_log = []

    # P2-2 驳回记忆：同引文哈希已有 rejected 裁决 → 新条目继承，防 claim_id 漂移
    rejected_by_quote = {}
    for c in ledger.get("claims", []):
        adj = c.get("adjudication") or {}
        if adj.get("state") == "rejected":
            qh = c.get("quote_hash") or quote_hash(
                (c.get("anchor") or {}).get("quote", ""))
            if qh:
                rejected_by_quote[qh] = c
    existing_hashes = {c.get("quote_hash") or quote_hash(
        (c.get("anchor") or {}).get("quote", ""))
        for c in ledger.get("claims", [])}

    # R07/R08 确定性发现 → 与 agent claims 同一条构建路径（过 R00 锚点自检）
    auto_claims: list[dict] = []
    auto_seq = 9000
    thresholds_path = audit_dir / "thresholds.json"
    if thresholds_path.exists():
        thresholds = json.loads(read_text(thresholds_path))
        for d in thresholds.get("drifts", []):
            auto_seq += 1
            auto_claims.append({
                "id": f"C-{auto_seq}",
                "anchor": {"file": manuscript_rel, "locator": f"L{d['line']}",
                           "quote": d["raw"]},
                "text": f"稿件判据 {d['raw']} 与冻结预注册不一致（R07 确定性比对）",
                "type": "numeric",
                "deterministic_violations": ["R07"],
                "fix_hint": "恢复冻结阈值，或书面声明偏离、原因与影响并写入局限",
                "close_condition": "与预注册一致，或显式声明偏离",
            })
        if not thresholds.get("prereg_found"):
            first_line = next(
                (ln.strip() for ln in ms_text.splitlines() if ln.strip()), "")
            if first_line:
                auto_seq += 1
                auto_claims.append({
                    "id": f"C-{auto_seq}",
                    "anchor": {"file": manuscript_rel, "locator": "L1",
                               "quote": first_line[:80]},
                    "text": "无预注册记录，事后调参不可证伪（R07 P2 提醒）",
                    "type": "numeric",
                    "deterministic_violations": ["R07"],
                    "fix_hint": "补建预注册/阈值冻结文件，或在局限中声明",
                    "close_condition": "存在冻结的预注册文件",
                })
    figures_path = audit_dir / "figure_findings.json"
    if figures_path.exists():
        figures = json.loads(read_text(figures_path))
        for f in figures.get("findings", []):
            auto_seq += 1
            auto_claims.append({
                "id": f"C-{auto_seq}",
                "anchor": {"file": manuscript_rel, "locator": f"L{f['line']}",
                           "quote": f["snippet"]},
                "text": f"图表数字不可复算（{f['kind']}，R08 确定性扫描）",
                "type": "numeric",
                "deterministic_violations": ["R08"],
                "fix_hint": "数字改由源表复算，输出路径参数化",
                "close_condition": "由源表复算且脚本参数化",
            })

    existing = {c.get("id") for c in ledger.get("claims", [])}
    new_claims = []
    for i, claim in enumerate(auto_claims + claims, start=1):
        cid = claim.get("id") or f"C-{i:04d}"
        qh = quote_hash((claim.get("anchor") or {}).get("quote", ""))
        if cid in existing or qh in existing_hashes:
            continue  # 同 ID 或同引文（append-only，不重复入账）
        anchor = claim.get("anchor") or {}
        quote = anchor.get("quote", "")
        locator = anchor.get("locator", "")
        violations = []
        agent_status = claim.get("status")  # agent 显式给出的状态（可空）
        status = agent_status or "supported"
        pending_reason = claim.get("pending_reason", "")

        # R00：锚点自检（语义 hit 与确定性缺陷的统一准入关）
        rule_hits = [s for s in sem_by_claim.get(cid, [])
                     if s.get("verdict") == "hit"]
        det_rules = claim.get("deterministic_violations") or []
        needs_check = bool(rule_hits) or bool(det_rules)
        if needs_check:
            res = resolve_anchor_in_text(ms_text, locator, quote)
            anchor_log.append({
                "claim_id": cid, "occurrences": res["occurrences"],
                "correction": res.get("correction"),
                "error": res.get("error"),
                "rules": [s.get("rule") for s in rule_hits] + list(det_rules),
            })
            violations = [s.get("rule") for s in rule_hits]
            if not res["ok"]:
                status = "pending"
                pending_reason = f"锚点自检失败：{res.get('error')}"
        elif any(s.get("verdict") == "pending"
                 for s in sem_by_claim.get(cid, [])):
            status = "pending"
            pending_reason = "语义判定为 pending"
            violations = [s.get("rule") for s in sem_by_claim.get(cid, [])
                          if s.get("verdict") == "pending"]

        violations = sorted(set(violations or []) | set(det_rules))

        severity = min((RULE_SEVERITY[v] for v in violations
                        if v in RULE_SEVERITY), default=None)
        if status != "pending" and severity:
            if severity == "P0":
                status = agent_status if agent_status in (
                    "overclaimed", "untraceable", "contradictory") else "overclaimed"
            elif severity in ("P1", "P2"):
                status = "qualified"
        elif not violations and status != "pending" and not agent_status:
            status = "supported"

        entry = {
            "id": cid,
            "quote_hash": qh,
            "anchor": anchor,
            "text": claim.get("text", ""),
            "type": claim.get("type", "descriptive"),
            "numbers": claim.get("numbers", []),
            "evidence": claim.get("evidence", []),
            "scope": claim.get("scope", {}),
            "status": status,
            "pending_reason": pending_reason,
            "violations": violations,
            "severity": severity,
            "fix_hint": claim.get("fix_hint", ""),
            "close_condition": claim.get("close_condition", ""),
            "adjudication": {"state": "pending", "note": "", "by": "", "at": ""},
            "audit": {"version": f"evidence-ledger@{SCRIPT_VERSION}",
                      "audit_id": audit_id, "ruleset": RULES_VERSION},
            "history": [{"audit_id": audit_id, "from": "new", "to": status,
                         "violations": violations, "at": now_iso()}],
        }
        # P2-2 驳回记忆：同引文曾被驳回 → 继承裁决，报告归入已驳回折叠区
        prev = rejected_by_quote.get(qh)
        if prev is not None:
            prev_adj = prev.get("adjudication") or {}
            entry["adjudication"] = {
                "state": "rejected",
                "note": f"继承自 {prev.get('id')} 的驳回记录：{prev_adj.get('note', '')}",
                "by": prev_adj.get("by", ""), "at": now_iso(),
            }
            entry["history"].append({
                "audit_id": audit_id, "from": status, "to": status,
                "violations": violations, "at": now_iso(),
                "adjudication": "rejected（继承）",
            })
        new_claims.append(entry)

    ledger.setdefault("claims", []).extend(new_claims)
    ledger_sha = save_ledger(workspace, ledger)

    # P1-3 审计快照（供 diff 检测新增/删除/限定词丢失/证据等级变化）
    snapshot_claims = []
    for c in ledger.get("claims", []):
        snapshot_claims.append({
            "id": c.get("id"),
            "quote_hash": c.get("quote_hash") or quote_hash(
                (c.get("anchor") or {}).get("quote", "")),
            "locator": (c.get("anchor") or {}).get("locator", ""),
            "status": c.get("status"),
            "violations": c.get("violations", []),
            "scope": c.get("scope", {}),
            "evidence_levels": [e.get("level") for e in c.get("evidence") or []],
            "adjudication_state": (c.get("adjudication") or {}).get("state",
                                                                    "pending"),
        })
    write_text(audit_dir / "audit_snapshot.json", emit_json({
        "audit_id": audit_id, "claims": snapshot_claims}))

    if anchor_log:
        write_text(audit_dir / "anchor-log.jsonl",
                   "\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True)
                             for e in anchor_log) + "\n")

    # manifest 收尾
    manifest_path = audit_dir / "manifest.json"
    manifest = json.loads(read_text(manifest_path))
    manifest["outputs"] = {"ledger_sha256": ledger_sha}
    manifest["model"] = {"id": args.model_id or "agent", "temperature": 0}
    manifest["stage"] = "finalized"
    manifest["finished_at"] = now_iso()
    write_text(manifest_path, emit_json(manifest))

    # 只读校验：审计后稿件哈希必须不变
    if ms_path.exists() and sha256_file(ms_path) != manifest["inputs"][0]["sha256"]:
        raise ElError("只读校验失败：审计期间稿件被修改，报告作废", 3)

    # 渲染报告
    import report as report_mod
    report_text = report_mod.render(ledger, manifest, audit_id, now_iso())
    report_path = _el_path(workspace, "reports", f"report_{audit_id}.md")
    write_text(report_path, report_text)

    counts = report_mod.compute_counts(ledger.get("claims", []))
    sys.stdout.write(emit_json({
        "ok": True, "audit_id": audit_id,
        "claims_total": len(ledger.get("claims", [])),
        "claims_added": len(new_claims),
        "pending": len(counts["pending"]),
        "P0": len(counts["P0"]), "P1": len(counts["P1"]),
        "P2": len(counts["P2"]),
        "report": rel_posix(report_path, workspace),
    }))
    return 0


# ---------------------------------------------------------------- diff

def diff_snapshots(from_snap: dict, to_snap: dict) -> dict:
    """比较两个 audit 快照：新增/删除/状态迁移/违规变化/限定词丢失/证据等级变化。

    限定词丢失：from 中某 scope 维度有具体值（非空、非 NA），to 中缺失或变 NA。
    """
    from_by = {c["quote_hash"]: c for c in from_snap.get("claims", [])}
    to_by = {c["quote_hash"]: c for c in to_snap.get("claims", [])}
    added = [c for qh, c in to_by.items() if qh not in from_by]
    removed = [c for qh, c in from_by.items() if qh not in to_by]
    status_changed, violations_changed, scope_lost, evidence_changed = [], [], [], []
    for qh, new in to_by.items():
        old = from_by.get(qh)
        if not old:
            continue
        if old.get("status") != new.get("status"):
            status_changed.append({"id": new.get("id"),
                                   "from": old.get("status"),
                                   "to": new.get("status")})
        if sorted(old.get("violations") or []) != sorted(new.get("violations") or []):
            violations_changed.append({
                "id": new.get("id"),
                "from": old.get("violations"), "to": new.get("violations")})
        for dim, val in (old.get("scope") or {}).items():
            new_val = (new.get("scope") or {}).get(dim)
            qualified_old = val not in (None, "", "NA")
            qualified_new = new_val not in (None, "", "NA")
            if qualified_old and not qualified_new:
                scope_lost.append({"id": new.get("id"), "dimension": dim,
                                   "from": val, "to": new_val or "（缺失）"})
        old_levels = sorted(x for x in (old.get("evidence_levels") or []) if x)
        new_levels = sorted(x for x in (new.get("evidence_levels") or []) if x)
        if old_levels != new_levels:
            evidence_changed.append({"id": new.get("id"),
                                     "from": old_levels, "to": new_levels})
    return {
        "added": added, "removed": removed,
        "status_changed": status_changed,
        "violations_changed": violations_changed,
        "scope_lost": scope_lost,
        "evidence_changed": evidence_changed,
    }


def cmd_diff(args) -> int:
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    snaps = {}
    for aid in (args.from_audit, args.to_audit):
        path = _el_path(workspace, "audits", aid, "audit_snapshot.json")
        if not path.exists():
            raise ElError(
                f"audit {aid} 缺少 audit_snapshot.json（diff 需要 finalize 过的审计；"
                "快照由 finalize 自动落盘）", 2)
        snaps[aid] = json.loads(read_text(path))
    result = diff_snapshots(snaps[args.from_audit], snaps[args.to_audit])

    report_lines = [
        "# 台账 diff 报告", "",
        f"- from: {args.from_audit}", f"- to: {args.to_audit}", "",
        f"- 新增论断：{len(result['added'])}",
        f"- 删除论断：{len(result['removed'])}",
        f"- 状态迁移：{len(result['status_changed'])}",
        f"- 违规变化：{len(result['violations_changed'])}",
        f"- 限定词丢失：{len(result['scope_lost'])}",
        f"- 证据等级变化：{len(result['evidence_changed'])}",
        "",
    ]

    def _loc(c):
        return c.get("locator", "")

    if result["added"]:
        report_lines += ["## 新增论断", "",
                         "| claim | 锚点 | status | violations |", "|---|---|---|---|"]
        for c in result["added"]:
            report_lines.append(
                f"| {c.get('id')} | {_loc(c)} | {c.get('status')} "
                f"| {','.join(c.get('violations') or []) or '—'} |")
        report_lines.append("")
    if result["removed"]:
        report_lines += ["## 删除论断", "",
                         "| claim | 锚点 | 原状态 | 原违规 |", "|---|---|---|---|"]
        for c in result["removed"]:
            report_lines.append(
                f"| {c.get('id')} | {_loc(c)} | {c.get('status')} "
                f"| {','.join(c.get('violations') or []) or '—'} |")
        report_lines.append("")
    if result["status_changed"]:
        report_lines += ["## 状态迁移", "",
                         "| claim | from | to |", "|---|---|---|"]
        for r in result["status_changed"]:
            report_lines.append(f"| {r['id']} | {r['from']} | {r['to']} |")
        report_lines.append("")
    if result["violations_changed"]:
        report_lines += ["## 违规变化", "", "| claim | from | to |", "|---|---|---|"]
        for r in result["violations_changed"]:
            report_lines.append(
                f"| {r['id']} | {','.join(r['from']) or '—'} "
                f"| {','.join(r['to']) or '—'} |")
        report_lines.append("")
    if result["scope_lost"]:
        report_lines += ["## 限定词丢失（返修改写常见回归）", "",
                         "| claim | 维度 | from | to |", "|---|---|---|---|"]
        for r in result["scope_lost"]:
            report_lines.append(
                f"| {r['id']} | {r['dimension']} | {r['from']} | {r['to']} |")
        report_lines.append("")
    if result["evidence_changed"]:
        report_lines += ["## 证据等级变化", "",
                         "| claim | from | to |", "|---|---|---|"]
        for r in result["evidence_changed"]:
            report_lines.append(
                f"| {r['id']} | {','.join(r['from']) or '—'} "
                f"| {','.join(r['to']) or '—'} |")
        report_lines.append("")
    if not any(result.values()):
        report_lines += ["（两个时点间无差异）", ""]
    out = "\n".join(report_lines) + "\n"
    out_path = _el_path(workspace, "reports",
                        f"diff_{args.from_audit}_{args.to_audit}.md")
    write_text(out_path, out)
    summary = {k: len(v) for k, v in result.items()}
    sys.stdout.write(emit_json({"ok": True, **summary,
                                "report": rel_posix(out_path, workspace)}))
    return 0


# ---------------------------------------------------------------- adjudicate

def cmd_adjudicate(args) -> int:
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    ledger = load_ledger(workspace)
    target = None
    for claim in ledger.get("claims", []):
        if claim.get("id") == args.claim:
            target = claim
            break
    if target is None:
        raise ElError(f"台账中不存在 {args.claim}", 2)
    if args.state not in ("pending", "confirmed", "rejected", "deferred"):
        raise ElError("state 必须是 pending/confirmed/rejected/deferred", 2)
    if args.state == "rejected" and not (args.note or "").strip():
        raise ElError("驳回必须记录理由（--note）", 2)
    old = (target.get("adjudication") or {}).get("state", "pending")
    target["adjudication"] = {"state": args.state, "note": args.note or "",
                              "by": args.by or "user", "at": now_iso()}
    target.setdefault("history", []).append({
        "audit_id": target.get("audit", {}).get("audit_id", ""),
        "from": old, "to": target.get("status", ""),
        "violations": target.get("violations", []), "at": now_iso(),
        "adjudication": args.state,
    })
    save_ledger(workspace, ledger)
    sys.stdout.write(emit_json({"ok": True, "claim": args.claim,
                                "state": args.state}))
    return 0


# ---------------------------------------------------------------- verify

def cmd_verify(args) -> int:
    import hash_audit
    workspace = Path(args.workspace).resolve()
    require_init(workspace)
    results = {}
    results["provenance"] = hash_audit.check_provenance(workspace)
    results["lock"] = hash_audit.check_lock(workspace)
    ok = results["provenance"]["ok"] and results["lock"].get("ok", True)
    sys.stdout.write(emit_json({"ok": ok, **results}))
    return 0 if ok else 3


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="el.py",
                                     description="evidence-ledger 命令入口")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="初始化工作区")
    p.add_argument("--profile", required=True)
    p.add_argument("--workspace", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("lock", help="冻结数字登记表")
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("audit", help="审计（确定性段）")
    p.add_argument("--manuscript", required=True)
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("finalize", help="审计收尾（R00 自检+台账+报告）")
    p.add_argument("--audit", required=True)
    p.add_argument("--workspace", required=True)
    p.add_argument("--model-id", default="agent")
    p.set_defaults(func=cmd_finalize)

    p = sub.add_parser("diff", help="两个审计时点的台账对比")
    p.add_argument("--from", dest="from_audit", required=True)
    p.add_argument("--to", dest="to_audit", required=True)
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("report", help="重渲染报告")
    p.add_argument("--audit", required=True)
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("adjudicate", help="裁决回写")
    p.add_argument("--claim", required=True)
    p.add_argument("--state", required=True,
                   help="pending|confirmed|rejected|deferred")
    p.add_argument("--note", default="")
    p.add_argument("--by", default="user")
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_adjudicate)

    p = sub.add_parser("verify", help="provenance/lock/只读校验")
    p.add_argument("--workspace", required=True)
    p.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    return args.func(args)


def cmd_report(args) -> int:
    import report as report_mod
    return report_mod.main(["--workspace", args.workspace, "--audit", args.audit])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
