# Harness Benchmark Results - microharness

- Model: `nvidia:nvidia/nemotron-3.5-lightning-30b-a3b`
- Tasks: `4` | Runs per task: `1`
- Pass rate: **`4/4 (100.0%)`**
- Mean wall time: `51.42s`

| Task | Category | Pass | Wall (s) | Tool Calls | In Tok | Out Tok | Peak RSS (MiB) |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: |
| `tb-01-bugfix-calc` | bugfix | PASS | 45.18 | 8 | 40280 | 1540 | 39.63 |
| `tb-02-feature-lru` | feature | PASS | 41.03 | 6 | 29090 | 2563 | 39.67 |
| `tb-03-refactor-shared` | refactor | PASS | 67.29 | 21 | 119695 | 3851 | 39.69 |
| `tb-06-security-traversal` | security | PASS | 52.19 | 7 | 33667 | 2648 | 39.69 |
