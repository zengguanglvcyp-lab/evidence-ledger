# 报告规范

## P0 / P1 / P2 定义

- **P0**：结论不可辩护或可能不成立。对应台账状态：overclaimed / untraceable / contradictory。
- **P1**：需补限定/口径，否则可被直接质疑。对应台账状态：qualified。
- **P2**：登记规范与可读性问题。含"无预注册记录"类提醒。
- **待核（pending）**：锚点无法解析、等级未知或类型未识别。不计入缺陷统计，但必须计数展示，不得静默。
- **已驳回（rejected）**：用户裁决驳回的项，归入折叠区展示（附驳回理由），不再计入未关闭项。

## 报告模板

```markdown
<!-- machine-readable
profile: generic@0.1
audit_id: 20260101-0000
manuscript_sha256: <hash>
registry_lock_sha256: <hash>
total_p0: 0
total_p1: 2
total_p2: 1
total_pending: 1
open_p0: 0
-->

# 证据审计报告

- 审计 ID：{audit_id}
- 档案：{profile_id}@{profile_version}　规则集：R00-R10@{ruleset_version}
- 稿件：{manuscript_path}（sha256 {short_hash}）
- 登记表：{locked/unlocked}（lock sha256 {short_hash}）
- 降级标注：{无 / 列表}

## 摘要

| 级别 | 新增 | 已确认未关闭 | 已驳回 | 待核 |
|---|---|---|---|---|
| P0 | {n} | {n} | {n} | {n} |
| P1 | {n} | {n} | {n} | {n} |
| P2 | {n} | {n} | {n} | {n} |

## P0 缺陷

### [P0][R01] 证据等级越级 — C-0001

- 锚点：`manuscript/paper.md` L123
- 原文："{quote}"
- 问题：{一句话判定理由}
- 证据：N-0001（等级 E0，情景设定；回读值 2.84 万元）
- 可执行修复：{改措辞 / 补证据 / 补限定}
- 关闭条件：{条件}
- 裁决：{pending / 确认 / 驳回（理由）}

## P1 缺陷
（同上格式）

## P2 事项
（同上格式）

## 待核（不计入缺陷）

| ID | 规则 | 原因（锚点歧义 / 等级未知 / 类型未识别） | 锚点 |
|---|---|---|---|
| C-0003 | R02 | 等级未知 | L201 |

## 已驳回（不再上报）

| ID | 规则 | 驳回理由 | 裁决时间 |
|---|---|---|---|

## 审计清单

- 脚本版本：scan_numbers {v} / reconcile {v} / resolve_anchor {v} / hash_audit {v}
- 规则集：R00-R10@{v}
- 模型：{model id}（temperature=0，语义段由 agent 按规则卡执行）
- 输入哈希：{逐文件}
- 输出哈希：ledger {hash} / report {hash}
```

## 渲染规则（report.py 确定性执行）

1. 报告**只能从 ledger.yaml + manifest.json 渲染**；渲染器不得重新抽取、不得重新判定。
2. 排序：P0 → P1 → P2 → 待核；同级别内按规则号、claim_id 排序。
3. 统计数字由明细逐条复算得出，不得手填。
4. 每条缺陷的"证据"栏必须包含回读值与等级；无回读值 → 该条在 R00 已降级为待核，不会出现在缺陷区。
5. 重渲染（`report --audit <id>`）除时间戳外与首次报告逐字节一致。

## 裁决流程

1. agent 呈现报告后，逐条向用户收集裁决：`确认 / 驳回（需理由）/ 待核`。
2. 每条裁决经 `el.py adjudicate --claim C-xxxx --state ... --note "..."` 写回 ledger（adjudication 字段 + history 追加）。
3. 确认的缺陷计入"未关闭项"；驳回项下次审计自动归入折叠区；待核项在下次审计优先重试解析。
4. 裁决完成后再进入修复/改稿环节；改稿后用 `audit` + `diff` 复核"缺陷已关闭且未引入新越级"。
