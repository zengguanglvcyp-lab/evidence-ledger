"""resolve_anchor.py — 锚点精确解析与回读（R00 元规则的执行者）。

空白归一化后全等；引文必须唯一；行号漂移但引文唯一时报告校正。
禁止 startswith/contains/正则模糊命中（内部实现只做归一化后的精确子串全等计数）。

用法：
    python resolve_anchor.py --file <path> --locator "L123" --quote "……"
输出 JSON：{ok, occurrences, lines, corrected_locator, correction, error}
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elcore import (ElError, emit_json, force_utf8_stdio, read_text,  # noqa: E402
                    resolve_anchor_in_text)

force_utf8_stdio()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="evidence-ledger 锚点解析（R00）")
    parser.add_argument("--file", required=True, help="锚点文件路径")
    parser.add_argument("--locator", required=True, help='定位符，如 "L123" 或 "L100-L105"')
    parser.add_argument("--quote", required=True, help="精确引文")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        result = {"ok": False, "occurrences": 0, "lines": [],
                  "corrected_locator": None, "correction": None,
                  "error": "file_not_found"}
        sys.stdout.write(emit_json(result))
        return 1
    text = read_text(path)
    result = resolve_anchor_in_text(text, args.locator, args.quote)
    sys.stdout.write(emit_json(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ElError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        sys.exit(exc.code)
