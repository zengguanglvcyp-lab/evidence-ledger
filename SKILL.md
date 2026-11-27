---
name: evidence-ledger
description: "Claim–evidence ledger and audit for empirical research writing（论断—证据台账与证据审计）。Maps every number and claim in a manuscript to precisely resolvable evidence anchors, detects evidence-level overclaiming, qualification loss, caliber drift, censored-data inference and 6 more cross-disciplinary violations (R01–R10), outputs a P0/P1/P2 report and a diff-able persistent ledger — a gate before submission, revision or defense. Use when the user says \"audit my claims/evidence\", \"投稿前审计\", \"返修后核对数字\", \"别让审稿人抓到越级\", \"建数字登记表/证据台账\", \"查一遍数字和证据\", \"claim-evidence audit\", \"evidence ledger\", \"check overclaiming\". Read-only on the manuscript; does NOT verify citations, rewrite prose, or re-run statistics."
allowed-tools: Bash(python:*)
---

# evidence-ledger（论断—证据台账与证据审计）

把"每条论断凭什么成立"固化为可持久化、可 diff、可重放的台账；在投稿、返修、答辩前按跨学科规则做证据门禁。

本技能是**证据审计器**，不是写作器：不改文风、不查引用真伪、不重算统计、不修改原稿。

## 核心原则（不可协商）

1. **门禁只认落盘产物**：台账、登记表、报告、审计清单都是文件；对话里的"已核对"不算数。
2. **确定性优先**：数字抽取、对账、锚点解析、哈希校验交给脚本；LLM（你）只做论断抽取与语义判定。
3. **先证伪再报缺陷**：任何缺陷必须带可精确解析的锚点（文件 + 定位符 + 唯一引文）；前缀/包含匹配一律禁止；解析失败降级"待核（pending）"，不得报 P0。
4. **单一数字源**：正式数字只认 `.evidence-ledger/numbers.csv`；稿件数字与登记表不一致即 P0。
5. **档案只映射不放宽**：profile 决定词汇、维度、层级；不得用 profile 放宽规则判定。
6. **未决不静默**：未知论断类型、未知证据等级记 pending 并计数，不得跳过。
7. **只读**：只写 `<workspace>/.evidence-ledger/`；运行前后校验原稿哈希不变。

## 何时用脚本、何时用模型

| 判定 | 执行者 | 说明 |
|---|---|---|
| 数字是否存在、稿件↔登记表是否一致 | 脚本（确定性） | `scan_numbers` / `reconcile` |
| 锚点是否精确可解析 | 脚本（确定性） | `resolve_anchor`，禁止自己用肉眼或模糊匹配替代 |
| 哈希、只读、provenance 校验 | 脚本（确定性） | `hash_audit` |
| 这句话是否把估算说成了实测 | 你（语义，按规则卡） | 输出 JSON，`span` 必须是引文子串 |
| 论断类型、证据等级归属 | 你（语义） | 等级未知 → pending，不得猜 |

## 工作流

| 意图 | 命令 | 产出 |
|---|---|---|
| 初始化 | `python scripts/el.py init --profile generic --workspace <dir>` | provenance、空登记表、空台账、profile.lock |
| 登记数字 | 用户/agent 编辑 `numbers.csv`（18 列契约，见 references） | 单一数字源 |
| 冻结登记表 | `python scripts/el.py lock --workspace <dir>` | numbers.lock.json |
| 审计（确定性段） | `python scripts/el.py audit --manuscript <path> --workspace <dir>` | audits/<id>/extraction_numbers.json + reconcile.json + thresholds.json（R07） + figure_findings.json（R08） |
| 审计（语义段，你执行） | 按 references/rules.md 规则卡逐条判定 | extraction.json + semantic.jsonl（落盘） |
| 审计（收尾） | `python scripts/el.py finalize --audit <id> --workspace <dir>` | ledger 更新 + report.md（含 R00 锚点自检） |
| 版本对比 | `python scripts/el.py diff --from <id> --to <id> --workspace <dir>` | diff 报告 |
| 重渲染 | `python scripts/el.py report --audit <id> --workspace <dir>` | 与首次一致的报告 |
| 裁决回写 | `python scripts/el.py adjudicate --claim C-xxxx --state confirmed --note "..." --workspace <dir>` | adjudication 字段更新 |

