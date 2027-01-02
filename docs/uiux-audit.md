# ZeroHarness Web UI/UX Critique & Action Checklist

Comparison benchmark: **Claude Code**, **OpenAI Codex**, and **Grok**.

---

## 1. Visual Hierarchy & Surface Clutter

- [ ] **Reduce competing borders**: Almost every control (`button`, `.pill-btn`, `.tab-pill`, `.popover-menu`, `.code-block`, `.question-card`) in `web-app/src/tokens.css` uses an explicit `1px solid var(--border)` (`#1e1e23`) or `#262626` outline on `#000000`. Switch passive surfaces to tonal elevation (`#0a0a0c` / `#141418`) with `rgba(255, 255, 255, 0.05)` hairlines, reserving strong borders for focused inputs and destructive/approval actions.
- [ ] **Calm the background canvas**: `web-app/src/utils/particleBackground.ts` renders a 30fps moving white dot-field behind active chat transcripts and headers, adding visual noise during reading/code review. Fade out or disable the particle canvas once a session has messages (keep it only on the empty landing state).

## 2. Header Bar & Navigation

- [ ] **Declutter `HeaderBar.tsx`**: The 48px bar currently packs Sidebar toggle, Brand logo, Multi-tab pills, `+` New Session, Update pill, Status dot, File Explorer toggle, Live Browser toggle, and Settings gear.
- [ ] **Eliminate duplicate session-switching mental models**: Having both a sidebar session list and browser-style top tabs causes clipped tab titles (e.g., `nnector create a connector`). Simplify to Workspace/Session title + panel toggles, or make top tabs optional, and add `Cmd/Ctrl+K` quick-switcher.

## 3. Empty State / First-Run Experience

- [ ] **Center the empty state (`App.tsx`)**: When `entries.length === 0`, vertically center the `zeroharness` hero together with the composer instead of pinning the composer to the bottom with empty space above.
- [ ] **Add starter prompt chips & workspace context**: Show 3-4 one-click starter prompts (e.g., `Audit codebase`, `Fix failing tests`, `Create a connector`, `Explain architecture`) and the active workspace path / git branch badge.

## 4. Composer & Controls Density

- [ ] **Remove pill-soup from `.composer-meta` (`Composer.tsx`)**: Move developer flags like `Intelligent UI: ON/OFF` out of the main composer bar (into Settings or a compact tune menu), leaving only core controls (Model, Permission/Mode, Thinking depth, Attach, Send/Stop).
- [ ] **Surface keyboard shortcut hints**: Add subtle inline hints for `Shift+Tab` (cycle mode), `/` (commands), `@` (file mention), and `Esc` (interrupt) so power-user workflows are discoverable.

## 5. Transcript, Tool Execution & Question Flow

- [ ] **Unify the reading spine**: Lock transcript messages, `Worked` blocks, `SubagentPillRow`, `QuestionCard`, Approval Dock, and `Composer` to one consistent centered `max-width` (`780px`-`820px`) so `Worked` headers do not hug the left edge while assistant replies sit centered.
- [ ] **Collapse answered/skipped `QUESTION` cards**: Move past answered/skipped questions inside the collapsed `Worked` trace instead of leaving full-width boxed `QUESTION` cards in chat history.
- [ ] **Replace hardcoded inline styles on Approval Dock (`App.tsx`)**: Migrate `#262626`, `#0a0a0a`, `#22c55e` inline styles to CSS classes and design tokens in `tokens.css`.
- [ ] **Render inline syntax-colored diffs (`WorkingBlock.tsx`)**: Show compact `+N -M` unified diff previews directly inside `edit_file` / `write_file` steps and a per-turn changed-files summary pill, matching Codex and Claude Code.
- [ ] **Surface live `subagent.progress` on `SubagentPillRow` (`SubagentPortal.tsx`)**: Display live `last_tool`, `tool_count`, and token usage per subagent pill, and anchor subagent rows to the turn that spawned them.

## 6. Frontend Codebase & Styling Debt

- [ ] **Split monolithic `tokens.css` (7,235 lines / 137 KB)**: Break into modular stylesheets (`tokens.css`, `layout.css`, `chat.css`, `composer.css`, `modals.css`, `plugins.css`).
- [ ] **Modularize large TSX files**: Extract SSE/session state and Approval Dock out of `App.tsx` (2,119 lines / 87 KB), and split `PluginsPage.tsx` (71 KB) and `FileExplorerPanel.tsx` (54 KB) into smaller subcomponents.
- [ ] **Remove inline `style={{ ... }}` color overrides**: Centralize all colors and spacing in CSS variables so dark/OLED/light theme tweaks apply consistently everywhere.

## 7. Direct Visual Takeaways (Side-by-Side vs Grok, Claude, ChatGPT, Codex)

- [ ] **Narrow the chat column from `1120px` to `740px`-`780px`**: In ZeroHarness, user bubbles sit on the far right and assistant replies on the far left across ~1100px, forcing wide eye travel. Grok, Claude, ChatGPT, and Codex all keep messages and composer inside a tight `~750px` centered column.
- [ ] **Replace `#000000` + dot-field + hard borders with matte charcoal + tonal elevation**: Claude (`~#1a1a1a` canvas, `#121212` sidebar) and Codex (`~#171717` canvas, `#242424` borderless composer) feel calm and readable without `#1e1e23` boxes around every element.
- [ ] **Hide per-message metadata & text action labels until hover**: Remove permanent `22:19 Copy Revert Retry` text labels and `model · 15.7s · 41.4 tok/s · 22:19` lines under every turn; use compact icon-only actions (`Copy`, `Retry`, `Revert`) on hover like Claude/ChatGPT/Codex, and move telemetry (`ctx`, `ttft`, `tok/s`, `cached`) into a subtle hover/popover instead of a permanent debug footer.
- [ ] **Replace bordered composer pills with borderless inline controls**: Match Codex (`Full access` + `Model` as clean borderless text/dropdowns inside a rounded `#242424` pill) instead of 4 bordered pills (`full ▾`, `model ▾`, `high ▾`, `Intelligent UI: OFF`).
- [ ] **Replace permanent sidebar `Search sessions...` box with a clean `Search` row / `Cmd+K` trigger**: Codex and Claude keep the sidebar clean by making Search a nav row rather than a permanent bordered input box.
- [ ] **Refine `ProvidersPage` & `PluginsPage` surfaces**: Keep the strong 2-column layout from `ProvidersPage` and Grok's Settings/Automations modal, soften inner pill/card borders to tonal fills, and consider full-canvas mode (like Claude/Codex Plugins) or category pills for Plugins/Automations.


