#!/usr/bin/env python3
"""Install (or check) the son-durum.md session hook for one wiki. Idempotent.

  python3 ~/.agents/skills/llm-wiki-keeper/scripts/install_session_hook.py --wiki-dir wiki-<slug> [--check]

The skill itself is global (~/.agents/skills/llm-wiki-keeper); a project only gets its wiki, its
status files and three small hook configs that call the global script. Hook commands written by
an older, project-local copy are rewritten to the global one.

Writes, only what is missing (never overwrites user content):
  wiki-<slug>/son-durum/<branch>.md starter template for the CURRENT branch, in config.yml's language
                                    (an old single wiki-<slug>/son-durum.md is moved here)
  wiki-<slug>/.gitignore            ignores .hook-izi.json (the hook's trace)
  .claude/settings.json             SessionStart hook  (Claude Code)
  .codex/hooks.json                 SessionStart hook  (Codex)
  .agents/hooks.json                SessionStart hook  (Antigravity)
  AGENTS.md                         a marked block telling the agent to keep its branch's file current
                                    (the block between the markers is managed: refreshed when its text changes)

--check writes nothing and reports the same status. Output: one JSON receipt on stdout.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_start import STATUS_DIR, current_branch, git, status_path  # noqa: E402

SCRIPT_MARK = "llm-wiki-keeper/scripts/session_start.py"  # finds our hook entries, old or new
MARK = "llm-wiki-keeper:son-durum"
HOOK_NAME = "llm-wiki-keeper-son-durum"
GLOBAL_SCRIPT = '"$HOME/.agents/skills/' + SCRIPT_MARK + '"'
COMMANDS = {h: f"python3 {GLOBAL_SCRIPT} --harness {h}" for h in ("claude", "codex", "antigravity")}
CONFIG_FILES = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json", "antigravity": ".agents/hooks.json"}

TEMPLATES = {
    "tr": "# Son durum\n\nSon güncelleme: {d}\n\n## Son yapılan\n\n- \n\n## Açık kalan\n\n- \n\n## Sıradaki adım\n\n- \n",
    "en": "# Current status\n\nLast updated: {d}\n\n## Last done\n\n- \n\n## Open\n\n- \n\n## Next step\n\n- \n",
}
AGENTS_BLOCKS = {
    "tr": (
        "## Son durum (`{dir}/<dal>.md`)\n\n"
        "- Her git dalının kendi durum dosyası var: `{dir}/<dal>.md` (dal adındaki `/` yerine `-`; "
        "dalı `git branch --show-current` verir). Ana dalın dosyası da kendi adıyla: `main.md` ya da `master.md`.\n"
        "- Oturum başında hook bu dalın dosyasını ve paralel worktree'lerin birer satırını bağlama ekler. "
        "Eklenmemişse ilk iş kendi dalının dosyasını oku.\n"
        "- Anlamlı bir iş parçası bitince (her cevapta değil) yalnızca kendi dalının dosyasını güncelle: "
        "Son yapılan (2-3 satır), Açık kalan, Sıradaki adım. Üstüne yaz, altına ekleme; 2000 karakteri geçme; tarihi yenile. "
        "Dosya yoksa bu başlıklarla oluştur.\n"
        "- Dal merge edilince o dalın dosyasını sil; hâlâ açık bir iş varsa o satırı ana dalın dosyasına taşı.\n"
        "- Kalıcı bilgi (karar, öğrenilen) buraya değil, kaynak olarak wiki'ye gider.\n"
    ),
    "en": (
        "## Current status (`{dir}/<branch>.md`)\n\n"
        "- Each git branch has its own status file: `{dir}/<branch>.md` (`/` in the branch name becomes `-`; "
        "`git branch --show-current` gives the branch). The main branch uses its own name too: `main.md` or `master.md`.\n"
        "- At session start a hook adds this branch's file and one line per parallel worktree. "
        "If it is not there, read your branch's file first.\n"
        "- When a meaningful piece of work ends (not every reply), update only your branch's file: "
        "Last done (2-3 lines), Open, Next step. Overwrite, do not append; stay under 2000 characters; bump the date. "
        "Create it with these headings if missing.\n"
        "- When the branch is merged, delete its file; move any still-open item to the main branch's file.\n"
        "- Lasting knowledge (decisions, learnings) goes to the wiki as a source, not here.\n"
    ),
}


def language(wiki: Path) -> str:
    cfg = wiki / "config.yml"
    if cfg.is_file():
        m = re.search(r"^language:\s*['\"]?([A-Za-z-]+)", cfg.read_text(), re.M)
        if m and m.group(1).lower().startswith("tr"):
            return "tr"
    return "en"


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: top level is not a JSON object; fix it by hand")
    return data


def hook_state(harness: str, data: dict) -> str:
    """'ok' (current command), 'old' (ours, other command) or 'none'."""
    if harness == "antigravity":
        entry = data.get(HOOK_NAME)
        cmds = [h.get("command", "") for h in (entry or {}).get("SessionStart") or []] if isinstance(entry, dict) else []
    else:
        cmds = [h.get("command", "") for g in (data.get("hooks") or {}).get("SessionStart") or []
                for h in g.get("hooks") or [] if SCRIPT_MARK in str(h.get("command", ""))]
    if not cmds:
        return "none"
    return "ok" if all(c == COMMANDS[harness] for c in cmds) else "old"


def set_hook(harness: str, data: dict) -> dict:
    """Write our hook entry with the current command, dropping any older entry of ours."""
    entry = {"type": "command", "command": COMMANDS[harness], "timeout": 10}
    if harness == "antigravity":
        data[HOOK_NAME] = {"SessionStart": [entry]}
        return data
    groups = data.setdefault("hooks", {}).setdefault("SessionStart", [])
    kept = []
    for g in groups:
        g["hooks"] = [h for h in g.get("hooks") or [] if SCRIPT_MARK not in str(h.get("command", ""))]
        if g["hooks"]:
            kept.append(g)
    kept.append({"hooks": [entry]})
    data["hooks"]["SessionStart"] = kept
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-dir", required=True)
    parser.add_argument("--check", action="store_true", help="report only, write nothing")
    args = parser.parse_args()

    wiki = Path(args.wiki_dir).expanduser().resolve()
    if not (wiki / "wiki").is_dir():
        raise SystemExit(f"not a wiki dir (no wiki/ inside): {wiki}")
    root = wiki.parent
    lang = language(wiki)

    # 0. The project folder must be the git root: otherwise agents started in the repo
    #    never see these hooks, and a worktree would not carry them.
    top = (git(root, "rev-parse", "--show-toplevel") or "").strip()
    nested = sorted(str(p.parent.relative_to(root)) for p in root.glob("*/.git"))
    problem = None
    if top and Path(top).resolve() != root.resolve():
        problem = f"the git root is {top}, not the project folder {root}"
    elif not top and nested:
        problem = f"the project folder is not a git repo, but these subfolders are: {', '.join(nested)}"
    elif top and nested:
        problem = f"nested git repos inside the project: {', '.join(nested)}"
    if problem:
        print(json.dumps({"mode": "refused", "project_root": str(root), "problem": problem,
                          "fix": "make the project folder the single git root (move the nested .git up, keeping a backup), then re-run"},
                         indent=2, ensure_ascii=False))
        raise SystemExit(2)

    write = not args.check
    receipt: dict = {"mode": "check" if args.check else "install", "project_root": str(root), "created": [], "ok": [], "missing": [], "notes": []}

    def mark(name: str, present: bool, did_create: bool) -> None:
        (receipt["created"] if did_create else receipt["ok"] if present else receipt["missing"]).append(name)

    # 1. this branch's status file (moving an old single son-durum.md into place)
    branch = current_branch(root)
    status = status_path(wiki, branch)
    legacy = wiki / "son-durum.md"
    present = status.is_file()
    if not present and write:
        status.parent.mkdir(parents=True, exist_ok=True)
        if legacy.is_file():
            legacy.rename(status)
            receipt["notes"].append(f"moved {legacy.relative_to(root).as_posix()} to {status.relative_to(root).as_posix()}")
        else:
            status.write_text(TEMPLATES[lang].format(d=date.today().isoformat()))
    elif legacy.is_file():
        receipt["notes"].append(f"old {legacy.relative_to(root).as_posix()} still exists next to {STATUS_DIR}/; merge it by hand")
    receipt["branch"] = branch
    mark(status.relative_to(root).as_posix(), present, not present and write)

    # 2. .gitignore for the trace
    gi = wiki / ".gitignore"
    lines = gi.read_text().splitlines() if gi.is_file() else []
    present = ".hook-izi.json" in lines
    if not present and write:
        gi.write_text("\n".join(lines + [".hook-izi.json"]) + "\n")
    mark(gi.relative_to(root).as_posix(), present, not present and write)

    # 3. hook configs
    for harness, rel in CONFIG_FILES.items():
        path = root / rel
        data = load_json(path)
        state = hook_state(harness, data)
        if state != "ok" and write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(set_hook(harness, data), indent=2, ensure_ascii=False) + "\n")
        if state == "ok":
            receipt["ok"].append(rel)
        elif write:
            receipt["created"].append(rel + (" (refreshed to the global script)" if state == "old" else ""))
        else:
            receipt["missing"].append(rel + (" (points at an old copy)" if state == "old" else ""))

    # 4. AGENTS.md block (managed: the text between the markers is refreshed when it changes)
    agents = root / "AGENTS.md"
    text = agents.read_text() if agents.is_file() else ""
    start, end = f"<!-- {MARK}:start -->", f"<!-- {MARK}:end -->"
    block = f"{start}\n" + AGENTS_BLOCKS[lang].format(dir=(wiki / STATUS_DIR).relative_to(root).as_posix()) + end
    m = re.search(re.escape(start) + r".*?" + re.escape(end), text, re.S)
    if m and m.group(0) == block:
        receipt["ok"].append("AGENTS.md")
    elif m:
        if write:
            agents.write_text(text[: m.start()] + block + text[m.end():])
            receipt["created"].append("AGENTS.md (block refreshed)")
        else:
            receipt["missing"].append("AGENTS.md (block outdated)")
    else:
        if write:
            sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
            agents.write_text(f"{text}{sep}{block}\n")
        mark("AGENTS.md", False, write)

    # 5. Claude Code reads AGENTS.md only through CLAUDE.md (symlink, @AGENTS.md) or when no CLAUDE.md exists
    claude_md = root / "CLAUDE.md"
    if claude_md.exists() and not claude_md.is_symlink() and "@AGENTS.md" not in claude_md.read_text():
        receipt["notes"].append("CLAUDE.md exists but does not import AGENTS.md: add a line `@AGENTS.md` so Claude Code sees the block.")
    if not top:
        receipt["notes"].append("no git repo: every session uses son-durum/main.md; parallel worktrees need git")
    if (root / ".agents/skills/llm-wiki-keeper").is_dir():
        receipt["notes"].append("a project-local copy .agents/skills/llm-wiki-keeper still exists; the global skill replaces it, delete it")
    if not Path(GLOBAL_SCRIPT.strip('"').replace("$HOME", str(Path.home()))).is_file():
        receipt["notes"].append("the global skill is not installed at ~/.agents/skills/llm-wiki-keeper: the hooks do nothing until it is")
    receipt["notes"].append("Codex runs project hooks only in a trusted project and after a one-time review in /hooks (again whenever the hook changes).")
    receipt["notes"].append("Claude Code runs project hooks only after the folder's workspace-trust prompt is accepted.")
    print(json.dumps(receipt, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
