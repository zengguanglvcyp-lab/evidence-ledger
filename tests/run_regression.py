"""run_regression.py — 夹具回归 runner。

- 结构校验：每个 R01–R10 夹具必须有 hit.md / miss.md / 两个 expected.yaml；
  expected 的 claim_span 必须是稿件子串（防止断章取义基线）。
- 确定性回归：带 registry.csv 的夹具（R03/R04/R09）实际运行 scan_numbers + reconcile，
  按 expected.yaml 的 reconcile_expect 校验（conflicts / unregistered）。
- 语义规则（R01/R02/R05/R06/R07/R10）的判定回归由 agent 按
  references/semantic-fixture-guide.md 执行并存档；本 runner 校验其结构前提。

用法：python tests/run_regression.py [--verbose]
退出码：0 全部通过；1 有失败。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from elcore import force_utf8_stdio, parse_yaml, read_text  # noqa: E402
import reconcile  # noqa: E402
import scan_numbers  # noqa: E402

force_utf8_stdio()

SEMANTIC_RULES = {"R01", "R02", "R05", "R06", "R07", "R10"}
DETERMINISTIC_RULES = {"R03", "R04", "R09"}

# 铁路专有词表（验收 A6：generic/ml 输出与夹具中不得出现；railway profile 不进公开包）
FIXTURES_ROOT = Path(__file__).resolve().parent / "fixtures"
RAILWAY_WORDS = [
    "余票", "客座率", "技术时分", "查标", "图定", "车次", "股道",
    "停站", "票务可购", "运营可实施", "上座率", "运行图", "兰西",
]


def check_portability(problems: list[str]) -> int:
    """P1-5：ml 档案可移植性夹具（A6 确定性前置）。

    - 结构与期望：expected.yaml 声明的语义判定条目齐全；
    - 确定性：manuscript + registry.csv 对账 unregistered 应为 0；
    - 泄漏：夹具与两档案中不得出现铁路专有词。
    """
    port_dir = FIXTURES_ROOT / "ml_portability"
    if not port_dir.exists():
        problems.append("ml_portability: 夹具目录缺失")
        return 0
    checked = 0
    expected = parse_yaml(read_text(port_dir / "expected.yaml"))
    if not expected.get("semantic_expect"):
        problems.append("ml_portability: expected.yaml 缺少 semantic_expect 语义判定声明")
    checked += 1

    # 确定性对账
    import csv as csv_mod
    manuscript = port_dir / "manuscript.md"
    registry_file = port_dir / "registry.csv"
    with open(registry_file, "r", encoding="utf-8", newline="") as fh:
        registry = [{k: (row.get(k) or "").strip() for k in row}
                    for row in csv_mod.DictReader(fh)]
    numbers = scan_numbers.scan_text(read_text(manuscript), "manuscript.md")
    result = reconcile.reconcile({"numbers": numbers}, registry)
    checked += 1
    want_unreg = int(((expected.get("reconcile_expect") or {})
                      .get("unregistered") or 0))
    if result["summary"]["unregistered"] != want_unreg:
        problems.append(
            f"ml_portability: 期望 unregistered={want_unreg}，实际 "
            f"{result['summary']['unregistered']}")

    # R07 阈值比对：prereg.yaml 存在且稿件判据一致（无 drift）
    from check_thresholds import check as check_thresholds_impl
    prereg = parse_yaml(read_text(port_dir / "prereg.yaml"))
    thr = check_thresholds_impl(prereg, read_text(manuscript))
    checked += 1
    if thr["drifts"]:
        problems.append(
            f"ml_portability: 期望稿件判据与预注册一致，实际 drifts="
            f"{len(thr['drifts'])}")

    # 铁路词泄漏检查（夹具 + 两档案）
    targets = [manuscript, ROOT / "profiles" / "generic.yaml",
               ROOT / "profiles" / "ml.yaml"]
    for target in targets:
        text = read_text(target)
        for word in RAILWAY_WORDS:
            if word in text:
                problems.append(
                    f"ml_portability: 铁路专有词泄漏 '{word}' 于 "
                    f"{target.name}（A6 违规）")
    checked += 1
    return checked


def check_structural(rule_dir: Path, variant: str, problems: list[str]) -> dict:
    md = rule_dir / f"{variant}.md"
    exp = rule_dir / f"{variant}.expected.yaml"
    if not md.exists() or not exp.exists():
        problems.append(f"{rule_dir.name}/{variant}: 缺少稿件或期望文件")
        return {}
    expected = parse_yaml(exp.read_text(encoding="utf-8"))
    for field in ("rule", "claim_span", "verdict"):
        if field not in expected:
            problems.append(f"{rule_dir.name}/{variant}: expected 缺少字段 {field}")
    content = read_text(md)
    span = str(expected.get("claim_span", ""))
    # 归一化空白后必须是子串（与锚点纪律一致的宽松仅用于夹具基线）
    norm = lambda s: " ".join(s.split())
    if span and norm(span) not in norm(content):
        problems.append(
            f"{rule_dir.name}/{variant}: claim_span 不是稿件子串（断章取义基线无效）")
    if expected.get("verdict") == "hit" and not expected.get("severity"):
        problems.append(f"{rule_dir.name}/{variant}: hit 必须给出 severity")
    if expected.get("verdict") in ("near_miss", "pass") and not expected.get("exemption"):
        problems.append(f"{rule_dir.name}/{variant}: miss/pass 必须给出豁免依据")
    return expected


def run_deterministic(rule_dir: Path, variant: str, expected: dict,
                      problems: list[str]) -> None:
    registry_file = rule_dir / "registry.csv"
    if not expected.get("reconcile_expect") or not registry_file.exists():
        return
    import csv as csv_mod
    with open(registry_file, "r", encoding="utf-8", newline="") as fh:
        registry = [{k: (row.get(k) or "").strip() for k in row}
                    for row in csv_mod.DictReader(fh)]
    manuscript = rule_dir / f"{variant}.md"
    numbers = scan_numbers.scan_text(read_text(manuscript), f"{variant}.md")
    result = reconcile.reconcile({"numbers": numbers}, registry)
    want = expected["reconcile_expect"]
    conflicts = len(result["r03_registry_conflicts"])
    unreg = result["summary"]["unregistered"]
    if "conflicts" in want and conflicts != int(want["conflicts"]):
        problems.append(f"{rule_dir.name}/{variant}: 期望口径冲突 {want['conflicts']}，"
                        f"实际 {conflicts}")
    if "unregistered" in want and unreg != int(want["unregistered"]):
        problems.append(f"{rule_dir.name}/{variant}: 期望未登记 {want['unregistered']}，"
                        f"实际 {unreg}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 夹具回归")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    fixtures_root = Path(__file__).resolve().parent / "fixtures"
    problems: list[str] = []
    checked = 0
    results = []
    for rule_dir in sorted(fixtures_root.iterdir()):
        if not rule_dir.is_dir() or not rule_dir.name.startswith("R"):
            continue
        for variant in ("hit", "miss"):
            expected = check_structural(rule_dir, variant, problems)
            if expected:
                checked += 1
                run_deterministic(rule_dir, variant, expected, problems)
                results.append({"rule": rule_dir.name, "variant": variant,
                                "verdict": expected.get("verdict")})
    checked += check_portability(problems)

    log = {"checked": checked, "problems": problems, "results": results}
    log_path = Path(__file__).resolve().parent / "fixture-regression-log.json"
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    if args.verbose:
        for r in results:
            print(f"  {r['rule']}/{r['variant']}: {r['verdict']}")
    if problems:
        for p in problems:
            print(f"FAIL {p}")
        print(f"回归失败：{len(problems)} 个问题（共检查 {checked} 个夹具）")
        return 1
    print(f"回归通过：{checked} 个夹具全部符合预期（日志：tests/fixture-regression-log.json）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
