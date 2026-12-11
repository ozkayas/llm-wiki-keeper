---
name: llm-wiki-keeper
description: "Build and query an LLM-maintained wiki (OKF v0.2 bundle) that learns from being used — questions, notes and repo answers land back in the graph (modes: ingest, query, lint)."
---

# LLM Wiki — layer 03, interactive

You maintain a wiki that an LLM writes, an LLM reads, and — new in this layer —
that **learns from being used**. Layers 01 and 02 only grew when someone ingested
something. Here, asking it a question can leave the wiki better than it found it:
questions are logged, synthesized answers become notes, questions the wiki cannot
answer become open questions, and a question about an ingested repo produces a new
source-like page that flows through the same ingest tail as any source.

The discipline that makes this safe is **regime separation** (`CONVENTIONS.md`
§13): reading a source can never change what the wiki says that source means.

The wiki is an Open Knowledge Format **v0.2** bundle (`wiki/`), with user
preferences in `wiki-<slug>/config.yml`. A lint mode checks its health (`LINT.md`).

Five files carry the contract, and you follow them exactly (they live in
`.agents/skills/llm-wiki-keeper/`; every agent prompt you write must name them by
the exact path, for example `.agents/skills/llm-wiki-keeper/PAGES.md`. If that path
does not exist, look in the directory of this skill file):

- `CONVENTIONS.md` — layout, identity, threshold, links, log, config, OKF, write regimes.
- `PAGES.md` — the template and receipt for every page type.
- `SOURCES.md` — the adapter contract, the routing table, and how to add an origin.
- `QUERY.md` — the whole query path, Q.1–Q.8.
- `LINT.md` — the whole lint path, L.1–L.8.

Read the first two before your first write in a session, and `QUERY.md` before
your first answer.

---

## Step 0 — Locate the wiki

Glob `wiki-*/` in the project root and keep the ones that contain both `raw/` and
`wiki/`. Once you have the wiki, read `wiki-<slug>/config.yml` (`language`, `tags`,
`stale_after_days`). A missing config on an existing wiki means the defaults
(`language: en`, `tags: optional`, `stale_after_days: 60`), not an error.

| Found | Do |
|---|---|
| exactly 1 | Use it. |
| more than 1 | Ask the user which one. |
| 0, ingest mode | Propose a slug from the topic of the incoming notes (kebab-case, e.g. `ai-engineering`), confirm it with the user, then create the wiki. With no ask-user capability, use the proposed slug and say so in your report. |
| 0, query mode | Say there is no wiki yet and stop. Do not create one to answer a question. |

Creating a wiki (ingest mode, slug confirmed):

- No ask-user capability (for example you are a subagent): write config.yml with the defaults and say so in your report.
- Otherwise ask the user **once**, with your ask-user capability, the three config questions: the language wiki pages are
written in; whether tags are `optional` or `forbidden`; and `stale_after_days`
(default 60). Then write `wiki-<slug>/config.yml` per `CONVENTIONS.md` §10a with
the answers (defaults for anything left unanswered) and never ask again.

```bash
mkdir -p wiki-<slug>/raw wiki-<slug>/wiki/sources wiki-<slug>/wiki/entities wiki-<slug>/wiki/concepts
uv run --script .agents/skills/llm-wiki-keeper/scripts/append_log.py \
  --wiki-dir wiki-<slug> --op Creation --text "Initialized the wiki."
```

`append_log.py` creates `wiki/log.md` (with `# Log`) when it is missing.

Then install the session hook (see **Session status** below):

```bash
python3 ~/.agents/skills/llm-wiki-keeper/scripts/install_session_hook.py --wiki-dir wiki-<slug>
```

Pass its `notes` on to the user: Codex asks for a one-time approval in `/hooks`,
Claude Code for workspace trust.

## Step 1 — Detect mode

**Ingest** iff the user used an explicit verb (*ingest, add, build, index*) **or**
dropped file/directory paths. **Lint** iff the user said *lint*, *health check*,
*audit* or *check the wiki*. Everything else is **query**.

When it is ambiguous, choose **query**. Redirecting a query is cheap; a
mis-triggered ingest writes files the user did not ask for.

---

## Spawning subagents

Every page in this layer is written by a subagent defined in `agents/`. To spawn
one, whatever your harness calls it:

