"""check_thresholds.py — R07 门槛/预注册漂移的确定性比对。

读取预注册文件（YAML，schema 见下），抽取稿件中的判据阈值（p 值、显著性水平、
"阈值/判据/cutoff" 关键句中的数值），与冻结值比对；不一致 → drift。

预注册文件 schema（provenance 中 role=prereg）：
    prereg_version: 1
    frozen_at: "……"
    thresholds:
      - id: T1
        metric: "主要终点显著性水平"
        comparison: "<"
        value: 0.05

用法：
    python check_thresholds.py --manuscript <path> --prereg <path> [--out <path>]
无 --prereg 时输出 {"prereg_found": false}（R07 降级为 P2，由 finalize 转 claim）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import (ElError, emit_json, force_utf8_stdio, parse_yaml,  # noqa: E402
                    read_text)

force_utf8_stdio()

# 判据阈值模式：p<0.05 / α = 0.01 / 显著性水平 0.1 / threshold 0.05
P_PATTERN = re.compile(
    r"(?P<raw>(?:p|α|alpha|significance\s*level|threshold|cutoff|判据|阈值|显著性水平)"
    r"\s*[<>=≤≥≧≦=]\s*(?P<value>\d*\.?\d+))",
    re.IGNORECASE,
)


def extract_mentions(text: str) -> list[dict]:
    mentions = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for m in P_PATTERN.finditer(line):
            try:
                value = float(m.group("value"))
            except ValueError:
                continue
            mentions.append({
                "line": line_no, "raw": m.group("raw").strip(),
                "value": value,
            })
    return mentions


def check(prereg: dict | None, text: str) -> dict:
    mentions = extract_mentions(text)
    frozen = []
    if prereg:
        for t in prereg.get("thresholds") or []:
            try:
                frozen.append({"id": t.get("id", ""), "value": float(t["value"]),
                               "metric": t.get("metric", "")})
            except (KeyError, TypeError, ValueError):
                continue
    for m in mentions:
        m["matches_prereg"] = any(
            abs(m["value"] - f["value"]) < 1e-12 for f in frozen)
        m["verdict"] = "ok" if m["matches_prereg"] else "drift"
    drifts = [m for m in mentions if m["verdict"] == "drift"]
    return {
        "prereg_found": prereg is not None,
        "prereg_frozen_count": len(frozen),
        "frozen": frozen,
        "mentions": mentions,
        "drifts": drifts,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger R07 阈值比对（确定性）")
    parser.add_argument("--manuscript", required=True)
    parser.add_argument("--prereg", default=None, help="预注册/阈值冻结文件（YAML）")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    text = read_text(Path(args.manuscript))
    prereg = None
    if args.prereg:
        prereg_path = Path(args.prereg)
        if not prereg_path.exists():
            raise ElError(f"预注册文件不存在：{args.prereg}", 2)
        prereg = parse_yaml(read_text(prereg_path))
    payload = check(prereg, text)
    out = emit_json(payload)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
