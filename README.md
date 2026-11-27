<div align="center">

# evidence-ledger

**Claim–evidence ledger and audit for empirical research writing**
**论断—证据台账与证据审计**

*Make every claim in your manuscript defensible — before a reviewer makes you wish it were.*

[![CI](https://github.com/zengguanglvcyp-lab/evidence-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/zengguanglvcyp-lab/evidence-ledger/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen)

</div>

---

**evidence-ledger** maps every number and claim in a manuscript to **precisely resolvable evidence anchors**, then audits the manuscript against **10 cross-disciplinary rules** — evidence-level overclaiming, qualification loss, caliber drift, inference from censored data, threshold drift, and more. It outputs a **P0/P1/P2 report** and a **persistent, diff-able ledger**: a gate to run before submission, revision, or defense.

> **This is an evidence auditor, not a writing tool.** It never modifies the manuscript, never checks citation authenticity, never re-runs statistics, and never rewrites prose.

[中文说明（README.zh-CN.md）](README.zh-CN.md)

## Why

Five failure modes recur across empirical fields — transportation, machine learning, social science, clinical research — and no existing tool audits them:

| # | Failure mode | Typical symptom |
|---|---|---|
| 1 | **Level jumping** | Scenario estimates written as "measured / verified / proven" |
| 2 | **Qualification evaporation** | "Best within the candidate pool" becomes "globally optimal" in the abstract |
| 3 | **Caliber drift** | The same metric carries two definitions / denominators / base years across text, tables, and figures |
| 4 | **Untraceable evidence** | Formal numbers have no unique source; figure numbers are hardcoded and silently rot |
| 5 | **Process drift** | Thresholds tuned after seeing results; deleted claims leave no trace of why they once held |

## What it audits — R01–R10

| Rule | Detects | Severity |
|---|---|---|
| R00 | Anchor self-check *(meta-rule: every defect must pass exact anchor resolution first)* | gate |
| R01 | Evidence-level overclaiming | P0 |
| R02 | Missing qualifiers on comparative/general claims | P1 (P0 in abstract/conclusion) |
| R03 | Denominator / base-year / definition drift | P0/P1 |
| R04 | Cross-version, cross-pool number mixing | P0 |
| R05 | Inference from censored or truncated observations | P0 |
| R06 | Decomposition / correlation stated as causation | P0/P1 |
| R07 | Threshold / preregistration drift | P0/P2 |
| R08 | Irreproducible figure/table numbers | P1 |
| R09 | Missing single source of truth / hash mismatch | P0 |
| R10 | Abstract stronger than the results it summarizes | P0 |

## Design principles

1. **Deterministic first.** Number extraction, reconciliation, anchor resolution, threshold comparison, figure scanning, and hash checks are pure-Python scripts (stdlib only, byte-identical for identical inputs). The LLM does only what scripts cannot: claim extraction and semantic rule judgments — all persisted, never trusted from memory.
2. **Falsify before reporting.** Every reported defect must pass R00: file + locator + quote must resolve *exactly* (whitespace-normalized, unique). Prefix/contains matching is forbidden. Unresolvable → `pending`, never P0.
3. **Single source of truth.** Formal numbers live only in the registry (`numbers.csv`, 18-column contract). Manuscript–registry mismatch is P0. Registries are frozen with per-number hashes; edits after freezing are detected.
4. **Read-only.** Audits write only `<workspace>/.evidence-ledger/`; manuscript hashes are verified before and after.
5. **Degrade, never fake.** Missing registry → all numbers flagged R09-unregistered with a banner. Missing prereg → R07 reports P2 only. Silently passing is the one thing this tool will never do.
6. **Portable.** Ledger, registry, reports: plain text (CSV/YAML/MD), git-friendly, replayable.
7. **No domain hard-coding.** Domain vocabularies live in user-supplied profiles; the rule engine has zero domain branches, and profiles may adjust severity — never disable rules.

## Installation

**As an agent skill (recommended).** Download `evidence-ledger-<version>.zip` from [Releases](https://github.com/zengguanglvcyp-lab/evidence-ledger/releases) and unzip it into your agent's skills directory (e.g. `~/.codearts/skills/`, `~/.claude/skills/`).

**As an npm package (GitHub Packages).** Configure the scoped registry once:

```bash
npm config set @zengguanglvcyp-lab:registry https://npm.pkg.github.com
npm config set //npm.pkg.github.com/:_authToken <YOUR_GITHUB_TOKEN>
npx @zengguanglvcyp-lab/evidence-ledger --help
```

**From source.** Clone the repo; scripts run with `python scripts/el.py` and require only Python ≥ 3.10.

## How it works

```
init → lock → audit ──→ (agent semantic stage) ──→ finalize → diff → report
```

| Stage | Executor | Artifacts |
|---|---|---|
| ① Deterministic | scripts | number extraction, registry reconciliation, R07 threshold comparison, R08 figure scan |
| ② Semantic | the running agent, per rule cards | claim extraction (`extraction.json`), rule verdicts (`semantic.jsonl`) |
| ③ Finalize | scripts | R00 anchor self-check → ledger update → report rendering |

Every intermediate artifact lands on disk. Reports are **rendered from the ledger**, so re-rendering never re-runs the model and always replays byte-identically (timestamps aside).

## Quick start

Requires Python ≥ 3.10, standard library only. Manuscript formats: Markdown / LaTeX (`docx`: convert first, e.g. `pandoc paper.docx -o paper.md`).

```bash
# 1. Initialize a workspace (registers inputs, creates empty registry & ledger)
python scripts/el.py init --profile generic --workspace ./my-paper

# 2. Register formal numbers in .evidence-ledger/numbers.csv (18-column contract)
#    then freeze the registry
python scripts/el.py lock --workspace ./my-paper

# 3. Deterministic audit stage
python scripts/el.py audit --manuscript paper.md --workspace ./my-paper

# 4. Semantic stage — performed by your agent following references/rules.md,
#    writing extraction.json + semantic.jsonl into the audit directory

# 5. Finalize: R00 anchor self-check, ledger update, P0/P1/P2 report
python scripts/el.py finalize --audit <audit_id> --workspace ./my-paper

# 6. Before resubmission: compare ledgers across revisions
python scripts/el.py diff --from <audit_1> --to <audit_2> --workspace ./my-paper
```

The diff report catches the classic revision regression: **qualifiers that vanished**, evidence levels that silently changed, and claims that disappeared without a trace.

Adjudication loop: every reported defect accepts `confirmed / rejected (+reason) / pending`. Rejections are remembered by **normalized-quote hash** — the same false positive never surfaces twice, even if claim IDs drift between audits.

## Profiles — extensible without code

`generic.yaml` ships a 5-level evidence ladder (E0 scenario → E4 independent replication). `ml.yaml` adapts it for ML research (synthetic/benchmark < offline holdout < online A/B < production; forbids offline-to-online extrapolation, test-set tuning, single-seed stability claims).

Custom domains (clinical, social science, engineering, …) need only a YAML profile — evidence levels, subtypes, required scope dimensions, forbidden inferences, and strength verbs. A portability fixture with a railway-word leak check keeps the engine domain-neutral (acceptance gate A6).

## Repository layout

```
SKILL.md            agent entry point (workflow + non-negotiable principles)
scripts/            el.py + 7 deterministic modules + shared core (elcore.py)
profiles/           generic.yaml, ml.yaml
references/         rule cards, data contracts, agent workflow, report format
tests/              per-rule hit/miss fixtures + ml portability + regression runner
examples/           ledger, registry & report examples (fictional data)
.github/workflows/  CI: unit tests + fixture regression (Python 3.10–3.12, Win/Linux)
```

## Testing

- **31 unit tests** covering the deterministic kernel end-to-end (extraction, anchors, reconciliation, hash tampering, report folding, full pipeline, docx rejection).
- **24 fixture regressions**: every rule R01–R10 has a *should-trigger* and a *near-miss-but-compliant* fixture; deterministic rules (R03/R04/R09) run against real registries; the ml portability fixture verifies the engine contains no domain leakage.

## Roadmap

- [ ] Native `.docx` support (anchor-stable paragraph addressing)
- [ ] English report rendering
- [ ] Real-manuscript pilot protocol & published acceptance results (A0–A8)
- [ ] Orchestrator gate hooks (report header already exposes `open_p0` for CI blocking)

## Contributing

Issues and PRs welcome. Two hard constraints for any contribution: rule changes must pass the full fixture regression, and new rules must ship with both a hit and a near-miss fixture.

## License

MIT — see [LICENSE](LICENSE).
