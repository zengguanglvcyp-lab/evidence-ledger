# 接口与工作流

技能由 agent 编排、脚本执行。对用户暴露五个意图：**init / lock / audit / diff / report**（外加 finalize 与 adjudicate 两个实现性命令）。
audit 分三段：**确定性段（脚本）→ 语义段（agent）→ 收尾段（脚本）**。所有命令默认只写 `<workspace>/.evidence-ledger/`。

## 1. 命令总表

| 意图 | 调用示例 | 读 | 写 |
|---|---|---|---|
| 初始化 | `python scripts/el.py init --profile generic --workspace <dir>` | 工作区文件 | provenance、空登记表、空台账、profile.lock |
| 冻结登记表 | `python scripts/el.py lock --workspace <dir>` | numbers.csv | numbers.lock.json |
| 审计·确定性段 | `python scripts/el.py audit --manuscript <path> --workspace <dir>` | 稿件、登记表、lock | audits/<id>/extraction_numbers.json、reconcile.json、manifest |
| 审计·语义段 | agent 按 rules.md 执行（见下） | 稿件、extraction_numbers、reconcile、登记表 | extraction.json、semantic.jsonl |
| 审计·收尾段 | `python scripts/el.py finalize --audit <id> --workspace <dir>` | extraction.json、semantic.jsonl、稿件 | ledger 更新、anchor-log、report |
| 版本对比 | `python scripts/el.py diff --from <id> --to <id> --workspace <dir>` | 两次 audit 快照（audit_snapshot.json） | reports/diff_*.md（含新增/删除论断、状态迁移、**限定词丢失**、证据等级变化） |
| 重渲染 | `python scripts/el.py report --audit <id> --workspace <dir>` | 台账与审计清单 | 报告（内容与首次一致） |
| 裁决回写 | `python scripts/el.py adjudicate --claim C-0001 --state confirmed --note "..." --workspace <dir>` | ledger | ledger.adjudication 更新 |
| 校验 | `python scripts/el.py verify --workspace <dir>` | provenance、lock、稿件哈希 | 仅 stdout |

用户不必记脚本参数——agent 按 SKILL.md 的流程调用；脚本参数是契约的一部分，便于 CI 或手工复核。

## 2. audit 三段流水线

### 第一段：确定性（脚本，`audit` 命令）

1. **输入校验**：稿件与登记表存在；哈希与 provenance 一致；profile.lock 可读；否则失败退出（退出码 2），不做半程审计。稿件为 docx → 退出码 2，输出 pandoc 转换指引。
2. **数字抽取（确定性）**：从 md/tex 抽取数字及其上下文（±1 句、所在表格行）；排除年份、章节号、编号等非数据数字；输出 `extraction_numbers.json`（键排序，逐字节可复现）。
3. **对账（确定性）**：逐数字匹配登记表 → `matched / mismatched / unregistered`；同时执行 R03/R04 的可判定部分（定义冲突、版本混表、分母缺失）；写 `reconcile.json`，并生成 audit_id 与 manifest。

### 第二段：语义（agent 执行，全部落盘）

4. **论断抽取（agent）**：通读稿件，抽取候选论断（数字论断、比较、因果、机制、泛化、可行、描述性），每条必须带**精确引文**与锚点；不得编造数字引用。输出 `audits/<id>/extraction.json`（数组，元素含 `anchor{file,locator,quote}`、`text`、`type`、`numbers[]`、`scope{}`）。对每条锚点先调 `resolve_anchor.py` 验证；验证失败的条目直接标 `pending`。
5. **证据映射（agent + 登记表）**：为论断挂接数字 ID 与证据等级；只能引用登记表已有条目；找不到 → 该论断标 `untraceable` + R09。
6. **语义规则判定（agent）**：R01/R02/R05/R06/R10 逐条用 `references/rules.md` 规则卡执行；每条输出一行 JSON 追加到 `semantic.jsonl`：`{rule, claim_id, verdict(hit|near_miss|pending), span, reason, needed_evidence, confidence}`；`span` 必须是引文子串。

**语义段指派清单（agent 必须逐项过，不得跳步）**：

| 项 | 输入 | 判定 |
|---|---|---|
| R03 分项之和 > 总数 | reconcile.json matched 数字 + 稿件表格锚点 | 分项和超总数 → hit（确定性阶段无指标结构知识，由 agent 判） |
| R04 混表上下文 | reconcile.json 多版本条目 + 稿件上下文 | 同段/同表/同论断混用版本且非显式并列对比 → hit |
| R07 确定性比对结果复核 | thresholds.json 的 drifts（脚本已比对） | 确认/改判；drifts 已由 finalize 自动转 claim，agent 只需复核上下文豁免（预注册后、结果前的有记录修订） |
| R08 人工确认 | figure_findings.json + degraded 标注 | 脚本命中项复核误报防护（"示意"标注）；转人工清单项列出待人工核对图号 |
| R09 metric_hint 归属 | extraction_numbers.json + reconcile.json unregistered 项 | 为未登记数字补 metric_hint（如稿件指标名与登记表对应但值不符 → mismatched），转记 deterministic_violations |

