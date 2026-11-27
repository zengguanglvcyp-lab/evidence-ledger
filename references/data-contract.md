# 数据契约

定义四类落盘产物：profile、provenance、数字登记表、论断台账，以及目录结构与锚点规范。
所有格式均为纯文本，UTF-8 无 BOM，可进 git、可 diff。

## 1. 目录结构

```
<workspace>/.evidence-ledger/
├─ profile.lock            # 采用的档案与版本，审计时不可变
├─ provenance.yaml         # 输入文件登记
├─ numbers.csv             # 数字登记表（单一数字源，永不自动修改）
├─ numbers.lock.json       # lock 命令产物：逐数字哈希 + 时间 + 版本
├─ ledger.yaml             # 论断台账
├─ reports/
│  └─ report_YYYYMMDD-HHMM.md
└─ audits/
   └─ <audit_id>/
      ├─ manifest.json     # 输入哈希、profile、规则版本、脚本版本、模型 ID、时间
      ├─ extraction_numbers.json  # 确定性数字抽取结果
      ├─ reconcile.json    # 对账结果
      ├─ thresholds.json   # R07 确定性阈值比对（check_thresholds）
      ├─ figure_findings.json  # R08 确定性图表扫描（check_figures）
      ├─ audit_snapshot.json   # 台账快照（finalize 落盘，供 diff）
      ├─ extraction.json   # 论断抽取（agent 语义段产物）
      ├─ semantic.jsonl    # 语义规则判定（agent 语义段产物）
      └─ anchor-log.jsonl  # R00 锚点自检逐条日志
```

**只读保证**：审计只写 `.evidence-ledger/`；拒绝写入稿件、数据目录或任何冻结路径；运行前后校验原稿哈希不变，变化即失败退出（退出码 3）。

## 2. profile 契约

```yaml
id: generic                  # 必填，档案 ID
version: 0.1                 # 必填
extends: generic             # 可选，继承基线档案
language: [zh, en]           # 支持语言
description: "……"            # 适用场景一句话

evidence_levels:             # 有序阶梯，至少 2 级；id 唯一
  - id: E0
    name: 研究自设/情景
    definition: "……"
    examples: ["……"]

evidence_subtypes: []        # 可选：档案特有子类型，映射到某一级
# 例：{id: SUBTYPE-X, name: ……, level: E2}

claim_types:                 # 论断类型枚举
  [numeric, comparative, causal, mechanism, generalization, feasibility, descriptive]

scope_dimensions:            # 限定维度：论断类型 → 必需维度
  - id: candidate_pool
    name: 候选池
    required_for: [comparative, generalization]

forbidden_inferences: []     # 禁止反推清单
# 例：{from: 截断观测, to: 潜变量, reason: "……"}

strength_verbs:              # 动词 → 最低证据等级（触发 R01 的依据）
  E3: [实测, 观测, 验证, 证明, 测量]
  E2: [估算, 推算, 测算, 统计]
  E0: [情景设定, 假设, 设定为]

table_rules: {}              # 可选：表格纪律
rule_overrides: {}           # 仅允许调整严重度，不允许关闭规则
```

**合法性校验**（init 时执行）：等级 id 唯一且有序；required_for 引用的论断类型已声明；forbidden_inferences 的 from/to 非空；rule_overrides 不得含 "disabled"；不得新增未在规则清单中的规则。

## 2b. 预注册/阈值冻结文件（role=prereg，R07 确定性比对的基准）

```yaml
prereg_version: 1
frozen_at: "2026-01-01T00:00:00+08:00"
thresholds:
  - id: T1
    metric: "主要比较显著性水平"
    comparison: "<"
    value: 0.05
```

`check_thresholds.py` 从稿件抽取判据阈值（p 值、显著性水平、"阈值/判据/cutoff" 关键句数值），与冻结值精确比对；不一致 → drift（finalize 自动转 R07 claim）。无 prereg 文件 → R07 只报 P2"无预注册记录"。

## 2c. 台账快照 audit_snapshot.json（finalize 落盘，diff 的输入）

```json
{"audit_id": "……", "claims": [{
  "id": "C-0001", "quote_hash": "……", "locator": "L123",
  "status": "overclaimed", "violations": ["R01"], "severity": "P0",
  "scope": {"candidate_pool": "NA", "scenario": "……"},
  "evidence_levels": ["E0"], "adjudication_state": "pending"
}]}
```

`diff` 比较 from/to 两个快照：新增/删除论断、状态迁移、违规变化、**限定词丢失**（scope 维度从有值变为缺失/NA）、证据等级变化。claim 以 `quote_hash`（归一化引文哈希）关联，claim_id 漂移不影响对比。

## 2d. 台账条目 quote_hash 与驳回记忆

ledger 每条 claim 带 `quote_hash`（归一化引文的 sha256）。用户驳回某 claim 后，后续审计再次出现**同一引文**（即使 claim_id 不同）时，finalize 自动继承驳回裁决并在报告归入"已驳回（不再上报）"折叠区。

## 3. provenance.yaml

```yaml
version: 1
created_at: "2026-01-01T00:00:00+08:00"
files:
  - path: "manuscript/paper.md"      # 相对工作区根，统一 / 分隔，禁止绝对路径
    role: manuscript               # manuscript | data | registry | prereg | other
    sha256: "<64 hex>"
    size: 12345
    mtime: "2026-01-01T00:00:00+08:00"
    encoding: utf-8
    imported_at: "2026-01-01T00:00:00+08:00"
```

