"""scan_numbers.py — 确定性数字抽取（md/tex）。

抽取稿件中的数据数字及其上下文；排除年份、章节号、编号、列表序号等非数据数字。
同输入同版本输出逐字节一致（JSON 键排序）。

用法：
    python scan_numbers.py --manuscript <path> [--out <path>]
输出：JSON（extraction_numbers 契约），stdout 或写文件。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import ElError, emit_json, force_utf8_stdio, read_text  # noqa: E402

force_utf8_stdio()

# 数据数字：支持千分位、小数；排除后跟字母/点的粘着形式
NUMBER_RE = re.compile(
    r"(?<![\w.])"
    r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+)"
    r"(?![\w.])"
)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])|\.(?=\s)")

# 行首编号/列表/标题：排除其序号
LEADING_ENUM_RE = re.compile(
    r"^\s*(?:#{1,6}\s+|(?:\d+|[a-zA-Z])[.)、]\s+|(?:\d+\.)+\d*\s*|\[\d+\]\s*)"
)

YEAR_RANGE = range(1900, 2101)

# --- tex 处理：剥离命令参数与注释，标记数学环境 --------------------------
TEX_CMD_ARG_RE = re.compile(
    r"\\(?:cite|ref|eqref|label|url|bibitem|input|include|includegraphics|"
    r"usepackage|documentclass|refstepcounter|pageref|autoref|cref|Cref)\b"
    r"(?:\[[^\]]*\])?\{[^{}]*\}")
TEX_COMMENT_RE = re.compile(r"(?<!\\)%.*$")
MATH_SPAN_RE = re.compile(r"\$\$[^$]*\$\$|\$[^$]*\$|\\\(.*?\\\)|\\\[.*?\\\]")


def _prepare_line(line: str, is_tex: bool):
    """返回 (扫描用行, 数学区间列表)。tex 剥离注释与命令参数（防误报）。"""
    if not is_tex:
        return line, []
    line = TEX_COMMENT_RE.sub("", line)
    line = TEX_CMD_ARG_RE.sub(" ", line)
    math_spans = [(m.start(), m.end()) for m in MATH_SPAN_RE.finditer(line)]
    return line, math_spans


def _is_non_data(match: re.Match, line: str, start: int, raw: str) -> bool:
    """排除规则：年份、编号、序号。"""
    colon_free = raw.replace(",", "")
    try:
        value = float(colon_free)
    except ValueError:
        return True
    is_int = colon_free.isdigit()
    # 1) 年份：1900–2100 的裸整数（无小数、无千分位）
    if is_int and int(value) in YEAR_RANGE:
        return True
    # 2) 行首枚举：序号在行首（标题序号、列表编号）
    prefix = line[:start]
    if LEADING_ENUM_RE.match(line) and prefix.strip() == "":
        return True
    # 3) 紧贴编号符号：如 "表3"、"图2"、"L12"、"[3]"
    before = line[max(0, start - 3):start]
    if re.search(r"(表|图|Fig|Table|Equation|Eq|Section|#|L|No)\s*$", before):
        return True
    return False


def _sentence_context(line: str, start: int, end: int) -> str:
    left = line[:start]
    right = line[end:]
    # 句界：中文句末标点，或英文句点+空白（避免切断小数）
    m_left = re.split(r"(?<=[。！？!?])|\.(?=\s)", left)
    head = m_left[-1] if m_left else ""
    m_right = SENTENCE_SPLIT_RE.split(right, maxsplit=1)
    tail = m_right[0] if m_right else ""
    return f"{head}{line[start:end]}{tail}".strip()


def _unit_hint(line: str, end: int) -> str:
    return line[end:end + 8].strip()


def _to_num(value_norm: str):
    try:
        return float(value_norm)
    except ValueError:
        return None


def scan_text(text: str, file_label: str) -> list[dict]:
    results = []
    seq = 0
    is_tex = file_label.lower().endswith(".tex")
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line, math_spans = _prepare_line(raw_line, is_tex)
        is_table_row = "|" in line
        for match in NUMBER_RE.finditer(line):
            raw = match.group(1)
            if _is_non_data(match, line, match.start(), raw):
                continue
            seq += 1
            value_norm = raw.replace(",", "")
            results.append({
                "local_id": f"X-{seq:04d}",
                "file": file_label,
                "line": line_no,
                "value_raw": raw,
                "value": value_norm,
                "value_num": _to_num(value_norm),
                "unit_hint": _unit_hint(line, match.end()),
                "context": _sentence_context(line, match.start(), match.end()),
                "table_row": is_table_row,
                "math_mode": any(s <= match.start() < e for s, e in math_spans),
            })
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 数字抽取（确定性）")
    parser.add_argument("--manuscript", required=True, help="稿件路径（md/tex）")
    parser.add_argument("--file-label", default=None, help="台账中的相对路径标签")
    parser.add_argument("--out", default=None, help="输出 JSON 路径（默认 stdout）")
    args = parser.parse_args(argv)

    manuscript = Path(args.manuscript)
    if not manuscript.exists():
        print("ERROR manuscript_not_found", file=sys.stderr)
        return 2
    if manuscript.suffix.lower() == ".docx":
        print("ERROR docx_not_supported: pandoc paper.docx -o paper.md", file=sys.stderr)
        return 2

    text = read_text(manuscript)
    label = args.file_label or manuscript.name
    numbers = scan_text(text, label)
    payload = {
        "file": label,
        "count": len(numbers),
        "numbers": numbers,
    }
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
