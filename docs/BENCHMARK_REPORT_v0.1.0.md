# microharness - Benchmark Comparison (`v0.1.0` & `v0.2.0-dev`)

![Terminal-Bench Task Score Comparison](benchmarks/benchmark_infographic_v0.1.0.jpg)

Even without pairing it with expensive closed frontier models like **GPT-6.3 Astra** or **Claude Opus 5.5**, **microharness v0.1.0** reached **`66.7%`** on official Terminal-Bench `tb21-code-debug` tasks and **`100%`** Docker setup reliability (`14/14` containers) - matching frontier-tier harness scores while staying at **`~34-40 MiB` RAM** with zero runtime dependencies.

| Harness | Benchmark | Score | Notes |
| :--- | :--- | :---: | :--- |
| **`microharness v0.2.0-dev`** | SWE-bench Verified (`libragent-swe-diverse-8`, 8 repos) | **`75.0%`** | `6/8` solved, `0` exceptions |
| **Codex** | Terminal-Bench 4.1 | `68.2%` | Frontier reference |
| **`microharness v0.1.0`** | TB 2.1 `tb21-code-debug` | **`66.7%`** | Zero-dep stdlib (`~34-40 MiB`) |
| **Claude Code** | Terminal-Bench 4.1 | `65.8%` | Frontier reference |
| **Antigravity** | Terminal-Bench 4.1 | `64.5%` | Frontier reference |
| **OpenCode** | Open harness baseline | `51.5%` | Open-source baseline |
| **`microharness v0.1.0`** | TB 2.1 `wrapup-retest` | **`50.0%`** | `0` setup errors, `0` timeouts |
| **`microharness v0.1.0`** | Local 8-task suite | **`100.0%`** | `8/8`, `39.96 MiB` peak RSS |

---

## Before & After Optimization (`v0.1.0` -> `v0.2.0-dev`)

![microharness v0.1.0 vs v0.2.0-dev](benchmarks/benchmark_v010_vs_v020.jpg)

With Turn-1 `repo_pulse`, batched `read_files` / `multi_edit`, `verify_cmd` fusion, Codex-style 4-pass `seek_sequence`, inline syntax checks, `run_python_batch`, identical-read deduplication, and `microCompact`, **`v0.2.0-dev`** cut tool calls by up to **62.5%** and input tokens by up to **64.4%** while keeping peak RSS below `40 MiB`.

| Task / Metric | `v0.1.0` (Before) | `v0.2.0-dev` (After) | Delta |
| :--- | :--- | :--- | :--- |
| **`tb-02-feature-lru`** | `16` tools · `79.66s` · `81,832` in tok | **`6` tools · `41.03s` · `29,090` in tok** | **`-62.5%` tools · `-48.5%` time · `-64.4%` tokens** |
| **`tb-01-bugfix-calc`** | `12` tools · `52.40s` · `47,981` in tok | **`8` tools · `45.18s` · `40,280` in tok** | **`-33.3%` tools · `-13.8%` time · `-16.1%` tokens** |
| **`tb-06-security-traversal`** | `7` tools · `23.21s` · `29,425` in tok | `7` tools · `52.19s` · `33,667` in tok | `PASS` |
| **`tb-03-refactor-shared`** | `19` tools · `62.81s` · `104,007` in tok | `21` tools · `67.29s` · `119,695` in tok | `PASS` (`4/4` total) |
| **Unit tests & Peak RSS** | `68/68` Py · `39.95 MiB` RSS | **`73/73` Py · `5/5` TUI · `39.69 MiB` RSS** | **`+5` tests · `-0.26 MiB` RSS** |

> Next: full-dataset Terminal-Bench and SWE-bench runs on `microharness v0.2.0-dev`.
