# 语义夹具回归方法（semantic-fixture-guide.md）

确定性规则（R03/R04/R08/R09 + R00）的夹具由 `tests/run_regression.py` 自动回归。
语义规则（R01/R02/R05/R06/R07/R10）的判定由运行本技能的模型执行，无法脚本化"自动"判定，但必须可重复验证。

## 夹具结构

```
tests/fixtures/Rxx/
├─ hit.md          # 应触发（≥3 句完整上下文，含 1 条精确锚点与本规则违规）
├─ hit.expected.yaml
├─ miss.md         # 近似但合规（验证误报防护条件）
└─ miss.expected.yaml
```

`expected.yaml` 字段：

```yaml
rule: R01
claim_span: "触发片段（原句内子串）"
verdict: hit          # hit / near_miss / pending / pass
severity: P0          # hit 时必填
exemption: ""         # miss 时必填：豁免依据（如"同段已给候选池"）
```

## 语义规则回归流程（由 agent 执行，结果存档）

1. 载入 `tests/fixtures/Rxx/hit.md`（或 miss.md），按 `references/rules.md` 中对应规则卡判定。
2. 判定输出必须与 `expected.yaml` 一致：`verdict` 一致；`hit` 时 `span` 必须是稿件子串且包含 `claim_span`。
3. 逐规则记录回归结果到 `tests/fixture-regression-log.md`：规则、夹具、期望、实际、通过/失败、日期、模型标识。
4. **任何规则卡或 profile 语义字段改动后必须重跑全部语义夹具**；未通过不得发布。
5. `tests/run_regression.py --semantic-check` 仅校验夹具结构完整性（expected.yaml 存在且字段齐全、claim_span 确实是稿件子串），语义判定本身由 agent 按上述流程人工回归并在 CI 中以结构校验兜底。

## 新增规则的夹具要求

- hit.md ≥3 句上下文（防止断章取义触发）；
- miss.md 必须是"近似但命中误报防护条款"的例子，验证防护确实生效；
- 期望输出在夹具定稿时人工确认一次，此后作为回归基线。
