"""test_deterministic.py — evidence-ledger 确定性内核单元测试。

运行：python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import elcore  # noqa: E402
import reconcile  # noqa: E402
import scan_numbers  # noqa: E402
from elcore import (dump_yaml, empty_registry_text, parse_value,  # noqa: E402
                    parse_yaml, resolve_anchor_in_text)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


class TestYamlSubset(unittest.TestCase):
    def test_parse_profile_shape(self):
        profile = parse_yaml((ROOT / "profiles" / "generic.yaml").read_text(encoding="utf-8"))
        self.assertEqual(profile["id"], "generic")
        self.assertEqual(len(profile["evidence_levels"]), 5)
        self.assertEqual(profile["claim_types"][0], "numeric")

    def test_roundtrip_ledger(self):
        ledger = {
            "ledger_version": 1, "profile": "generic@0.1",
            "manuscript": {"path": "a.md", "sha256": "x"},
            "claims": [{
                "id": "C-0001", "violations": ["R01"], "numbers": ["N-0001"],
                "scope": {"candidate_pool": "NA"},
                "evidence": [{"ref": "numbers.csv#N-0001", "level": "E0"}],
                "history": [],
            }],
        }
        text = dump_yaml(ledger)
        parsed = parse_yaml(text)
        self.assertEqual(parsed, ledger)

    def test_ml_profile_parses(self):
        profile = parse_yaml((ROOT / "profiles" / "ml.yaml").read_text(encoding="utf-8"))
        elcore.validate_profile(profile)
        self.assertEqual(profile["extends"], "generic")


class TestScanNumbers(unittest.TestCase):
    def test_extracts_data_numbers_with_context(self):
        text = "样本村实测人均年收入为 2.84 万元，覆盖 320 户。"
        nums = scan_numbers.scan_text(text, "a.md")
        values = {n["value"] for n in nums}
        self.assertIn("2.84", values)
        self.assertIn("320", values)

    def test_excludes_years_and_headings(self):
        text = "# 2024 年度报告\n\n## 3.2 方法\n\n如第 3 章所述，2024 年基准为 156.7 吨。"
        nums = scan_numbers.scan_text(text, "a.md")
        values = [n["value"] for n in nums]
        self.assertNotIn("2024", values)
        self.assertIn("156.7", values)

    def test_table_row_flag(self):
        text = "| 指标 | 数值 |\n| 收入 | 2.84 万元 |"
        nums = scan_numbers.scan_text(text, "a.md")
        self.assertTrue(all(n["table_row"] for n in nums))
        self.assertEqual(len(nums), 1)

    def test_deterministic_output(self):
        text = "结果为 1,234.5 吨；另一处为 88。"
        a = json.dumps(scan_numbers.scan_text(text, "a.md"), sort_keys=True,
                       ensure_ascii=False)
        b = json.dumps(scan_numbers.scan_text(text, "a.md"), sort_keys=True,
                       ensure_ascii=False)
        self.assertEqual(a, b)


class TestAnchor(unittest.TestCase):
    TEXT = "第一句。样本村实测人均年收入为 2.84 万元，覆盖 320 户。\n第二段引用同句。"

    def test_exact_unique(self):
        r = resolve_anchor_in_text(self.TEXT, "L1", "样本村实测人均年收入为 2.84 万元")
        self.assertTrue(r["ok"])
        self.assertEqual(r["occurrences"], 1)
        self.assertEqual(r["lines"], [1])

    def test_whitespace_normalized(self):
        r = resolve_anchor_in_text("值为  2.84\t万元。", "L1", "值为 2.84 万元")
        self.assertTrue(r["ok"])

    def test_ambiguous_downgrades(self):
        text = "覆盖 320 户。又提到覆盖 320 户。"
        r = resolve_anchor_in_text(text, "L1", "覆盖 320 户")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "ambiguous")

    def test_not_found(self):
        r = resolve_anchor_in_text(self.TEXT, "L1", "这句话不存在")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "quote_not_found")

    def test_line_correction(self):
        r = resolve_anchor_in_text(self.TEXT, "L9", "覆盖 320 户")
        self.assertTrue(r["ok"])
        self.assertEqual(r["correction"], "L9 → L1")


class TestReconcile(unittest.TestCase):
    def _registry(self):
        return [
            {"number_id": "N-0001", "metric_name": "人均年收入", "value": "2.84",
             "definition": "a", "denominator": "NA", "base_year": "NA",
             "frozen_version": "v1", "status": "active"},
            {"number_id": "N-0002", "metric_name": "覆盖户数", "value": "320",
             "definition": "a", "denominator": "NA", "base_year": "NA",
             "frozen_version": "v1", "status": "active"},
            {"number_id": "N-0003", "metric_name": "收入", "value": "3.1",
             "definition": "b", "denominator": "NA", "base_year": "2023",
             "frozen_version": "v1", "status": "active"},
            {"number_id": "N-0004", "metric_name": "收入", "value": "3.5",
             "definition": "c", "denominator": "d", "base_year": "2024",
             "frozen_version": "v2", "status": "active"},
        ]

    def test_match_mismatch_unregistered(self):
        extraction = {"numbers": [
            {"local_id": "X-0001", "value_raw": "2.84", "value_num": 2.84},
            {"local_id": "X-0002", "value_raw": "9.9", "value_num": 9.9,
             "metric_hint": "人均年收入"},
            {"local_id": "X-0003", "value_raw": "77", "value_num": 77.0},
        ]}
        result = reconcile.reconcile(extraction, self._registry())
        self.assertEqual(result["summary"]["matched"], 1)
        # 有 metric_hint 且同名指标存在但值不同 → mismatched
        self.assertEqual(result["summary"]["mismatched"], 1)
        # 无指标归属信息 → 确定性阶段不猜，记 unregistered
        self.assertEqual(result["summary"]["unregistered"], 1)

    def test_r03_conflict_detection(self):
        extraction = {"numbers": []}
        result = reconcile.reconcile(extraction, self._registry())
        rules = [c["rule"] for c in result["r03_registry_conflicts"]]
        self.assertIn("R03", rules)
        self.assertIn("R04", rules)

    def test_range_value(self):
        self.assertEqual(parse_value("10..20"), ("range", 10.0, 20.0))
        self.assertEqual(parse_value("2.84"), ("num", 2.84, None))
        self.assertIsNone(parse_value("约二十"))


class TestHashAudit(unittest.TestCase):
    def test_lock_detects_tampering(self):
        import hash_audit
        tmp = Path(tempfile.mkdtemp())
        try:
            _write(tmp / "paper.md", "内容")
            _write(tmp / ".evidence-ledger" / "numbers.csv", empty_registry_text())
            # 最小 provenance（满足 require_init）
            _write(tmp / ".evidence-ledger" / "provenance.yaml", dump_yaml({
                "version": 1, "created_at": "2026-01-01T00:00:00+08:00",
                "files": [{"path": "paper.md", "role": "manuscript",
                           "sha256": elcore.sha256_file(tmp / "paper.md"),
                           "size": 6, "mtime": "", "encoding": "utf-8",
                           "imported_at": "2026-01-01T00:00:00+08:00"}],
            }))
            _write(tmp / ".evidence-ledger" / "ledger.yaml", dump_yaml({
                "ledger_version": 1, "profile": "generic@0.1",
                "ruleset": "R00-R10@0.1", "registry_lock": "",
                "manuscript": {"path": "paper.md", "sha256": "NA"},
                "claims": [],
            }))
            registry = [{"number_id": "N-0001", "metric_name": "x", "value": "1",
                         "status": "active"}]
            # 写入带数据的登记表
            import csv
            with open(tmp / ".evidence-ledger" / "numbers.csv", "w", encoding="utf-8",
                      newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=elcore.REGISTRY_COLUMNS)
                w.writeheader()
                for row in registry:
                    w.writerow({k: row.get(k, "") for k in elcore.REGISTRY_COLUMNS})
            # 正确 lock
            import el as el_mod
            ns = type("NS", (), {"workspace": str(tmp)})()
            el_mod.cmd_lock(ns)
            result = hash_audit.check_lock(tmp)
            self.assertTrue(result["ok"])
            # 篡改登记表 → 失配
            _write(tmp / ".evidence-ledger" / "numbers.csv",
                   (tmp / ".evidence-ledger" / "numbers.csv")
                   .read_text(encoding="utf-8").replace("1", "2", 1))
            result = hash_audit.check_lock(tmp)
            self.assertFalse(result["ok"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestReportCounts(unittest.TestCase):
    def test_rejected_folds_out(self):
        import report
        claims = [
            {"id": "C-0001", "status": "overclaimed", "violations": ["R01"],
             "adjudication": {"state": "pending"}},
            {"id": "C-0002", "status": "qualified", "violations": ["R02"],
             "adjudication": {"state": "rejected", "note": "误报"}},
            {"id": "C-0003", "status": "pending", "violations": [],
             "pending_reason": "锚点歧义", "adjudication": {"state": "pending"}},
        ]
        counts = report.compute_counts(claims)
        self.assertEqual(len(counts["P0"]), 1)
        self.assertEqual(len(counts["P1"]), 0)  # 驳回后折叠
        self.assertEqual(len(counts["pending"]), 1)
        self.assertEqual(len(counts["rejected"]), 1)


class TestTexScan(unittest.TestCase):
    def test_strips_cite_ref_and_comments(self):
        text = "如文献\\cite{smith2020}与图\\ref{fig:1}所示，产量为 156.7 吨。% 注释 999\n"
        nums = scan_numbers.scan_text(text, "a.tex")
        values = [n["value"] for n in nums]
        self.assertNotIn("2020", values)
        self.assertNotIn("999", values)
        self.assertIn("156.7", values)

    def test_math_mode_flag(self):
        text = "误差为 $\\sigma = 0.21$，样本量为 320。"
        nums = scan_numbers.scan_text(text, "a.tex")
        by_val = {n["value"]: n for n in nums}
        self.assertTrue(by_val["0.21"]["math_mode"])
        self.assertFalse(by_val["320"]["math_mode"])


class TestCheckThresholds(unittest.TestCase):
    def test_drift_detected(self):
        import check_thresholds
        prereg = {"thresholds": [{"id": "T1", "comparison": "<", "value": 0.05}]}
        result = check_thresholds.check(prereg, "主要判据为 p<0.01。")
        self.assertEqual(len(result["drifts"]), 1)
        self.assertEqual(result["drifts"][0]["value"], 0.01)

    def test_match_no_drift(self):
        import check_thresholds
        prereg = {"thresholds": [{"id": "T1", "comparison": "<", "value": 0.05}]}
        result = check_thresholds.check(prereg, "显著性判据 p<0.05。")
        self.assertEqual(len(result["drifts"]), 0)

    def test_no_prereg(self):
        import check_thresholds
        result = check_thresholds.check(None, "p<0.05。")
        self.assertFalse(result["prereg_found"])


class TestCheckFigures(unittest.TestCase):
    def test_hardcoded_array_detected(self):
        import check_figures
        text = "绘图：\n\n```python\nplot([118.3, 121.8, 126.4])\nsavefig(\"out/fig1.png\")\n```\n"
        result = check_figures.scan_text(text)
        kinds = [f["kind"] for f in result["findings"]]
        self.assertIn("hardcoded_data", kinds)
        self.assertIn("hardcoded_output_path", kinds)
        # 锚点引文必须完整可解析（不得截断）
        for f in result["findings"]:
            self.assertLess(len(f["snippet"]), 200)

    def test_parametrized_clean(self):
        import check_figures
        text = "```python\ndata = pd.read_csv(\"source/annual.csv\")\nplot(data[\"output\"])\n```\n"
        result = check_figures.scan_text(text)
        self.assertEqual(len(result["findings"]), 0)

    def test_degraded_manual(self):
        import check_figures
        result = check_figures.scan_text("图 1 展示了年度趋势，数据见表 2。")
        self.assertTrue(result["degraded_manual_check"])


class TestDiffSnapshots(unittest.TestCase):
    def test_all_categories(self):
        import el as el_mod
        old = {"claims": [
            {"id": "C-0001", "quote_hash": "h1", "locator": "L1",
             "status": "qualified", "violations": ["R02"],
             "scope": {"candidate_pool": "1,200 站点"},
             "evidence_levels": ["E0"]},
            {"id": "C-0002", "quote_hash": "h2", "locator": "L2",
             "status": "supported", "violations": [], "scope": {},
             "evidence_levels": ["E2"]},
        ]}
        new = {"claims": [
            # C-0001 改写后限定词丢失 + 证据等级变化
            {"id": "C-0001", "quote_hash": "h1", "locator": "L1",
             "status": "overclaimed", "violations": ["R01", "R02"],
             "scope": {"candidate_pool": "NA"},
             "evidence_levels": ["E0", "E3"]},
            # 新增
            {"id": "C-0003", "quote_hash": "h3", "locator": "L3",
             "status": "pending", "violations": [], "scope": {},
             "evidence_levels": []},
        ]}
        result = el_mod.diff_snapshots(old, new)
        self.assertEqual(len(result["added"]), 1)
        self.assertEqual(len(result["removed"]), 1)  # C-0002 消失
        self.assertEqual(len(result["status_changed"]), 1)
        self.assertEqual(len(result["violations_changed"]), 1)
        self.assertEqual(len(result["scope_lost"]), 1)
        self.assertEqual(len(result["evidence_changed"]), 1)


class TestSchemaValidation(unittest.TestCase):
    def test_extraction_missing_quote(self):
        from elcore import validate_extraction_entry
        with self.assertRaises(elcore.ElError):
            validate_extraction_entry({"anchor": {"file": "a.md", "locator": "L1"}}, 1)

    def test_semantic_bad_verdict(self):
        from elcore import validate_semantic_line
        with self.assertRaises(elcore.ElError):
            validate_semantic_line({"rule": "R01", "claim_id": "C-0001",
                                    "verdict": "maybe"}, 1)

    def test_hit_requires_span(self):
        from elcore import validate_semantic_line
        with self.assertRaises(elcore.ElError):
            validate_semantic_line({"rule": "R01", "claim_id": "C-0001",
                                    "verdict": "hit"}, 1)


class TestQuoteHash(unittest.TestCase):
    def test_table_locator_and_hash(self):
        from elcore import parse_locator, quote_hash
        parsed = parse_locator("table:表1/row:2/col:3")
        self.assertEqual(parsed["kind"], "table")
        self.assertEqual(parsed["row"], 2)
        self.assertEqual(quote_hash("值为  2.84\t万元"),
                         quote_hash("值为 2.84 万元"))


class TestPipeline(unittest.TestCase):
    """端到端：init → lock → audit → 语义产物 → finalize → adjudicate → diff。"""

    def test_full_pipeline(self):
        import el as el_mod
        tmp = Path(tempfile.mkdtemp())
        try:
            _write(tmp / "paper.md",
                   "测试稿件。样本村实测人均年收入为 2.84 万元。该方案为全局最优方案。")
            ns = type("NS", (), {"workspace": str(tmp), "profile": "generic",
                                 "force": True})()
            self.assertEqual(el_mod.cmd_init(ns), 0)
            # 登记一个数字
            import csv
            rows = [{
                "number_id": "N-0001", "metric_name": "人均年收入", "value": "2.84",
                "unit": "万元", "definition": "d", "denominator": "NA",
                "base_year": "NA", "as_of": "2025", "level": "E0",
                "source_kind": "scenario", "source_file": "paper.md",
                "source_locator": "L1", "sha256": "NA", "frozen_version": "v1",
                "owner": "a", "status": "active", "notes": "", "updated_at": "2026",
            }]
            with open(tmp / ".evidence-ledger" / "numbers.csv", "w", encoding="utf-8",
                      newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=elcore.REGISTRY_COLUMNS)
                w.writeheader()
                for row in rows:
                    w.writerow(row)
            self.assertEqual(el_mod.cmd_lock(
                type("NS", (), {"workspace": str(tmp)})()), 0)
            ns_audit = type("NS", (), {"workspace": str(tmp),
                                       "manuscript": "paper.md"})()
            self.assertEqual(el_mod.cmd_audit(ns_audit), 0)
            audit_id = sorted(
                (tmp / ".evidence-ledger" / "audits").iterdir())[-1].name
            audit_dir = tmp / ".evidence-ledger" / "audits" / audit_id
            _write(audit_dir / "extraction.json", json.dumps([
                {"id": "C-0001",
                 "anchor": {"file": "paper.md", "locator": "L1",
                            "quote": "样本村实测人均年收入为 2.84 万元"},
                 "text": "实测", "type": "numeric", "numbers": ["N-0001"],
                 "evidence": [{"ref": "numbers.csv#N-0001", "level": "E0"}]},
            ], ensure_ascii=False))
            _write(audit_dir / "semantic.jsonl",
                   '{"rule": "R01", "claim_id": "C-0001", "verdict": "hit", '
                   '"span": "实测", "reason": "E0 配实测", "needed_evidence": "E3+", '
                   '"confidence": 0.9}')
            ns_fin = type("NS", (), {"workspace": str(tmp), "audit": audit_id,
                                     "model_id": "test"})()
            self.assertEqual(el_mod.cmd_finalize(ns_fin), 0)
            ledger = elcore.load_ledger(tmp)
            # 2 条：1 条 agent claim（R01→overclaimed）+ 1 条自动 claim（无 prereg → R07 P2）
            self.assertEqual(len(ledger["claims"]), 2)
            self.assertEqual(ledger["claims"][0]["status"], "overclaimed")
            # 裁决
            ns_adj = type("NS", (), {"workspace": str(tmp), "claim": "C-0001",
                                     "state": "confirmed", "note": "确认",
                                     "by": "tester"})()
            self.assertEqual(el_mod.cmd_adjudicate(ns_adj), 0)
            # diff
            ns_diff = type("NS", (), {"workspace": str(tmp),
                                      "from_audit": audit_id,
                                      "to_audit": audit_id})()
            self.assertEqual(el_mod.cmd_diff(ns_diff), 0)
            # verify
            self.assertEqual(el_mod.cmd_verify(
                type("NS", (), {"workspace": str(tmp)})()), 0)
            # docx 拒绝
            _write(tmp / "paper.docx", "PK")
            ns_docx = type("NS", (), {"workspace": str(tmp),
                                      "manuscript": "paper.docx"})()
            with self.assertRaises(elcore.ElError) as ctx:
                el_mod.cmd_audit(ns_docx)
            self.assertEqual(ctx.exception.code, 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
