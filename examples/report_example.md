<!-- 示例：审计报告——以下数据全部为虚构，仅示形式。渲染时间与哈希为占位。 -->
<!-- machine-readable
profile: generic@0.1
audit_id: 20260101-0900-000000
manuscript_sha256: 000000000000
registry_lock_sha256: 000000000000
total_p0: 1
total_p1: 1
total_p2: 0
total_pending: 1
open_p0: 1
-->

# 证据审计报告

- 审计 ID：20260101-0900-000000
- 档案：generic@0.1　规则集：R00-R10@0.1
- 稿件：manuscript/paper.md（sha256 000000000000）
- 登记表：locked（lock sha256 000000000000）
- 降级标注：无

## 摘要

| 级别 | 缺陷（未关闭） | 待核 | 已驳回 |
|---|---|---|---|
| P0 | 1 | — | — |
| P1 | 1 | — | — |
| P2 | 0 | — | — |
| 待核 | — | 1 | — |
| 已驳回 | — | — | 0 | |

## P0 缺陷

### [P0][R01] C-0001

- 锚点：`manuscript/paper.md` L123
- 原文："样本村实测人均年收入为 2.84 万元"
- 状态：overclaimed　裁决：待裁决
- 证据：numbers.csv#N-0001（等级 E0）
- 修复建议：改为"模型隐含值为 2.84 万元"或补 E3+ 实测证据并更新登记表
- 关闭条件：措辞降级到与等级一致，或补齐 E3+ 证据

## P1 缺陷

### [P1][R02] C-0002

- 锚点：`manuscript/paper.md` L201
- 原文："该方案为全局最优方案"
- 状态：qualified　裁决：待裁决
- 证据：无（该论断未挂接数字）
- 修复建议：补候选池、约束、情景限定，或降级为描述性陈述
- 关闭条件：补全必需限定

## 待核（不计入缺陷）

| ID | 规则 | 原因 | 锚点 |
|---|---|---|---|
| C-0003 | R02 | 等级未知 | manuscript/paper.md L305 |

## 已驳回（不再上报）

（无）

## 审计清单

- 脚本版本：hash_audit 0.1 / reconcile 0.1 / report 0.1 / resolve_anchor 0.1 / scan_numbers 0.1
- 规则集：R00-R10@0.1
- 模型：agent（temperature=0，语义段由 agent 按规则卡执行）
- 输入哈希：manuscript/paper.md=000000000000
