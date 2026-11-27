"""elcore.py — evidence-ledger 共享核心库。

纯 Python 标准库；为全部脚本提供：
- UTF-8 无 BOM 读写、哈希、路径规范化
- YAML 子集解析/序列化（仅覆盖本项目契约所需的形状，禁止绝对路径入档）
- profile 加载与合法性校验
- 数字登记表（18 列 CSV）读写
- 台账读写（append-only history）

设计要求：同输入同版本 → 输出逐字节一致（JSON 键排序、时间戳只在 manifest）。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

RULES_VERSION = "R00-R10@0.1"
SCRIPT_VERSION = "0.1"

REGISTRY_COLUMNS = [
    "number_id", "metric_name", "value", "unit", "definition", "denominator",
    "base_year", "as_of", "level", "source_kind", "source_file",
    "source_locator", "sha256", "frozen_version", "owner", "status",
    "notes", "updated_at",
]

RULE_SEVERITY = {
    "R01": "P0", "R02": "P1", "R03": "P0", "R04": "P0", "R05": "P0",
    "R06": "P0", "R07": "P0", "R08": "P1", "R09": "P0", "R10": "P0",
}

LEDGER_STATUSES = [
    "supported", "qualified", "overclaimed", "untraceable",
    "contradictory", "pending",
]

CLAIM_TYPES = [
    "numeric", "comparative", "causal", "mechanism",
    "generalization", "feasibility", "descriptive",
]

SOURCE_KINDS = [
    "measured", "official_stat", "estimate", "inference",
    "scenario", "literature",
]


class ElError(Exception):
    """带用户可读消息的错误；由 el.py 捕获并转换为退出码。"""

    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- 文本与哈希

def read_text(path: Path) -> str:
    data = Path(path).read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8")


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_ws(text: str) -> str:
    """锚点归一化：CRLF→LF、\t→空格、连续空白折叠为单空格、首尾去空白。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\t", " ")
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def rel_posix(path: Path, root: Path) -> str:
    """相对工作区根、/ 分隔的路径；跨盘符等无法相对化时保留原路径。"""
    path, root = Path(path), Path(root)
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        return str(path).replace(os.sep, "/")
    if rel.startswith(".."):
        return str(path).replace(os.sep, "/")
    return rel.replace(os.sep, "/")


def force_utf8_stdio() -> None:
    """Windows GBK 控制台下强制 UTF-8 输出，避免乱码/UnicodeEncodeError。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def emit_json(obj) -> str:
    """确定性 JSON：键排序、紧凑分隔符、ensure_ascii=False、结尾换行。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      indent=2, separators=(",", ": ")) + "\n"


# ---------------------------------------------------------------- YAML 子集

_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")


def _parse_scalar(raw: str):
    raw = raw.strip()
    if raw == "" or raw == "~" or raw == "null":
        return None
    if raw == "[]":
        return []
    if raw == "{}":
        return {}
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        try:
            return json.loads(raw)
        except ValueError:
            return raw[1:-1]
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if raw in ("true", "True"):
        return True
    if raw in ("false", "False"):
        return False
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if inner == "":
            return []
        return [_parse_scalar(part) for part in _split_flow(inner)]
    if raw.startswith("{") and raw.endswith("}"):
        inner = raw[1:-1].strip()
        if inner == "":
            return {}
        result = {}
        for part in _split_flow(inner):
            k, _, v = part.partition(":")
            result[k.strip()] = _parse_scalar(v)
        return result
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw):
        return float(raw)
    return raw


def _split_flow(inner: str):
    """按逗号切分 flow 序列，尊重引号。"""
    parts, buf, quote = [], "", None
    for ch in inner:
        if quote:
            buf += ch
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf += ch
        elif ch == ",":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


def _content_lines(text: str):
    out = []
    for raw in text.splitlines():
        stripped = raw.lstrip(" ")
        if stripped == "" or stripped.startswith("#"):
            continue
        out.append((len(raw) - len(stripped), stripped.rstrip()))
    return out


def parse_yaml(text: str):
    """解析本项目契约所需的 YAML 子集（嵌套 map / 列表 / flow / 标量）。"""
    lines = _content_lines(text)
    if not lines:
        return {}
    obj, next_i = _parse_block(lines, 0, lines[0][0])
    if next_i != len(lines):
        raise ElError("YAML 解析失败：存在未消费的行（缩进不规则）", 4)
    return obj


def _parse_block(lines, i, indent):
    if lines[i][1].startswith("- "):
        return _parse_list(lines, i, indent)
    return _parse_map(lines, i, indent)


