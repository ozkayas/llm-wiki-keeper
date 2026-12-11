# Changelog

Versions follow [semver](https://semver.org):

- **Patch** (`1.1.x`): wording fixes; the skill does the same things.
- **Minor** (`1.x.0`): new capabilities or checks; existing wikis keep working, lint can raise new findings.
- **Major** (`x.0.0`): a change to the wiki format or to how a mode works.

The version lives in `VERSION`; each release is a git tag `vX.Y.Z`.

## v1.1.0 (2026-12-11)

- **Session status** (`son-durum/<branch>.md`): one short "where did the last session stop" file
  per git branch, outside the bundle. A project-level SessionStart hook (Claude Code, Codex,
  Antigravity) prints this branch's file plus one line per parallel worktree. Plain stdlib
  Python, no model call.
- `scripts/install_session_hook.py`: idempotent installer (`--check` reports only); writes the
  three hook configs, the branch's status file and a managed `AGENTS.md` block; refuses when
  the project folder is not the single git root; rewrites hook commands left by a project-local copy.
- `scripts/session_start.py`: the hook; finds the project from where the agent runs, so the
  skill works when installed globally (`-g`).
- Lint: L17 (status file missing, too long, old single file, deleted branch), L18 (hook config
  missing per agent), L19 (configured but never fired / last fired). One info line when the hook
  was never installed.

## v1.0.0 (2026-11-02)

The version published before numbering started (`npx skills add ozkayas/llm-wiki-keeper`):
OKF v0.2 format, ingest / query / lint modes, `config.yml` preferences, lint L01-L16, open questions.