1. Read `agents/<name>.md`.
2. Pass its **entire body as the subagent's prompt**, followed by the inputs its
   Inputs table lists, as plain `key: value` lines. When the subagent can read
   files, you may instead pass the agent file's path
   (`.agents/skills/llm-wiki-keeper/agents/<name>.md`) plus the inputs, and tell it
   to follow that file; this is cheaper. Pasting the whole body stays the fallback.
3. Run it on a Sonnet-class model (or your provider's equivalent mid-tier model;
   fall back to the harness default). The agent file states its own preference.
4. Run them **in parallel** when your harness supports it, sequentially when it
   does not. The result is identical, only slower.
5. Expect **exactly one JSON receipt** back. If an agent returns prose instead,
   re-read the receipt shape in its file and re-run that one agent.

*(In Claude Code: the Task/Agent tool, one call per writer, several in one message
to run them concurrently.)*

Why this is the whole lesson: a raw file is read exactly **once**, by one
`source_writer`, and never enters your context or any other agent's. You see
receipts — a few hundred tokens each. `page_writer` reads only source pages;
`overview_writer` reads only frontmatter. That is why 50 sources cost about the
same orchestrator context as 5.

---

# Ingest path

You route and delegate. The only files you write yourself are `config.yml` (once,
at creation) and the report to the user; `wiki/log.md` changes only through
`append_log.py`.

### 1.0 Route each input

Match every input against the routing table in `SOURCES.md`, first match wins:

| Input | Origin | Raw artifact | Writer |
|---|---|---|---|
| an existing path on disk | `local` | `raw/<slug>.md` | `source_writer` |
| `github.com/<owner>/<repo>` or `*.git` | `repo` | `raw/repos/.github-<owner>-<repo>/` | `repo_writer` |
| `youtube.com` / `youtu.be` | `youtube` | `raw/youtube-<slug>.md` | `source_writer` |
| any other `http(s)://` | `article` | `raw/article-<slug>.md` | `source_writer` |

The YouTube adapter is a deliberate skeleton: it raises `NotImplementedError` with
a pointer to `SOURCES.md § How to add a source`. When a user drops a YouTube URL,
run it, report the failure plainly, and continue with the other inputs.

### 1.1 Collect inputs and dedup

Expand every path the user gave you:

- a directory → **recursively every `*.md` inside it**. An `assets/` folder is not
  a list of inputs — nothing inside it becomes a source. Its files travel later,
  in 1.2, as attachments of the notes that embed them.
- a file → itself.

For each input compute its raw path from the routing table — for a local note
`raw/<slug>.md`, where `<slug>` is the **filename stem**, slugified: lowercase,
every run of non-alphanumeric characters (dots and punctuation included)
collapsed to a single `-`, leading/trailing `-` stripped, ASCII only, truncated to
60 characters (if the cut lands inside a word, go back to the previous `-`; `CLAUDE.md` is `claude-md`). The
adapters derive their own slugs the same way, from the URL's last path segment or
from `<owner>-<repo>`.

Then split the inputs (this is the whole of dedup — see `CONVENTIONS.md` §4):

```bash
ls wiki-<slug>/raw/ 2>/dev/null; ls wiki-<slug>/raw/repos/ 2>/dev/null   # everything already ingested, by identity
```

- raw path exists → **skipped**. Report the input by name plus the
  `original_path` recorded on its existing page. If the incoming file differs in
  content from `raw/`, say so explicitly and still skip.
- raw path free → **new**.
- **repo that already exists → refreshed, not skipped** (`CONVENTIONS.md` §7).

There is **no cap in this layer.** Layer 01 capped a run at 10 notes because one
context had to hold all of them; here each raw file is read by its own subagent
and you only ever see receipts. Do sanity-check the count with the user before
spawning 50 agents, and batch them in groups your harness can actually run.

### 1.2 Run the adapter for each new input

One adapter call per input, per the recipes in `SOURCES.md`:

```bash
# local — the note, then the attachments it embeds (see CONVENTIONS.md §4)
cp "<input path>" "wiki-<slug>/raw/<slug>.md"
mkdir -p "wiki-<slug>/raw/assets"
cp "<dir of the input note>/assets/<embedded file>" "wiki-<slug>/raw/assets/"   # skip if it exists

# article
uv run --script .agents/skills/llm-wiki-keeper/scripts/fetch_article.py \
  --url "<url>" --wiki-dir wiki-<slug>

# repo
uv run --script .agents/skills/llm-wiki-keeper/scripts/clone_repo.py \
  --repo "<url>" --wiki-dir wiki-<slug>
```