def _parse_map(lines, i, indent):
    result = {}
    while i < len(lines):
        cur_indent, content = lines[i]
        if cur_indent < indent:
            break
        if cur_indent > indent or content.startswith("- "):
            raise ElError(f"YAML 解析失败：意外的缩进（行 {i + 1}）", 4)
        key, sep, rest = content.partition(":")
        if not sep:
            raise ElError(f"YAML 解析失败：缺少冒号（行 {i + 1}）", 4)
        key = key.strip()
        rest = rest.strip()
        i += 1
        if rest == "":
            if i < len(lines) and lines[i][0] >= indent and lines[i][1].startswith("- "):
                value, i = _parse_list(lines, i, lines[i][0])
            elif (i < len(lines) and lines[i][0] > indent
                  and (lines[i][1].startswith("[") or lines[i][1].startswith("{"))):
                # 换行书写的 flow 序列/映射
                value = _parse_scalar(lines[i][1])
                i += 1
            elif i < len(lines) and lines[i][0] > indent:
                value, i = _parse_block(lines, i, lines[i][0])
            else:
                value = None
        else:
            value = _parse_scalar(rest)
        result[key] = value
    return result, i


def _parse_list(lines, i, indent):
    items = []
    while i < len(lines):
        cur_indent, content = lines[i]
        if cur_indent != indent or not content.startswith("- "):
            if cur_indent < indent:
                break
            raise ElError(f"YAML 解析失败：列表项缩进不一致（行 {i + 1}）", 4)
        rest = content[2:].strip()
        if rest == "":
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                value, i = _parse_block(lines, i, lines[i][0])
            else:
                value = None
            items.append(value)
        elif re.match(r"^[^:\s]+:(\s|$)", rest):
            # "- key: value" 开头的字典项：把它视作缩进 +2 的 map 首行继续解析
            virtual = [(indent + 2, rest)] + [
                (ind, c) for ind, c in lines[i + 1:]
            ]
            value, consumed = _parse_map(virtual, 0, indent + 2)
            i += consumed
            items.append(value)
        else:
            items.append(_parse_scalar(rest))
            i += 1
    return items, i