audit 语义段（你执行）的详细操作步骤见 `references/workflow.md`；规则卡全文见 `references/rules.md`。

## 规则集（详见 references/rules.md）

- R00 锚点自检（元规则，所有缺陷的准入关，脚本执行）
- R01 证据等级越级（P0）
- R02 结论限定缺失（P1；摘要/贡献/结论中为 P0）
- R03 分母 / 基准年 / 定义漂移（P0 或 P1）
- R04 跨版本、跨池混表（P0）
- R05 删失或截断数据反推（P0）
- R06 分解 / 相关当因果（P0 或 P1）
- R07 门槛 / 预注册漂移（P0 或 P2）
- R08 图表数字不可复算（P1）
- R09 单一来源缺失 / 哈希失配（P0）
- R10 摘要结论强度超过结果证据（P0）

语义规则统一用规则卡执行，输出 JSON：`{rule, claim_id, verdict, span, reason, needed_evidence, confidence}`；
`span` 必须是引文子串；不确定写 pending，不得写 hit。

## 档案（profiles/）

- `generic.yaml`：五级证据阶梯（E0 情景 → E4 复现）+ 通用限定维度
- `ml.yaml`：合成/基准 < 离线留出 < 在线 A/B < 生产；禁离线外推、测试集调参、单种子当稳定性

profile 合法性在 init 时校验；不得关闭规则，只能调整严重度。用户可用自定义 profile 扩展领域词汇（契约见 references/data-contract.md）。

## 输出契约

- 台账 `ledger.yaml`：claim → 锚点 → 证据 → 状态（supported / qualified / overclaimed / untraceable / contradictory / pending）→ 裁决 → 只追加 history
- 报告：P0/P1/P2 + 待核；每条含锚点、原文、问题、证据（数字 ID/等级/回读值）、可执行修复、关闭条件；报告头机器可读（含未关闭 P0 计数，供编排技能做门禁）
- 审计清单：输入/输出哈希、规则版本、脚本版本、模型 ID（temperature=0）

## 降级模式

无登记表 → 数字全记 R09 未登记并在首行标注；无预注册 → R07 只报 P2；无图表脚本 → R08 转人工清单；docx（MVP 外）→ 拒绝并给 pandoc 转 md 指引。
降级可以少判，不可假判；所有降级在报告首屏可见。

## 资源

- `scripts/`：el.py（入口）、scan_numbers.py、reconcile.py、resolve_anchor.py、check_thresholds.py（R07 确定性比对）、check_figures.py（R08 确定性扫描）、hash_audit.py、report.py、elcore.py（共享库）
- `references/`：rules.md（规则卡全文）、data-contract.md（profile/登记表/台账契约）、workflow.md（audit 语义段操作步骤）、report-format.md（报告模板）、semantic-fixture-guide.md（语义夹具回归方法）
- `profiles/`：generic.yaml、ml.yaml
- `tests/`：每条规则的 hit/miss 夹具 + 确定性回归 runner（规则卡改动必须先过回归，方法见 references/semantic-fixture-guide.md）
- `examples/`：台账与报告示例（虚构数据）

## 与其他能力的边界

引用真伪 → 引用核验类技能；文风与叙事 → 写作润色类技能；代码/交付校验 → 验证回环类技能。
本技能只管"论断 × 证据"的映射、越级与口径。用户要求改稿时先出报告，再交由写作类技能执行。

## 安全与边界

- 不在报告中回显敏感数据；路径一律相对项目根、`/` 分隔；禁止绝对路径进登记表与台账。
- 全部文本 UTF-8 无 BOM；Windows 下脚本显式 `encoding="utf-8"`。
- 退出码：0 成功（可含待核）；2 输入/环境不满足；3 只读校验失败或写路径越界；4 规则/契约版本不兼容。
