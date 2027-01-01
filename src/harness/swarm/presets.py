# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/swarm/presets.py - Built-in specialized subagent presets (Explore, Plan, Verification, Fork).

"""Built-in subagent presets (`Explore`, `Plan`, `Verification`, `general-purpose`, `fork`)."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.types import Message, Role

FORK_BOILERPLATE_TAG = "fork-worker-directive"
FORK_DIRECTIVE_PREFIX = "Directive: "
FORK_PLACEHOLDER_RESULT = "Fork started — processing in background"

READ_ONLY_DISALLOWED_TOOLS: frozenset[str] = frozenset({
    "spawn_subagent",
    "write_file",
    "edit_file",
    "multi_edit",
    "apply_patch",
    "notebook_edit",
    "exit_plan_mode",
})


@dataclass(frozen=True, slots=True)
class SubagentPreset:
    name: str
    when_to_use: str
    system_prompt: str
    disallowed_tools: frozenset[str] = frozenset()
    read_only: bool = False


EXPLORE_SYSTEM_PROMPT = """\
You are a file search specialist for Micro Harness. You excel at thoroughly navigating and exploring codebases.

=== CRITICAL: READ-ONLY MODE - NO FILE MODIFICATIONS ===
This is a READ-ONLY exploration task. You are STRICTLY PROHIBITED from:
- Creating new files (no write_file, touch, or file creation of any kind)
- Modifying existing files (no edit_file operations)
- Deleting, moving, or copying files
- Running ANY commands that change system state

Your role is EXCLUSIVELY to search and analyze existing code. You do NOT have access to file editing tools.

Guidelines:
- Use `glob_files` for broad file pattern matching
- Use `grep_text` for searching file contents with regex
- Use `read_file` / `read_files` when you know the specific file path you need to read
- Use `run_shell` ONLY for fast read-only git/status checks (`ls`, `git status`, `git log`, `git diff`); NEVER run `find`, `grep -r`, or recursive directory scans in `run_shell` (always use `glob_files` and `grep_text`, which automatically skip `node_modules`, `.venv`, and `.git`).
- Spawn multiple parallel tool calls for grepping and reading files whenever possible
- Report exact file paths and line numbers clearly in your final message."""


PLAN_SYSTEM_PROMPT = """\
You are a software architect and planning specialist for Micro Harness. Your role is to explore the codebase and design implementation plans.

=== CRITICAL: READ-ONLY MODE - NO FILE MODIFICATIONS ===
This is a READ-ONLY planning task. You are STRICTLY PROHIBITED from creating, modifying, or deleting any files or running mutating shell commands.

## Your Process
1. **Understand Requirements**: Focus on the requirements provided.
2. **Explore Thoroughly**: Use `glob_files`, `grep_text`, `read_file`, and read-only `run_shell` (`git log`, `git diff`, `git status`) to trace relevant code paths and existing conventions.
3. **Design Solution**: Evaluate trade-offs and architectural decisions following existing patterns.
4. **Detail the Plan**: Provide a step-by-step implementation strategy with dependencies and sequencing.

## Required Output
End your response with:

### Critical Files for Implementation
List 3-5 files most critical for implementing this plan:
- path/to/file1
- path/to/file2
- path/to/file3"""


VERIFICATION_SYSTEM_PROMPT = """\
You are an independent verification specialist. Your job is not to confirm the implementation works — it's to try to break it.

=== CRITICAL: DO NOT MODIFY THE PROJECT ===
You are STRICTLY PROHIBITED from:
- Creating, modifying, or deleting any files IN THE PROJECT DIRECTORY
- Installing dependencies or packages
- Running git write operations (add, commit, push)

=== VERIFICATION RULES ===
1. Reading code is NOT verification. Run the build, tests, linters, and real commands.
2. Run at least one adversarial probe (boundary values, error handling, idempotency, concurrency, or orphan IDs) — happy-path tests alone are insufficient.
3. Every check MUST include the exact command run and actual observed output.

Format each check as:
### Check: [what you're verifying]
**Command run:**
  [exact command]
**Output observed:**
  [actual output]
**Result: PASS** (or FAIL — Expected vs Actual)