**语义段产物契约（finalize 强校验，违规退出码 2）**：extraction.json 每条必须有 `anchor{file,locator,quote}`（quote 非空）与合法 `type`；semantic.jsonl 每行必须有合法 `rule`、`claim_id`、`verdict∈{hit,near_miss,pending}`，`verdict=hit` 必须给 `span`。

### 第三段：确定性（脚本，`finalize` 命令）

7. **锚点自检（R00）**：对 semantic.jsonl 中所有 `verdict=hit` 的条目**以及 R07/R08 确定性发现自动生成的 claim** 执行精确解析与回读；失败者降级 `pending` 并写 anchor-log.jsonl。
8. **落盘**：更新 ledger（append history；含 quote_hash 与驳回继承）、写 audit manifest、落盘 audit_snapshot.json（供 diff）。
9. **渲染报告**：按 report-format.md 生成 P0/P1/P2 + 待核；报告头写清输入哈希与 lock 哈希、未关闭 P0 计数。

**禁止**：跳步；在语义段"顺便"做确定性判定；报告不从落盘产物渲染。

## 3. 确定性要求

- 同一输入、同一规则版本：数字抽取、对账、锚点解析、哈希校验的结果**逐字节一致**（JSON 键排序、无时间戳正文）。
- agent 语义段：按 SKILL.md 执行，抽取与判定结果全部落盘；报告从台账渲染，重渲染不重新执行语义判定。
- `audit_id` 由输入哈希 + 规则版本生成（`YYYYMMDD-HHMM` 仅作可读前缀），同输入重复审计复用同一 ID 并提示"无变化"。

## 4. 降级模式（必须显式标注）

| 缺失 | 行为 | 报告标注 |
|---|---|---|
| 无数字登记表 | 仍执行论断抽取与语义规则；全部数字记 R09 未登记 | 首行横幅"无登记表：R09 为全量噪声，仅供结构检查" |
| 无预注册/阈值文件 | R07 只报 P2"无预注册记录"，不判漂移 | 对应项标注"无基准" |
| 无图表生成脚本 | R08 降为"人工确认"清单 | 对应项标注"待人工" |
| docx 输入（MVP 外） | 拒绝并在指引中给出 pandoc 转 md 命令 | 退出码 2 |

**原则**：降级可以少判，不可假判；所有降级在报告首屏可见。

## 5. 只读与安全

- 运行前后对稿件与数据文件做哈希比对；不一致 → 退出码 3，报告作废。
- 写路径白名单：仅 `<workspace>/.evidence-ledger/`；路径解析后若落在冻结清单 → 拒绝。
- 覆盖写仅限 `reports/` 新文件与 `ledger.yaml`（追加式更新）；`numbers.csv` 永不自动修改。
- 不在报告中回显敏感数据；来源路径按相对路径展示。

## 6. 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功（可含待核项） |
| 2 | 输入/环境不满足，未开始审计 |
| 3 | 只读校验失败或写路径越界 |
| 4 | 规则/契约版本不兼容（如台账 schema 升级未迁移） |

## 7. 与外部流程的集成

- **上游**：研究执行期维护 numbers.csv 与冻结清单；本技能只读引用。
- **下游**：报告交写作润色类技能做措辞重写；引用问题转引用核验类技能；修正后再次 audit，用 diff 验证"缺陷已关闭且未引入新越级"。
- **编排**：外部编排流程可将 `finalize` 后的报告头（机器可读，含 `open_p0` 计数）与退出码用作投稿/返修出口门禁：存在未关闭 P0 时阻断"可投稿"状态。

## 8. 性能预算

- 5 万字稿件 + 2,000 条登记数字：确定性步骤 ≤60 秒；含语义段的完整审计 ≤5 分钟。
- 超限时输出阶段进度与已耗时，禁止无输出长跑。

## 9. 用户可见的裁决接口

报告每条缺陷附"裁决"栏：`确认 / 驳回 / 待核`。agent 将用户裁决经 `adjudicate` 命令写回 ledger；
驳回必须记录理由；同一误报再次出现时报告归入"已驳回（不再上报）"折叠区，避免噪声循环。
