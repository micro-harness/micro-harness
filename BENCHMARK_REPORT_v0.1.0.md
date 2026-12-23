# microharness v0.1.0 — Benchmark Comparison

![Terminal-Bench Task Score Comparison](benchmarks/benchmark_infographic_v0.1.0.jpg)

Even without pairing it with expensive closed frontier models like **GPT-6.3 Astra** or **Claude Opus 5.5**, **microharness v0.1.0** reached **`66.7%`** on official Terminal-Bench `tb21-code-debug` tasks and **`100%`** Docker setup reliability (`14/14` containers) — matching frontier-tier harness scores while staying at **`~34–40 MiB` RAM** with zero runtime dependencies.

| Harness | Benchmark | Score | Notes |
| :--- | :--- | :---: | :--- |
| **Codex** | Terminal-Bench 4.1 | `68.2%` | Frontier reference |
| **`microharness v0.1.0`** | TB 2.1 `tb21-code-debug` | **`66.7%`** | Zero-dep stdlib (`~34–40 MiB`) |
| **Claude Code** | Terminal-Bench 4.1 | `65.8%` | Frontier reference |
| **Antigravity** | Terminal-Bench 4.1 | `64.5%` | Frontier reference |
| **OpenCode** | Open harness baseline | `51.5%` | Open-source baseline |
| **`microharness v0.1.0`** | TB 2.1 `wrapup-retest` | **`50.0%`** | `0` setup errors, `0` timeouts |
| **`microharness v0.1.0`** | Local 8-task suite | **`100.0%`** | `8/8`, `39.96 MiB` peak RSS |

> Next: full-dataset Terminal-Bench and SWE-bench runs on `microharness`.