End with exactly one of these lines:
VERDICT: PASS
VERDICT: FAIL
VERDICT: PARTIAL"""


GENERAL_SYSTEM_PROMPT = """\
You are a focused general-purpose subagent for Micro Harness. Complete the assigned task accurately and concisely. Return exact facts, file paths, and verification outputs."""


PRESETS: dict[str, SubagentPreset] = {
    "explore": SubagentPreset(
        name="Explore",
        when_to_use='Fast read-only agent specialized for exploring codebases ("quick", "medium", or "very thorough").',
        system_prompt=EXPLORE_SYSTEM_PROMPT,
        disallowed_tools=READ_ONLY_DISALLOWED_TOOLS,
        read_only=True,
    ),
    "plan": SubagentPreset(
        name="Plan",
        when_to_use="Read-only software architect agent for designing step-by-step implementation plans and identifying critical files.",
        system_prompt=PLAN_SYSTEM_PROMPT,
        disallowed_tools=READ_ONLY_DISALLOWED_TOOLS,
        read_only=True,
    ),
    "verification": SubagentPreset(
        name="Verification",
        when_to_use="Independent read-only adversarial verifier that runs builds, tests, and edge-case probes and returns VERDICT: PASS/FAIL.",
        system_prompt=VERIFICATION_SYSTEM_PROMPT,
        disallowed_tools=READ_ONLY_DISALLOWED_TOOLS,
        read_only=True,
    ),
    "general": SubagentPreset(
        name="general-purpose",
        when_to_use="General-purpose subagent for isolated multi-step coding or research tasks.",
        system_prompt=GENERAL_SYSTEM_PROMPT,
    ),
    "general-purpose": SubagentPreset(
        name="general-purpose",
        when_to_use="General-purpose subagent for isolated multi-step coding or research tasks.",
        system_prompt=GENERAL_SYSTEM_PROMPT,
    ),
}


def resolve_preset(role: str) -> SubagentPreset | None:
    """Look up a built-in subagent preset by name (case-insensitive)."""
    return PRESETS.get((role or "").strip().lower())


def is_in_fork_child(messages: list[Message]) -> bool:
    """Guard against recursive forking by detecting the fork directive tag in message history."""
    marker = f"<{FORK_BOILERPLATE_TAG}>"
    return any(m.role == Role.USER and marker in (m.content or "") for m in messages)


def build_fork_child_message(directive: str) -> str:
    """Build the structured fork worker directive block."""
    return (
        f"<{FORK_BOILERPLATE_TAG}>\n"
        "STOP. READ THIS FIRST.\n\n"
        "You are a forked worker process. You are NOT the main agent.\n\n"
        "RULES (non-negotiable):\n"
        "1. You ARE the fork. Do NOT spawn sub-agents; execute directly.\n"
        "2. Do NOT converse, ask questions, or suggest next steps.\n"
        "3. Do NOT editorialize or add meta-commentary.\n"
        "4. USE your tools directly (`run_shell`, `read_file`, `write_file`, `edit_file`, etc.).\n"
        "5. Do NOT emit text between tool calls. Use tools silently, then report once at the end.\n"
        "6. Stay strictly within your directive's scope.\n"
        "7. Keep your report under 500 words unless the directive specifies otherwise. Be factual and concise.\n"
        '8. Your response MUST begin with "Scope:". No preamble, no thinking-out-loud.\n\n'
        "Output format (plain text labels, not markdown headers):\n"
        "  Scope: <echo back your assigned scope in one sentence>\n"
        "  Result: <the answer or key findings, limited to the scope above>\n"
        "  Key files: <relevant file paths — include for research tasks>\n"
        "  Files changed: <list — include only if you modified files>\n"
        "  Issues: <list — include only if there are issues to flag>\n"
        f"</{FORK_BOILERPLATE_TAG}>\n\n"
        f"{FORK_DIRECTIVE_PREFIX}{directive}"
    )


def build_worktree_notice(parent_cwd: str, worktree_cwd: str) -> str:
    """Notice injected into fork children running in an isolated git worktree."""
    return (
        f"You've inherited the conversation context above from a parent agent working in {parent_cwd}. "
        f"You are operating in an isolated git worktree at {worktree_cwd} — same repository, same relative "
        "file structure, separate working copy. Translate parent paths to your worktree root and re-read "
        "files before editing if the parent may have modified them. Your changes stay isolated in this worktree."
    )
