<div align="center">

# evidence-ledger

**论断—证据台账与证据审计**

*把"每条论断凭什么成立"变成可持久化、可 diff、可机器复核的台账，在投稿、返修、答辩前做证据门禁。*

[![CI](https://github.com/zengguanglvcyp-lab/evidence-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/zengguanglvcyp-lab/evidence-ledger/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen)

</div>

---

**evidence-ledger** 把稿件里的每条数字和论断映射到**可精确解析的证据锚点**，按 **10 条跨学科规则**审计：证据等级越级、结论限定缺失、口径漂移、删失反推、预注册漂移等。输出 **P0/P1/P2 报告**和**持久化、可 diff 的台账**——投稿、返修、答辩前的证据门禁。

> **这是证据审计器，不是写作工具**：不改稿、不查引用真伪、不重算统计、不重写文风。

English documentation: [README.md](README.md)

## 解决什么问题

五类失败模式在交通、机器学习、社科、临床等实证领域反复出现，而现有工具无一覆盖：

| # | 失败模式 | 典型症状 |
|---|---|---|
| 1 | **等级越级** | 情景估算被写成"实测 / 验证 / 证明" |
| 2 | **限定蒸发** | "候选池内最优"在摘要里变成"全局最优" |
| 3 | **口径漂移** | 同一指标在正文、表格、图注里是两套定义 / 分母 / 基准年 |
| 4 | **证据不可追溯** | 正式数字找不到唯一来源；图上数字硬编码，换数据后静默失真 |
| 5 | **过程漂移** | 看到结果后调门槛；删掉的结论无人在意它当时凭什么成立 |

## 规则总览（R00–R10）

| 规则 | 检测 | 严重度 |
|---|---|---|
| R00 | 锚点自检（元规则：所有缺陷先过精确锚点解析） | 准入关 |
| R01 | 证据等级越级 | P0 |
| R02 | 比较类论断缺限定 | P1（摘要/结论中 P0） |
| R03 | 分母 / 基准年 / 定义漂移 | P0/P1 |
| R04 | 跨版本、跨池混表 | P0 |
| R05 | 删失或截断数据反推 | P0 |
| R06 | 分解 / 相关当因果 | P0/P1 |
| R07 | 门槛 / 预注册漂移 | P0/P2 |
| R08 | 图表数字不可复算 | P1 |
| R09 | 单一来源缺失 / 哈希失配 | P0 |
| R10 | 摘要结论强度超过结果证据 | P0 |

## 设计原则

1. **确定性优先**：数字抽取、对账、锚点解析、阈值比对、图表扫描、哈希校验全部是脚本（纯标准库，同输入逐字节可复现）；模型只做脚本做不了的事——论断抽取与语义判定，且全部落盘，对话里的"已核对"不算数。
2. **先证伪再报缺陷**：任何缺陷必须通过 R00——文件 + 定位符 + 引文在空白归一化后**精确全等且唯一**；前缀/包含匹配一律禁止；解析失败降级"待核"，绝不报 P0。
3. **单一数字源**：正式数字只认登记表（18 列 CSV 契约）；稿件与登记表不一致即 P0；登记表可冻结（逐数字哈希），冻结后被手改会被检出。
4. **严格只读**：审计只写 `<工作区>/.evidence-ledger/`；稿件哈希运行前后校验。
5. **降级不假判**：无登记表 → 全部数字记 R09 未登记并打横幅；无预注册 → R07 只报 P2。"静默通过"是本工具永远不会做的事。
6. **可移植**：台账、登记表、报告全部纯文本（CSV/YAML/MD），可进 git、可 diff、可重放。
7. **零领域硬编码**：领域词汇全部进用户自定义 profile（证据阶梯、限定维度、禁令、强度动词）；规则引擎不含任何领域分支；profile 只能调严重度，不能关规则。

## 安装

**作为 agent 技能（推荐）**：从 [Releases](https://github.com/zengguanglvcyp-lab/evidence-ledger/releases) 下载 `evidence-ledger-<版本>.zip`，解压到你的技能目录（如 `~/.codearts/skills/`、`~/.claude/skills/`）。

**作为 npm 包（GitHub Packages）**：一次性配置作用域 registry：

```bash
npm config set @zengguanglvcyp-lab:registry https://npm.pkg.github.com
npm config set //npm.pkg.github.com/:_authToken <你的_GITHUB_TOKEN>
npx @zengguanglvcyp-lab/evidence-ledger --help
```

**从源码运行**：克隆仓库后直接 `python scripts/el.py`，仅需 Python ≥ 3.10。

## 工作方式

```
init → lock → audit ──→ （agent 语义段）──→ finalize → diff → report
```

| 阶段 | 执行者 | 产物 |
|---|---|---|
| ① 确定性段 | 脚本 | 数字抽取、登记表对账、R07 阈值比对、R08 图表扫描 |
| ② 语义段 | 运行技能的 agent（按规则卡） | 论断抽取（extraction.json）、规则判定（semantic.jsonl） |
| ③ 收尾段 | 脚本 | R00 锚点自检 → 台账更新 → 报告渲染 |

所有中间产物落盘；报告**从台账渲染**，重渲染不重跑模型、逐字节可重放（时间戳除外）。

## 快速开始

环境要求：Python ≥ 3.10，仅标准库。稿件格式：Markdown / LaTeX（docx 请先 `pandoc paper.docx -o paper.md`）。

```bash
# 1. 初始化工作区（登记输入文件，创建空登记表与台账）
python scripts/el.py init --profile generic --workspace ./my-paper

# 2. 在 .evidence-ledger/numbers.csv 登记正式数字（18 列契约），然后冻结
python scripts/el.py lock --workspace ./my-paper

# 3. 确定性审计段
python scripts/el.py audit --manuscript paper.md --workspace ./my-paper

# 4. 语义段——由 agent 按 references/rules.md 规则卡执行，
#    向审计目录写 extraction.json 与 semantic.jsonl

# 5. 收尾：R00 锚点自检、台账更新、P0/P1/P2 报告
python scripts/el.py finalize --audit <audit_id> --workspace ./my-paper

# 6. 返修后：对比两个版本的台账
python scripts/el.py diff --from <audit_1> --to <audit_2> --workspace ./my-paper
```

diff 报告专抓返修经典回归：**限定词丢失**、证据等级悄悄变化、论断无声消失。

裁决闭环：每条缺陷可 `确认 / 驳回（附理由）/ 待核`。驳回按**归一化引文哈希**记忆——同一误报绝不报第二次，即使两次审计的 claim 编号不同。

## 档案——无需写代码即可扩展

`generic.yaml` 内置五级证据阶梯（E0 情景 → E4 独立复现）；`ml.yaml` 面向机器学习研究（合成/基准 < 离线留出 < 在线 A/B < 生产，禁止离线外推线上、测试集调参、单种子当稳定性）。

自定义领域（临床、社科、工程……）只需一份 YAML 档案：证据等级、子类型、必需限定维度、禁止反推清单、强度动词。可移植性夹具（含铁路词泄漏检查）保证引擎领域中立——这是验收硬门槛。

## 仓库结构

```
SKILL.md            agent 入口（工作流 + 不可协商原则）
scripts/            el.py + 7 个确定性模块 + 共享核心（elcore.py）
profiles/           generic.yaml、ml.yaml
references/         规则卡、数据契约、agent 工作流、报告规范
tests/              逐规则 hit/miss 夹具 + ml 可移植性 + 回归 runner
examples/           台账、登记表与报告示例（虚构数据）
.github/workflows/  CI：单测 + 夹具回归（Python 3.10–3.12，Windows/Linux）
```

## 测试

- **31 个单元测试**覆盖确定性内核端到端（抽取、锚点、对账、哈希篡改检测、报告折叠、完整流水线、docx 拒绝）。
- **24 项夹具回归**：R01–R10 每条规则配"应触发"与"近似但合规"夹具；确定性规则（R03/R04/R09）对真实登记表执行；ml 可移植性夹具验证引擎零领域泄漏。

## Roadmap

- [ ] 原生 `.docx` 支持（锚点稳定的段落寻址）
- [ ] 英文报告渲染
- [ ] 真实稿件试点协议与公开验收结果（A0–A8）
- [ ] 编排门禁钩子（报告头已暴露 `open_p0` 计数，可直接用于 CI 阻断）

## 参与贡献

欢迎 Issue 与 PR。两条硬约束：规则改动必须通过全部夹具回归；新规则必须同时附"应触发"和"近似合规"两个夹具。

## 许可证

MIT，见 [LICENSE](LICENSE)。
