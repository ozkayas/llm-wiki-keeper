#!/usr/bin/env python3
"""SessionStart hook: put this branch's status note into the agent's context.

The skill is installed once, globally (~/.agents/skills/llm-wiki-keeper); only projects that
have a wiki carry a hook config (written by install_session_hook.py) that calls:

  python3 "$HOME/.agents/skills/llm-wiki-keeper/scripts/session_start.py" --harness claude|codex|antigravity

The project is found from where the agent runs, not from where this script lives:
$CLAUDE_PROJECT_DIR, else the event's `cwd` / `workspacePaths`, else the process cwd; then its
git root (a worktree is its own root), else the nearest folder above that holds a wiki-*/.

One status file per git branch, so parallel worktrees never overwrite each other:

  wiki-<slug>/son-durum/<branch>.md      (branch name with "/" turned into "-")

What it does, and nothing more (no model call, no network):
  1. Find the project root and its current branch (a worktree has its own copy).
  2. Print that branch's status file in full, plus one line from each OTHER worktree's
     status file (read from that worktree's folder on disk), so parallel sessions know
     about each other. If this branch has no file yet, say which path to create.
  3. Record that the hook fired: wiki-<slug>/.hook-izi.json  {"<harness>": "<UTC ISO time>"}.
     lint.py (L19) reads it to tell "installed" from "actually fires".

Output shape per agent:
  claude, codex  -> {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "..."}}
  antigravity    -> {"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}

It never fails the session: every error is swallowed and the exit code is 0.
Standard library only, so it starts fast without uv. install_session_hook.py and lint.py
import the helpers below, so the branch-to-file rule lives in one place.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

STATUS_DIR = "son-durum"
TRACE_FILE = ".hook-izi.json"
MAX_CHARS = 2500  # hard cut for this branch's text; lint warns at 2000 (L17)
OTHER_LINE_CHARS = 160
HARNESSES = ("claude", "codex", "antigravity")
DEFAULT_BRANCH = "main"


# ------------------------------------------------------------ helpers ---


def start_dir(event: dict | None = None) -> Path:
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return Path(env)
    event = event or {}
    if isinstance(event.get("cwd"), str) and event["cwd"]:
        return Path(event["cwd"])
    paths = event.get("workspacePaths")
    if isinstance(paths, list) and paths and isinstance(paths[0], str):
        return Path(paths[0])
    return Path.cwd()


def project_root(start: Path) -> Path:
    """Git root of start (a worktree is its own root), else the nearest folder holding a wiki-*/."""
    top = (git(start, "rev-parse", "--show-toplevel") or "").strip()
    if top:
        return Path(top)
    for d in [start, *start.parents]:
        if wikis(d):
            return d
    return start


def language(wiki: Path) -> str:
    cfg = wiki / "config.yml"
    try:
        m = re.search(r"^language:\s*['\"]?([A-Za-z-]+)", cfg.read_text(), re.M)
    except OSError:
        return "en"
    return "tr" if m and m.group(1).lower().startswith("tr") else "en"


def git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def branch_slug(branch: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", branch.strip()).strip("-.")
    return slug or DEFAULT_BRANCH


def current_branch(root: Path) -> str:
    """Branch of the checkout at root; detached HEAD -> 'detached-<sha7>'; no git -> 'main'."""
    name = (git(root, "branch", "--show-current") or "").strip()
    if name:
        return name
    sha = (git(root, "rev-parse", "--short=7", "HEAD") or "").strip()
    return f"detached-{sha}" if sha else DEFAULT_BRANCH


def status_path(wiki: Path, branch: str) -> Path:
    return wiki / STATUS_DIR / f"{branch_slug(branch)}.md"


def worktrees(root: Path) -> list[tuple[Path, str]]:
    """(path, branch) for every worktree of the repo, this one included. [] without git."""
    out = git(root, "worktree", "list", "--porcelain")
    if not out:
        return []
    result, path, branch = [], None, None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):])
        elif line.startswith("branch "):
            branch = line[len("branch "):].removeprefix("refs/heads/")
        elif line == "" and path is not None:
            result.append((path, branch or "detached"))
            path, branch = None, None
    return result


def local_branches(root: Path) -> set[str] | None:
    out = git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return None if out is None else {b for b in out.splitlines() if b}


def wikis(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("wiki-*") if (p / "wiki").is_dir() and (p / "raw").is_dir())


TEXT = {
    "tr": {
        "branch": "Bu oturumun git dalı: {branch}. Bu dalın durum dosyası: {rel}.",
        "status": "Son oturum durumu (hook ile eklendi):",
        "cut": "[Kesildi: dosya {n} karakterden uzun. Tamamı: {rel}]",
        "none": "Bu dal için henüz durum dosyası yok; AGENTS.md'deki şablonla, anlamlı bir iş bitince oluşturulur.",
        "others": "Paralel çalışan diğer worktree'ler (yalnızca bilgi; onların dosyasına yazılmaz):",
        "empty": "(boş)",
    },
    "en": {
        "branch": "Git branch of this session: {branch}. This branch's status file: {rel}.",
        "status": "Last session's status (added by a hook):",
        "cut": "[Cut: the file is longer than {n} characters. Full text: {rel}]",
        "none": "This branch has no status file yet; it is created from the AGENTS.md template when a meaningful piece of work ends.",
        "others": "Other worktrees running in parallel (for information; do not write their files):",
        "empty": "(empty)",
    },
}


def first_line(text: str) -> str:
    """First line that carries content (not a heading, date line or empty bullet)."""
    for line in text.splitlines():
        s = line.strip().lstrip("-*").strip()
        if not s or line.lstrip().startswith("#") or re.match(r"^(Son güncelleme|Last updated):", s):
            continue
        return s[:OTHER_LINE_CHARS]
    return ""


# --------------------------------------------------------------- hook ---


def record_trace(wiki: Path, harness: str) -> None:
    path = wiki / TRACE_FILE
    try:
        data = json.loads(path.read_text()) if path.is_file() else {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data[harness] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def block_for(wiki: Path, root: Path, branch: str, others: list[tuple[Path, str]]) -> str:
    t = TEXT[language(wiki)]
    own = status_path(wiki, branch)
    rel = own.relative_to(root).as_posix()
    parts = [t["branch"].format(branch=branch, rel=rel)]
    if own.is_file() and own.read_text(errors="replace").strip():
        text = own.read_text(errors="replace").strip()
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS].rstrip() + "\n\n" + t["cut"].format(n=MAX_CHARS, rel=rel)
        parts.append(f"{t['status']}\n\n{text}")
    else:
        parts.append(t["none"])
    lines = []
    for path, other_branch in others:
        f = status_path(path / wiki.name, other_branch)
        if f.is_file():
            lines.append(f"- {other_branch} ({path.name}): {first_line(f.read_text(errors='replace')) or t['empty']}")
    if lines:
        parts.append(t["others"] + "\n" + "\n".join(lines))
    return "\n\n".join(parts)


def render(harness: str, text: str) -> str:
    if harness == "antigravity":
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]}, ensure_ascii=False)
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}, ensure_ascii=False
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", required=True, choices=HARNESSES)
    args = parser.parse_args()
    event: dict = {}
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw) if raw.strip() else {}
        event = event if isinstance(event, dict) else {}
    except (OSError, ValueError):
        pass
    root = project_root(start_dir(event))
    branch = current_branch(root)
    others = [(p, b) for p, b in worktrees(root) if p.resolve() != root.resolve()]
    blocks = []
    for wiki in wikis(root):
        try:
            record_trace(wiki, args.harness)
        except OSError:
            pass
        try:
            blocks.append(block_for(wiki, root, branch, others))
        except OSError:
            pass
    if blocks:
        sys.stdout.write(render(args.harness, "\n\n---\n\n".join(blocks)) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a hook must never break the session
        pass
    sys.exit(0)
