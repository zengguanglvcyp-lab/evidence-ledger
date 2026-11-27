"""check_figures.py — R08 图表数字不可复算的确定性扫描。

扫描稿件中的代码块（md 围栏 ``` / tex verbatim·lstlisting 环境）：
1. 绘图调用中的硬编码数值数组（plot([118.3, 121.8]) 等）→ finding
2. savefig/输出路径硬编码（savefig("output/fig1.png")）→ finding

稿件无代码块但提及图/表 → 降级"转人工清单"（R08 无法确定性判定）。

用法：
    python check_figures.py --manuscript <path> [--out <path>]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import ElError, emit_json, force_utf8_stdio, read_text  # noqa: E402

force_utf8_stdio()

FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\n(.*?)```", re.DOTALL)
TEX_VERBATIM_RE = re.compile(
    r"\\begin\{(?:verbatim|lstlisting|minted\*?)\}(.*?)\\end\{(?:verbatim|lstlisting|minted\*?)\}",
    re.DOTALL)

PLOT_CALL_RE = re.compile(
    r"(?:plot|scatter|bar|barh|hist|pie|imshow|line|ax\.plot|plt\.\w+)\s*\(([^)]*)\)",
    re.IGNORECASE)
NUM_LITERAL = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+)(?![\w.])")
SAVEFIG_RE = re.compile(
    r"(?:savefig|ggsave|to_csv|write_csv|writeto)\s*\(\s*[\"']([^\"']+\.(?:png|pdf|svg|jpg|csv))[\"']\s*\)",
    re.IGNORECASE)
VARIABLE_OUTPUT_RE = re.compile(r"[\"'].*[\"']")  # 硬编码 = 字符串字面量路径


def scan_code(code: str, start_line: int) -> list[dict]:
    findings = []
    for offset, line in enumerate(code.splitlines(), start=1):
        line_no = start_line + offset - 1
        for pm in PLOT_CALL_RE.finditer(line):
            args = pm.group(1)
            literals = [m.group(1) for m in NUM_LITERAL.finditer(args)]
            # 数组式硬编码：同一绘图调用内 ≥2 个数值字面量
            if len(literals) >= 2:
                findings.append({
                    "line": line_no, "kind": "hardcoded_data",
                    "snippet": line.strip(),
                    "values": literals[:20],
                })
        for sm in SAVEFIG_RE.finditer(line):
            findings.append({
                "line": line_no, "kind": "hardcoded_output_path",
                "snippet": line.strip(),
                "path": sm.group(1),
            })
    return findings


def scan_text(text: str) -> dict:
    findings: list[dict] = []
    blocks = 0
    text = text.replace("\r\n", "\n").replace("\r", "\n")  # Windows CRLF 兼容
    # md 围栏
    for m in FENCE_RE.finditer(text):
        blocks += 1
        start_line = text[:m.start()].count("\n") + 1
        findings.extend(scan_code(m.group(1), start_line))
    # tex 环境
    for m in TEX_VERBATIM_RE.finditer(text):
        blocks += 1
        start_line = text[:m.start()].count("\n") + 1
        findings.extend(scan_code(m.group(1), start_line))

    mentions_figures = bool(
        re.search(r"图|表|Figure|Fig\.|Table|插图", text))
    degraded_manual = blocks == 0 and mentions_figures
    return {
        "code_blocks": blocks,
        "findings": findings,
        "degraded_manual_check": degraded_manual,
        "note": ("无代码块且稿件提及图表：R08 降级为人工确认清单"
                 if degraded_manual else ""),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger R08 图表扫描（确定性）")
    parser.add_argument("--manuscript", required=True)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    text = read_text(Path(args.manuscript))
    payload = scan_text(text)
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
