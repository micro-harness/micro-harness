# Cross-Harness Benchmark Suite (`microharness-public-bench-v1`)

Reproducible suite for comparing **microharness v0.1.0** against **OpenCode**, **Claude Code**, **Codex**, and **Antigravity** on identical isolated workspaces with automated verifiers.

## Tasks (8)

| ID | Category | What it tests |
| :--- | :--- | :--- |
| `tb-01-bugfix-calc` | bugfix | Multi-file invoice rounding & discount fix |
| `tb-02-feature-lru` | feature | Bounded LRU + TTL cache implementation |
| `tb-03-refactor-shared` | refactor | Extract shared validator across two modules |
| `tb-04-error-recovery` | error-recovery | Diagnose syntax error + missing import via shell |
| `tb-05-cli-json-filter` | cli | Stdlib JSONL filter CLI |
| `tb-06-security-traversal` | security | Patch path-traversal vulnerability |
| `tb-07-log-parsing` | parsing | Aggregate mixed server logs into exact JSON |
| `tb-08-multiturn-constraints` | context | 2-turn feature + constraint update without regression |

## 1. Sanity Check Fixtures

Verify every task fails before any agent runs:

```bash
cd micro-harness
python benchmarks/harness_suite/run_suite.py --dry-run
```

## 2. Run on `microharness v0.1.0`

```bash
PYTHONPATH=src python benchmarks/harness_suite/run_suite.py \
  --harness microharness \
  --model nvidia:nvidia/nemotron-3.5-lightning-30b-a3b \
  --runs 3 \
  --output benchmarks/harness_suite/results_microharness.json \
  --markdown benchmarks/harness_suite/results_microharness.md
```

## 3. Run on Other Harnesses (Same Tasks & Verifier)

```bash
# OpenCode
python benchmarks/harness_suite/run_suite.py \
  --harness cmd --name opencode \
  --cmd 'opencode run "{prompt}"' \
  --output results_opencode.json --markdown results_opencode.md

# Claude Code
python benchmarks/harness_suite/run_suite.py \
  --harness cmd --name claude-code \
  --cmd 'claude -p "{prompt}" --dangerously-skip-permissions' \
  --output results_claude.json --markdown results_claude.md

# Codex CLI
python benchmarks/harness_suite/run_suite.py \
  --harness cmd --name codex \
  --cmd 'codex exec "{prompt}"' \
  --output results_codex.json --markdown results_codex.md
```

## Public Leaderboards to Compare Against

- **Terminal-Bench** (`tbench.ai`): Published `(Model + Harness)` scores for Codex, Claude Code, and Antigravity.
- **SWE-bench** (`swebench.com` / `vals.ai`): Verified/Pro repository issue resolution.
- When posting results, always disclose the **exact model**, **number of runs (`pass@1` x 3)**, and separate **harness RAM/overhead** from **remote provider latency**.
