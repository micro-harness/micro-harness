# Official Terminal-Bench Evaluation via Harbor

This adapter plugs **microharness v0.1.0** directly into **Harbor** - the official runner behind the **Terminal-Bench** (`tbench.ai`) public leaderboard used by **Claude Code**, **Codex**, **Antigravity**, and **OpenCode**.

## 1. Prerequisites

- Docker Desktop running locally (or a cloud backend like `--env daytona` / `--env modal`)
- Harbor CLI installed:

```bash
pip install harbor
# or:
uv tool install harbor
```

## 2. Run Terminal-Bench on `microharness v0.1.0`

```bash
export NVIDIA_API_KEY="your-key"

harbor run \
  --dataset terminal-bench/terminal-bench \
  --agent benchmarks.harbor.microharness_agent:MicroHarnessHarborAgent \
  --model nvidia/nvidia/nemotron-3.5-lightning-30b-a3b \
  --n-concurrent 4
```

To run a quick subset first before the full dataset:

```bash
harbor run \
  --dataset terminal-bench/terminal-bench \
  --agent benchmarks.harbor.microharness_agent:MicroHarnessHarborAgent \
  --model nvidia/nvidia/nemotron-3.5-lightning-30b-a3b \
  --n-tasks 5 \
  --n-concurrent 2
```

## 3. Run Other Harnesses on the Exact Same Tasks & Model

```bash
# Claude Code
harbor run --dataset terminal-bench/terminal-bench --agent claude-code --model anthropic/claude-sonnet-4-5 --n-concurrent 4

# Codex
harbor run --dataset terminal-bench/terminal-bench --agent codex --model openai/gpt-5 --n-concurrent 4

# OpenCode
harbor run --dataset terminal-bench/terminal-bench --agent opencode --model nvidia/nvidia/nemotron-3.5-lightning-30b-a3b --n-concurrent 4
```

## Notes

- Inside each Docker task container, `MicroHarnessHarborAgent.install()` installs `microharness` straight from `https://github.com/micro-harness/micro-harness.git@v0.1.0` (override with `MICROHARNESS_REPO_URL`).
- Check `python -m harness.cli --help` if your local `harness.cli` flags differ before launching a full run.