## 4. 数字登记表 numbers.csv（18 列）

UTF-8，逗号分隔，首行表头，RFC 4180 转义：

| 列 | 含义 | 必填 |
|---|---|---|
| number_id | 唯一 ID，`N-0001` 递增 | 是 |
| metric_name | 指标名（与正文用词对应） | 是 |
| value | 数值或区间（区间用 `low..high`） | 是 |
| unit | 单位 | 是 |
| definition | 口径定义（分子/分母/统计规则） | 是 |
| denominator | 分母（无则写 `NA`） | 是 |
| base_year | 基准年（无则写 `NA`） | 是 |
| as_of | 数据时点/适用日期 | 是 |
| level | 证据等级（profile 中的 id） | 是 |
| source_kind | measured / official_stat / estimate / inference / scenario / literature | 是 |
| source_file | 来源文件相对路径 | 是 |
| source_locator | 行号、表/行/列或 DOI 等定位符 | 是 |
| sha256 | 来源文件哈希（lock 时校验） | 是 |
| frozen_version | 冻结版本标签（如 `v1`、`v2-R`） | 否 |
| owner | 责任人 | 是 |
| status | active / superseded / pending | 是 |
| notes | 备注（含不确定性说明） | 否 |
| updated_at | 最后变更时间 | 是 |

**规则**：同一 `metric_name + definition + base_year + frozen_version` 只允许一个 active 值；替换必须把旧行标 `superseded` 并新增行，**禁止原地改值**。

## 5. 论断台账 ledger.yaml

```yaml
ledger_version: 1
profile: generic@0.1
manuscript:
  path: "manuscript/paper.md"
  sha256: "<64 hex>"
registry_lock: "<numbers.lock.json 的 sha256>"
claims:
  - id: C-0001
    anchor:
      file: "manuscript/paper.md"
      locator: "L123"                 # L起[-L止] 或 table:<表名>/row:<r>/col:<c>
      quote: "样本村实测人均年收入为 2.84 万元"   # 空白归一化后精确且唯一
    text: "（论断完整句）"
    type: numeric                     # claim_types 枚举
    numbers: [N-0001]                 # 引用的登记数字
    evidence:
      - ref: "numbers.csv#N-0001"
        level: E0
        sha256: "<来源文件哈希>"
    scope:                            # 按 profile 必填维度
      candidate_pool: "NA"
      scenario: "弹性 0.4 情景"
    status: overclaimed               # 见状态枚举
    pending_reason: ""                # status=pending 时必填
    violations: [R01]
    adjudication:                     # 用户裁决
      state: pending                  # pending | confirmed | rejected | deferred
      note: ""
      by: ""
      at: ""
    audit:
      version: "evidence-ledger@0.1"
      audit_id: "20260101-0000"
      ruleset: "R00-R10@0.1"
    history: []                       # 状态迁移记录（append-only）
```

**状态枚举**：

| status | 含义 |
|---|---|
| supported | 证据等级与论断强度匹配，限定齐全，数字对账通过 |
| qualified | 论断可成立但缺限定/口径（对应 P1） |
| overclaimed | 论断强度超过证据（对应 P0） |
| untraceable | 数字或证据无法追溯到登记表（对应 P0） |
| contradictory | 与登记表或其他位置数字矛盾（对应 P0） |
| pending | 锚点无法解析、等级未知或类型未识别（记入待核） |

**history 只追加**：每次 audit 写入一条 `{audit_id, from, to, violations, at}`，不覆盖旧状态。

## 6. audit manifest（manifest.json）

```json
{
  "audit_id": "20260101-0000",
  "profile": "generic@0.1",
  "ruleset": "R00-R10@0.1",
  "inputs": [{"path": "manuscript/paper.md", "sha256": "..."}],
  "registry_lock_sha256": "...",
  "scripts": {"scan_numbers": "0.1", "reconcile": "0.1", "resolve_anchor": "0.1", "hash_audit": "0.1"},
  "model": {"id": "<agent 模型标识>", "temperature": 0},
  "outputs": {"ledger_sha256": "...", "report_sha256": "..."},
  "started_at": "...",
  "finished_at": "..."
}
```

## 7. 锚点规范

1. 锚点 = 文件 + 定位符 + 精确引文（三者齐全）。
2. 引文匹配前归一化：CRLF→LF；`\t`→空格；连续空白折叠为单空格；首尾去空白。归一化后必须**全等**。
3. 引文必须在目标文件中**唯一**；出现 2 次及以上 → 锚点歧义 → `pending`。
4. 数字类缺陷必须回读锚点处的值、分母、口径字段后再落判；只回读"行存在"不算。
5. 定位符与引文不一致（行号漂移但引文唯一）时，以引文为准并把新行号写回台账，同时在锚点日志记"行号校正"。
6. **禁止**：`startswith` / `contains` / 正则模糊命中 / 跨段拼接。

## 8. 编码与兼容

- 全部文本 UTF-8 无 BOM；Windows 下读写显式 `encoding="utf-8"`。
- 路径统一相对工作区根、`/` 分隔；禁止绝对路径进入登记表与台账（审计清单除外，按需记录）。
- CSV 字段含逗号/引号时按 RFC 4180 转义；数值列不写千分位。
