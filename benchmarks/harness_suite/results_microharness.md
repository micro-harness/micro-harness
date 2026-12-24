# Harness Benchmark Results - microharness

- Model: `nvidia:nvidia/nemotron-3.5-lightning-30b-a3b`
- Tasks: `8` | Runs per task: `1`
- Pass rate: **`8/8 (100.0%)`**
- Mean wall time: `60.63s`

| Task | Category | Pass | Wall (s) | Tool Calls | In Tok | Out Tok | Peak RSS (MiB) |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: |
| `tb-01-bugfix-calc` | bugfix | PASS | 52.4 | 12 | 47981 | 3086 | 39.81 |
| `tb-02-feature-lru` | feature | PASS | 79.66 | 16 | 81832 | 3885 | 39.86 |
| `tb-03-refactor-shared` | refactor | PASS | 62.81 | 19 | 104007 | 2792 | 39.95 |
| `tb-04-error-recovery` | error-recovery | PASS | 44.16 | 12 | 48722 | 1136 | 39.96 |
| `tb-05-cli-json-filter` | cli | PASS | 44.79 | 11 | 48058 | 1075 | 39.96 |
| `tb-06-security-traversal` | security | PASS | 23.21 | 7 | 29425 | 1279 | 39.96 |
| `tb-07-log-parsing` | parsing | PASS | 36.09 | 10 | 36360 | 1230 | 39.96 |
| `tb-08-multiturn-constraints` | context | PASS | 141.92 | 24 | 96882 | 9782 | 39.96 |