def _dump_scalar(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise ElError(f"无法序列化的标量类型：{type(value).__name__}", 4)


def _dump_flow(value) -> str:
    return "[" + ", ".join(_dump_scalar(v) for v in value) + "]"


def _dump_block(value, indent) -> list[str]:
    pad = " " * indent
    lines = []
    if isinstance(value, dict):
        for key, val in value.items():
            if isinstance(val, dict) and val:
                lines.append(f"{pad}{key}:")
                lines.extend(_dump_block(val, indent + 2))
            elif isinstance(val, list) and val:
                lines.append(f"{pad}{key}:")
                lines.extend(_dump_block(val, indent + 2))
            elif isinstance(val, list):
                lines.append(f"{pad}{key}: []")
            elif isinstance(val, dict):
                lines.append(f"{pad}{key}: {{}}")
            else:
                lines.append(f"{pad}{key}: {_dump_scalar(val)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item:
                first = True
                sub = _dump_block(item, indent + 2)
                for ln in sub:
                    if first:
                        lines.append(pad + "- " + ln[indent + 2:])
                        first = False
                    else:
                        lines.append(ln)
            elif isinstance(item, list):
                lines.append(f"{pad}- {_dump_flow(item)}")
            else:
                lines.append(f"{pad}- {_dump_scalar(item)}")
    return lines


def dump_yaml(obj) -> str:
    return "\n".join(_dump_block(obj, 0)) + "\n"


# ---------------------------------------------------------------- profile

def load_profile(path: Path) -> dict:
    profile = parse_yaml(read_text(path))
    validate_profile(profile)
    return profile


def validate_profile(profile: dict) -> None:
    for field in ("id", "version"):
        if not profile.get(field):
            raise ElError(f"profile 缺少必填字段 {field}")
    levels = profile.get("evidence_levels") or []
    if len(levels) < 2:
        raise ElError("profile 至少需要 2 个证据等级")
    ids = [lv.get("id") for lv in levels]
    if len(set(ids)) != len(ids):
        raise ElError("profile 证据等级 id 不唯一")
    claim_types = set(profile.get("claim_types") or CLAIM_TYPES)
    for dim in profile.get("scope_dimensions") or []:
        unknown = set(dim.get("required_for") or []) - claim_types
        if unknown:
            raise ElError(
                f"scope_dimension {dim.get('id')} 引用了未声明的论断类型：{sorted(unknown)}")
    for fi in profile.get("forbidden_inferences") or []:
        if not fi.get("from") or not fi.get("to"):
            raise ElError("forbidden_inferences 条目的 from/to 不得为空")
    overrides = profile.get("rule_overrides") or {}
    bad = [k for k, v in overrides.items()
           if (isinstance(v, dict) and "disabled" in v) or v == "disabled"]
    if bad:
        raise ElError(f"rule_overrides 不允许关闭规则：{bad}")
    unknown_rules = [k for k in overrides if k not in RULE_SEVERITY]
    if unknown_rules:
        raise ElError(f"rule_overrides 引用了未定义的规则：{unknown_rules}")


def level_ids(profile: dict) -> list[str]:
    return [lv["id"] for lv in profile.get("evidence_levels") or []]


# ---------------------------------------------------------------- 工作区

def el_dir(workspace: Path) -> Path:
    return Path(workspace) / ".evidence-ledger"


def require_init(workspace: Path) -> Path:
    d = el_dir(workspace)
    if not (d / "provenance.yaml").exists():
        raise ElError(
            f"工作区未初始化：缺少 {rel_posix(d, workspace)}；请先运行 el.py init", 2)
    return d


def load_provenance(workspace: Path) -> dict:
    return parse_yaml(read_text(el_dir(workspace) / "provenance.yaml"))


def save_provenance(workspace: Path, prov: dict) -> None:
    write_text(el_dir(workspace) / "provenance.yaml", dump_yaml(prov))


def load_ledger(workspace: Path) -> dict:
    path = el_dir(workspace) / "ledger.yaml"
    if not path.exists():
        raise ElError("ledger.yaml 不存在，请先 init", 2)
    return parse_yaml(read_text(path))


def save_ledger(workspace: Path, ledger: dict) -> str:
    text = dump_yaml(ledger)
    write_text(el_dir(workspace) / "ledger.yaml", text)
    return sha256_text(text)


def load_profile_locked(workspace: Path) -> dict:
    path = el_dir(workspace) / "profile.lock"
    if not path.exists():
        raise ElError("profile.lock 不存在，请先 init", 2)
    return parse_yaml(read_text(path))


# ---------------------------------------------------------------- 登记表

def registry_path(workspace: Path) -> Path:
    return el_dir(workspace) / "numbers.csv"


def read_registry(workspace: Path) -> list[dict]:
    path = registry_path(workspace)
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = []
        for row in reader:
            rows.append({k: (row.get(k) or "").strip() for k in REGISTRY_COLUMNS})
        return rows


def empty_registry_text() -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(REGISTRY_COLUMNS)
    return buf.getvalue()


def parse_value(raw: str):
    """解析登记表 value：数字 / low..high 区间 / 无法解析 → None。"""
    raw = (raw or "").strip().replace(",", "")
    if re.match(r"^-?\d+(\.\d+)?\.\.-?\d+(\.\d+)?$", raw):
        low, high = raw.split("..", 1)
        return ("range", float(low), float(high))
    if re.match(r"^-?\d+(\.\d+)?$", raw):
        return ("num", float(raw), None)
    return None


# ---------------------------------------------------------------- 定位符

def parse_locator(locator: str):
    """解析定位符，返回结构化 dict；无法解析返回 None。

    - "L123" / "L100-L105"  → {"kind": "line", "start", "end"}
    - "table:<表名>/row:<r>/col:<c>" → {"kind": "table", ...}（col/row 可省略部分段）
    """
    locator = (locator or "").strip()
    m = re.match(r"^L(\d+)(?:-L?(\d+))?$", locator)
    if m:
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        return {"kind": "line", "start": start, "end": end}
    m = re.match(r"^table:(.+?)(?:/row:(\d+))?(?:/col:(\d+))?$", locator)
    if m:
        return {"kind": "table", "table": m.group(1),
                "row": int(m.group(2)) if m.group(2) else None,
                "col": int(m.group(3)) if m.group(3) else None}
    return None


def quote_hash(quote: str) -> str:
    """归一化引文的哈希——驳回记忆的关联键（claim_id 漂移时仍可关联）。"""
    return sha256_text(normalize_ws(quote))


def find_anchors(text: str, quote: str):
    """在归一化文本中精确定位引文；返回 (occurrences, line_spans, norm_lines)。

    禁止前缀/包含模糊命中：只在归一化后的全文中找**全等**子串，
    并把归一化字符位置映射回原始行号。
    """
    norm_quote = normalize_ws(quote)
    if not norm_quote:
        return 0, [], []
    norm_full = normalize_ws(text)
    occurrences = [m.start() for m in
                   re.finditer(re.escape(norm_quote), norm_full)]
    # 归一化位置 → 原文行号映射
    line_starts = [0]
    for ch_index, ch in enumerate(text.replace("\r\n", "\n").replace("\r", "\n")):
        if ch == "\n":
            line_starts.append(ch_index + 1)
    norm_to_orig = _norm_mapping(text)
    line_spans = []
    for pos in occurrences:
        orig_start = norm_to_orig[pos] if pos < len(norm_to_orig) else None
        orig_end = (norm_to_orig[pos + len(norm_quote) - 1]
                    if pos + len(norm_quote) - 1 < len(norm_to_orig) else None)
        if orig_start is None or orig_end is None:
            continue
        start_line = bisect_line(line_starts, orig_start)
        end_line = bisect_line(line_starts, orig_end)
        line_spans.append((start_line, end_line))
    return len(occurrences), line_spans, norm_full.split("\n")


def bisect_line(line_starts, offset: int) -> int:
    lo, hi = 0, len(line_starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if line_starts[mid] <= offset:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1  # 1-based


def _norm_mapping(text: str):
    """归一化文本每个字符对应的原文字符偏移（无法映射处为 None）。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    mapping = []
    pending_space = False
    for i, ch in enumerate(text):
        if ch == "\t":
            ch = " "
        if ch == " ":
            if pending_space:
                continue
            pending_space = True
            mapping.append(i)
        else:
            pending_space = False
            mapping.append(i)
    # 首尾去空白：裁掉前导/尾随空白的映射
    while mapping and text[mapping[0]] == " ":
        mapping.pop(0)
    return mapping


def resolve_anchor_in_text(text: str, locator: str, quote: str) -> dict:
    """R00 锚点解析：存在、唯一、归一化全等、行号校正。"""
    result = {
        "ok": False, "occurrences": 0, "lines": [],
        "corrected_locator": None, "correction": None, "error": None,
    }
    occ, spans, _ = find_anchors(text, quote)
    result["occurrences"] = occ
    if occ == 0:
        result["error"] = "quote_not_found"
        return result
    if occ > 1:
        result["error"] = "ambiguous"
        return result
    start, end = spans[0]
    result["ok"] = True
    result["lines"] = [start, end] if start != end else [start]
    parsed = parse_locator(locator)
    expected = f"L{start}" if start == end else f"L{start}-L{end}"
    result["corrected_locator"] = expected
    if parsed and parsed.get("kind") == "line" and (
            parsed["start"] != start or parsed["end"] != end):
        result["correction"] = f"{locator} → {expected}"
    return result


# ---------------------------------------------------------------- schema 校验

def validate_extraction_entry(entry: dict, index: int) -> None:
    """extraction.json 逐条 schema 校验（finalize 入口执行，失败退出码 2）。"""
    anchor = entry.get("anchor") or {}
    if not isinstance(anchor, dict) or not str(anchor.get("quote", "")).strip():
        raise ElError(f"extraction.json 第 {index} 条缺少 anchor.quote（无引文不得入台账）", 2)
    if not str(anchor.get("file", "")).strip() or not str(anchor.get("locator", "")).strip():
        raise ElError(f"extraction.json 第 {index} 条 anchor 缺少 file/locator", 2)
    ctype = entry.get("type", "descriptive")
    if ctype not in CLAIM_TYPES:
        raise ElError(f"extraction.json 第 {index} 条 type 非法：{ctype}"
                      f"（允许 {CLAIM_TYPES}）", 2)


def validate_semantic_line(line_obj: dict, line_no: int) -> None:
    """semantic.jsonl 逐行 schema 校验（finalize 入口执行）。"""
    rule = line_obj.get("rule", "")
    if rule not in RULE_SEVERITY:
        raise ElError(f"semantic.jsonl 第 {line_no} 行 rule 非法：{rule}", 2)
    if not str(line_obj.get("claim_id", "")).strip():
        raise ElError(f"semantic.jsonl 第 {line_no} 行缺少 claim_id", 2)
    verdict = line_obj.get("verdict")
    if verdict not in ("hit", "near_miss", "pending"):
        raise ElError(f"semantic.jsonl 第 {line_no} 行 verdict 非法：{verdict}", 2)
    if verdict == "hit" and not str(line_obj.get("span", "")).strip():
        raise ElError(f"semantic.jsonl 第 {line_no} 行 verdict=hit 必须给出 span", 2)