Keep each receipt — the writers need `original_path`, `title`, `source_url`,
`authors`, `published_date`, and for repos `clone_path`, `commit_sha`, `branch`.
A **local note has no adapter receipt beyond `original_path` and the raw path**: you
never read `raw/`, so the `source_writer` derives the title from the first H1, else
the filename stem.
If an article receipt carries a `warning`, surface it and do not write a source
page from a paywall stub.

### 1.3 Spawn one writer per new raw artifact

List the existing pages once, and pass them to every writer so they reuse
canonical slugs instead of inventing near-duplicates. Pass `language` and `tags`
from `config.yml` to **every** writer agent as inputs, alongside the ones its
Inputs table lists:

```bash
ls wiki-<slug>/wiki/entities wiki-<slug>/wiki/concepts
```

On a first run both directories are empty. Pass an empty list; do not skip the input.

- **File artifacts** → one `agents/source_writer.md` per raw file, in parallel.
- **Repos** → one `agents/repo_writer.md` (`mode: architecture`) per repo, output
  `wiki/repos/github-<owner>-<repo>/ARCHITECTURE.md`.

Collect the receipts. Union of `entities_referenced` and `concepts_referenced`
across them is your "touched slugs" set for the tail. Do not read the pages the
writers produced — the receipt is the interface.

### 1.4 Ingest tail — entity and concept pages

```bash
uv run --script .agents/skills/llm-wiki-keeper/scripts/count_mentions.py --wiki-dir wiki-<slug> 2>/dev/null
```

Add `2>/dev/null` when you only need the JSON (the table goes to stderr). The `qualifying` lists are the slugs at ≥2 distinct source-like pages — now
counted across `wiki/sources/` **and** `wiki/repos/*/`, so a repo can be one of the
two sources that materialize a concept.

Slugs at 1 mention get no page; list them as waiting.

Spawn one `agents/page_writer.md` per qualifying slug **that one of this run's new
pages touched**, in parallel, passing the `source_pages` the script listed for that
slug, plus `language` and `tags`. A slug that was already qualifying and that no new page mentions has not
changed — leave it alone.

### 1.5 Rewrite the overview

Spawn `agents/overview_writer.md` with the `count_mentions.py` output (inline, or saved to a scratch file whose path you pass as `mentions_json`), plus `language` and `tags`. It walks
frontmatter and reads at most 5 full pages.

### 1.6 Rebuild the index

