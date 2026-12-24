# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: benchmarks/harbor/microharness_agent.py - Zero-exception host-upload Harbor adapter for Terminal-Bench.

"""Official Harbor adapter for running Terminal-Bench with `microharness v0.1.0`.

Uploads the local `src/harness` package directly into `/opt/microharness/src/harness`
from the host (eliminating `git`, `pip`, network, and SSL CA errors inside minimal
containers), persists the verified Python 3.11+ binary path to `/opt/microharness/.python_bin`,
and enables `--max-steps`, `--max-tokens`, `--verbose`, and JSONL `--trajectory` logging.
"""

from __future__ import annotations

import os
import pathlib
import shlex
from typing import Any

from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

_PASSTHROUGH_ENV_KEYS = (
    "NVIDIA_API_KEY",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
)

_INSTALL_DIR = "/opt/microharness"
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_LOCAL_HARNESS_SRC = _REPO_ROOT / "src" / "harness"


class MicroHarnessHarborAgent(BaseInstalledAgent):
    """Uploads and runs `microharness` directly inside each Terminal-Bench Docker sandbox."""

    @staticmethod
    def name() -> str:
        return "microharness"

    async def install(self, environment: BaseEnvironment) -> None:
        # 1) Create target dir and upload local `src/harness` directly from host (no git/pip/SSL needed).
        await self.exec_as_agent(
            environment,
            command=f"rm -rf {_INSTALL_DIR}/src/harness && mkdir -p {_INSTALL_DIR}/src/harness",
        )
        await environment.upload_dir(_LOCAL_HARNESS_SRC, f"{_INSTALL_DIR}/src/harness")

        # 2) Locate or install Python 3.11+ and persist its exact binary path.
        py_bootstrap = (
            "set -e; "
            "find_py() { "
            "  for c in python3 python /usr/bin/python3 /usr/local/bin/python3 \"$HOME/.local/bin/python3\"; do "
            "    if command -v \"$c\" >/dev/null 2>&1; then "
            "      if \"$c\" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then "
            "        command -v \"$c\"; return 0; "
            "      fi; "
            "    fi; "
            "  done; "
            "  return 1; "
            "}; "
            "PY=$(find_py || true); "
            "if [ -z \"$PY\" ]; then "
            "  if command -v apt-get >/dev/null 2>&1; then "
            "    export DEBIAN_FRONTEND=noninteractive; "
            "    apt-get update -qq && apt-get install -y -qq python3 >/dev/null 2>&1 || true; "
            "  fi; "
            "  PY=$(find_py || true); "
            "fi; "
            "if [ -z \"$PY\" ]; then "
            "  if ! command -v uv >/dev/null 2>&1; then "
            "    if command -v curl >/dev/null 2>&1; then "
            "      curl -LsSf https://astral.sh/uv/install.sh | sh; "
            "    elif command -v wget >/dev/null 2>&1; then "
            "      wget -qO- https://astral.sh/uv/install.sh | sh; "
            "    fi; "
            "    export PATH=\"$HOME/.local/bin:$HOME/.cargo/bin:$PATH\"; "
            "  fi; "
            "  if command -v uv >/dev/null 2>&1; then "
            "    uv python install 3.12 && PY=$(uv python find 3.12); "
            "  fi; "
            "fi; "
            "if [ -z \"$PY\" ]; then "
            "  echo 'ERROR: could not find or install Python 3.11+' >&2; exit 1; "
            "fi; "
            f"echo \"$PY\" > {_INSTALL_DIR}/.python_bin; "
            "\"$PY\" --version"
        )
        await self.exec_as_agent(environment, command=py_bootstrap)

    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        model_spec = self.model_name or os.environ.get(
            "MICROHARNESS_MODEL",
            "nvidia:nvidia/nemotron-3.5-lightning-30b-a3b",
        )
        if ":" not in model_spec and "/" in model_spec:
            provider, rest = model_spec.split("/", 1)
            model_spec = f"{provider}:{rest}"

        max_steps = int(os.environ.get("MICROHARNESS_MAX_STEPS", "40"))
        max_tokens = int(os.environ.get("MICROHARNESS_MAX_TOKENS", "1000000"))
        max_wall = float(os.environ.get("MICROHARNESS_MAX_WALL_SECONDS", "720"))

        env: dict[str, str] = {"PYTHONPATH": f"{_INSTALL_DIR}/src"}
        for k in _PASSTHROUGH_ENV_KEYS:
            val = os.environ.get(k)
            if val:
                env[k] = val

        traj_file = f"{_INSTALL_DIR}/trajectory.jsonl"
        cmd = (
            f"PY=$(cat {_INSTALL_DIR}/.python_bin) && "
            f"\"$PY\" -m harness.cli "
            f"--model {shlex.quote(model_spec)} "
            f"--permission full-access "
            f"--coding-tools "
            f"--max-steps {max_steps} "
            f"--max-tokens {max_tokens} "
            f"--max-wall-seconds {max_wall} "
            f"--verbose "
            f"--trajectory {shlex.quote(traj_file)} "
            f"{shlex.quote(instruction)}"
        )
        result: Any = await self.exec_as_agent(environment, command=cmd, env=env)
        if getattr(result, "return_code", 0) != 0 and context is not None:
            context.metadata = {
                **(getattr(context, "metadata", None) or {}),
                "microharness_exit_code": result.return_code,
            }
