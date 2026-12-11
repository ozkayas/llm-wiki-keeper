# Roadmap

Ideas and open checks, not yet scheduled. Not part of any release.

## Session notes feed the wiki (deferred 2026-12-11)

`son-durum/<branch>.md` is overwritten each session, so its history is lost, and a
learning from a session only reaches the wiki if someone writes a note and ingests it.

Idea: when a meaningful piece of work ends, the agent also writes a short dated note to
`raw/sessions/YYYY-MM-DD-<branch>.md` (what was done, what was learned or decided). The
normal ingest then treats it like any other source. The ≥2-mention threshold is the noise
filter: a one-off session never becomes a page; something that comes up again does.

Open questions before building it:

- Who triggers it: the AGENTS.md instruction alone, or a Stop hook reminder?
- One note per session or per day per branch?
- Do session notes need a different trust level than documents?

## To verify in real sessions

The v1.1.0 hooks were tested by running the hook commands by hand, not inside real agent
sessions. Check with `lint` (L19) after real use:

- Claude Code, Codex and Antigravity each fire the SessionStart hook in a project.
- Codex and Antigravity find the skill when it is installed globally (`npx skills add ... -g`).
  Single-user reports say they sometimes miss `~/.agents/skills` (Codex) or the global
  skills folder (Antigravity).