Do it once, at the end of 1.7, after every log entry (the `Ingest` call and the overview's `Update` call) has been appended.

### 1.7 Append to the log

Never edit `wiki/log.md` by hand. One block, several bullets, op `Ingest`
(repeat `--text`; bullets are written in the given order, newest block on top):

```bash
uv run --script .agents/skills/llm-wiki-keeper/scripts/append_log.py --wiki-dir wiki-<slug> --op Ingest \
  --text "Ingested N notes from \`<path>\`; skipped M already present (<names>)." \
  --text "Source pages: [<title>](sources/<slug>.md), ..." \
  --text "New pages: [<title>](concepts/<slug>.md) (concept, 2 sources), ..." \
  --text "Updated pages: [<title>](concepts/<slug>.md) (2 to 3 sources), ..." \
  --text "Waiting at 1 mention: <slug>, <slug>."
```

Links in log text are relative to `wiki/log.md` (`sources/a.md`, no leading `..`).
One call with several `--text` produces **one bullet line per `--text`**, all under
the same bold op word (`**Ingest**`), in the given order.
The overview rewrite in 1.5 is logged by a **separate `Update` call made after the
`Ingest` call**, so `Update` shows above `Ingest` in the newest-first log. That is expected.

Then run the index rebuild of 1.6, once. Fix anything it reports as an `ERROR:` (a page with no `type`) before moving on.

```bash
uv run --script .agents/skills/llm-wiki-keeper/scripts/build_index_md.py --wiki-dir wiki-<slug>
```

### 1.7b Check the open questions

If `wiki/open-questions.md` exists, read it and add **one bullet** to your report
naming any open questions the new sources appear to address. Do not edit the file
and do not mark anything resolved — a human decides whether an answer landed, and
the open question stays until they say so.

### 1.8 Report back

New, skipped and refreshed counts by origin, the pages your agents wrote, the wiki
path, and one line telling the user to open `wiki-<slug>/wiki/index.md` in
Obsidian (graph and backlinks work, links are plain relative markdown). If any slug is sitting
at exactly 1 mention, name a couple — that is the wiki's own to-do list.

---

# Session status — `son-durum/<branch>.md`

The wiki holds what we **know**; `wiki-<slug>/son-durum/<branch>.md` holds where the
**last session on that git branch stopped**: three short headings (last done, open,
next step), under 2000 characters, overwritten rather than appended. One file per
branch (`/` in the name becomes `-`; the main branch too: `main.md` or `master.md`), so parallel
worktrees never write the same file and merges never conflict. It sits outside the
bundle, like `config.yml`, and is not a wiki page.

- **Where things live** — this skill is installed **once, globally**
  (`~/.agents/skills/llm-wiki-keeper`, see the repo README). A project holds only its
  data: the wiki, its status files, and three small hook configs that call the global
  script. Projects without a wiki get nothing.
- **Read** — a project-level SessionStart hook runs the global `scripts/session_start.py`,
  which finds the project from where the agent runs (git root, or the folder holding `wiki-*/`). It
  prints this branch's file in full, plus one line from each other worktree's file
  (read from that worktree's folder), so parallel sessions know about each other. No
  model call; it only reads files. Each agent has its own config, all calling the same
  script: `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex),
  `.agents/hooks.json` (Antigravity). Each run also writes
  `wiki-<slug>/.hook-izi.json` (`{agent: last fired}`, git-ignored).
- **Write** — the agent, following the block `install_session_hook.py` keeps in
  `AGENTS.md`, updates only its own branch's file when a meaningful piece of work ends.
  The hook never writes it.
- **Merge** — when a branch is merged, its file is deleted; a still-open item moves
  to the main branch's file. Lint flags files whose branch no longer exists.
- **Install / repair** — `install_session_hook.py --wiki-dir wiki-<slug>` creates
  whatever is missing for the current branch, moves an old single `son-durum.md`,
  refreshes the managed `AGENTS.md` block, and never overwrites a status file;
  `--check` only reports. Hook commands left by an older project-local copy are rewritten
  to the global script. It runs at wiki creation; on an older wiki, run it when lint
  reports L17 or L18.
- **Git root** — the installer refuses (exit 2, `mode: refused`) when the project
  folder is not the single git root: git lives in a subfolder, or nested repos sit
  inside. Agents started in such a repo would never see the hooks. Fix the layout
  first (move the nested `.git` up, with a backup); without any git it still works,
  with `main.md` only.
- **Worktrees** — create them next to the project folder
  (`git worktree add ../<project>-wt-<n> -b <branch>`) and start the agent in the
  worktree's root; the hook configs and this skill come with the checkout.
- **Health** — lint checks L17 (this branch's file missing or too long, an old single
  file, files of deleted branches), L18 (an agent has no hook config) and L19
  (configured but never fired, or when it last fired).

# Query path — see `QUERY.md`

When Step 1 selects query mode, **read `QUERY.md` now and follow it**; the rest of
this file is ingest-only. It covers Q.1 locate, Q.2 load the index, Q.3 the
disclosure ladder, Q.4 classify the question, Q.5 the general path and its
save-back rules, Q.6 the repo path (including the ingest tail a repo note must run
through), Q.7 open questions, and Q.8 log and present.

The one-line summary: **always write the slim question page; write a note only when
the answer cited ≥2 wiki pages or the user asked you to; never edit an
ingest-owned page.**

# Lint path — see `LINT.md`

When Step 1 selects lint mode, **read `LINT.md` now and follow it**. It covers L.1 locate,
L.2 the deterministic script, L.3 reviewer agents per group of pages, L.4 merge, L.5 the
report page, L.6 open questions, L.7 log and index, and L.8 present.

The one-line summary: **lint writes only `wiki/lint/YYYY-MM-DD.md` and appends to
`open-questions.md`; deleting empty stubs and rebuilding indexes happen only after a yes.**

---

## Harness notes

This skill is written for any agent harness. It needs five capabilities:

| Capability | Used for |
|---|---|
| read a file | raw notes, wiki pages |
| write a file | every page you create |
| run a shell command | `cp`, `ls`, `mkdir`, the scripts |
| ask the user | the wiki slug, which wiki to use, the three `config.yml` questions at creation. Without it: write `config.yml` with the defaults and say so in your report. |
| spawn a subagent | every page written in this layer |

In Claude Code those are `Read`, `Write`, `Bash`, `AskUserQuestion` and the
Task/Agent tool. `wiki-<slug>/config.yml` is the only per-wiki state outside the
bundle; read it at Step 0. Nothing in this skill pins a model or a tool name — the agent
files state a model *preference* in prose, and any harness that can run a
sub-conversation with a prompt can run them.

## Agent reference

Read the file, pass its body as the prompt, collect one JSON receipt.

| Agent | Reads | Writes |
|---|---|---|
| `agents/source_writer.md` | one `raw/` file — the only agent that may | one `wiki/sources/<slug>.md` |
| `agents/repo_writer.md` | one clone under `raw/repos/` | one page under `wiki/repos/<repo>/` |
| `agents/page_writer.md` | the source-like pages for one slug | one `wiki/entities/` or `wiki/concepts/` page |
| `agents/overview_writer.md` | frontmatter, plus ≤5 full pages | `wiki/overview.md` |
| `agents/lint_reviewer.md` | a group of ≤6 pages, the pages they cite, and one raw file per source page for the spot check | nothing; returns findings as JSON |
| `agents/repo_writer.md` (`mode: question`) | one clone, plus the repo's `ARCHITECTURE.md` | one `wiki/repos/<repo>/<question-slug>.md` — **wired up in this layer** (`QUERY.md` Q.6) |

## Script reference

The seven uv scripts below are PEP 723 single files; `session_start.py` and `install_session_hook.py` are plain stdlib Python 3 (`python3 ...`), so the hook starts fast — `uv` installs their dependencies on
the first run. You run them; the user never does. Paths below are relative to the layer directory.

| Script | Call | Does |
|---|---|---|
| `scripts/count_mentions.py` | `uv run --script .agents/skills/llm-wiki-keeper/scripts/count_mentions.py --wiki-dir wiki-<slug>` | Frontmatter walk over source-like pages → `{slug: [pages]}` + the `qualifying` list at ≥2. JSON on stdout, table on stderr. |
| `scripts/build_index_md.py` | `uv run --script .agents/skills/llm-wiki-keeper/scripts/build_index_md.py --wiki-dir wiki-<slug>` | Regenerates `wiki/index.md` (frontmatter `okf_version: "0.2"`) and each `wiki/<subdir>/index.md` (no frontmatter) from page frontmatter, then checks OKF conformance. Deterministic: same input, same bytes. |
| `scripts/append_log.py` | `uv run --script .agents/skills/llm-wiki-keeper/scripts/append_log.py --wiki-dir wiki-<slug> --op <Creation\|Ingest\|Query\|Lint\|Update> --text "..." [--text "..."]` | Inserts one entry block at the top of its date group in `wiki/log.md` (newest first), creating the file or group when missing. Repeat `--text` for several bullets in one block. Optional `--date YYYY-MM-DD`. |
| `scripts/lint.py` | `uv run --script .agents/skills/llm-wiki-keeper/scripts/lint.py --wiki-dir wiki-<slug> --json-only 2>/dev/null` | Read-only deterministic checks L01–L15. JSON `{findings, summary, config, checked_pages, pages}` on stdout, table on stderr, exit 1 when an error exists. |
| `scripts/clone_repo.py` | `--repo <url> --wiki-dir wiki-<slug>` | Shallow-clones into `raw/repos/.github-<owner>-<repo>/`, or refreshes it. JSON receipt with `commit_sha` and `action`. |
| `scripts/fetch_article.py` | `--url <url> --wiki-dir wiki-<slug>` | `curl` → body isolation → markdown at `raw/article-<slug>.md`. Warns when the body looks like a paywall. |
| `scripts/fetch_youtube.py` | `--url <url> --wiki-dir wiki-<slug>` | Skeleton. Raises `NotImplementedError` — the workshop exercise in `SOURCES.md`. |

No script writes wiki content. They fetch, they count, they render — every word in
`wiki/` is written by an agent (the log is the one file a script edits, and only
through `append_log.py`).
