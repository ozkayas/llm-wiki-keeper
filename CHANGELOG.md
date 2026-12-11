# Changelog

Versions follow semver. The version lives in `VERSION`; each release is a git tag `vX.Y.Z`.

## 1.0.0 — 2026-12-11

First versioned release.

- **Session status** (`son-durum/<branch>.md`): one short "where did the last session stop" file
  per git branch, outside the bundle. A project-level SessionStart hook (Claude Code, Codex,
  Antigravity) prints this branch's file plus one line per parallel worktree. Plain stdlib
  Python, no model call.
- `scripts/install_session_hook.py`: idempotent installer (`--check` reports only); writes the
  three hook configs, the branch's status file and a managed `AGENTS.md` block; refuses when
  the project folder is not the single git root.
- `scripts/session_start.py`: the hook; finds the project from where the agent runs, so the
  skill can be installed globally.
- Lint: L17 (status file missing, too long, old single file, deleted branch), L18 (hook config
  missing per agent), L19 (configured but never fired / last fired). Reported as one info line
  when the hook was never installed.
- Install model: the skill is global (`~/.agents/skills/llm-wiki-keeper`); projects keep only
  their data and hook configs.
