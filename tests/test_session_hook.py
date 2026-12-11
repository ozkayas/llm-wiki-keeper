"""Tests for the session-status hook: install_session_hook.py, session_start.py, lint L17-L19.

Run from the repo root:  uv run --with pytest --with pyyaml pytest tests/
Each test builds a throwaway git project in tmp_path with a minimal wiki-demo/.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / ".agents/skills/llm-wiki-keeper/scripts"
INSTALL = SCRIPTS / "install_session_hook.py"
HOOK = SCRIPTS / "session_start.py"
LINT = SCRIPTS / "lint.py"
CLEAN = Path(__file__).resolve().parent / "fixtures" / "wiki-lint-clean"


def run(*args, cwd=None, env=None, stdin=""):
    return subprocess.run(args, cwd=cwd, env=env, input=stdin, capture_output=True, text=True)


def git(cwd, *args):
    out = run("git", "-c", "user.email=t@t", "-c", "user.name=t", *args, cwd=cwd)
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.fixture
def project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    shutil.copytree(CLEAN, proj / "wiki-demo")
    (proj / "wiki-demo" / "config.yml").write_text("language: tr\ntags: optional\nstale_after_days: 60\n")
    (proj / "AGENTS.md").write_text("# Proj\n")
    git(proj, "init", "-q", "-b", "main")
    git(proj, "add", "-A")
    git(proj, "commit", "-q", "-m", "init")
    return proj


def install(proj: Path, *extra: str) -> tuple[int, dict]:
    out = run(sys.executable, str(INSTALL), "--wiki-dir", str(proj / "wiki-demo"), *extra)
    return out.returncode, json.loads(out.stdout)


def hook(proj: Path, harness: str, cwd: Path | None = None) -> str:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if harness == "claude":
        env["CLAUDE_PROJECT_DIR"] = str(cwd or proj)
    event = json.dumps({"cwd": str(cwd or proj)})
    out = run(sys.executable, str(HOOK), "--harness", harness, cwd=cwd or proj, env=env, stdin=event)
    assert out.returncode == 0
    if not out.stdout.strip():
        return ""
    data = json.loads(out.stdout)
    if harness == "antigravity":
        return data["injectSteps"][0]["systemMessage"]["systemMessage"]
    return data["hookSpecificOutput"]["additionalContext"]


def lint_ids(proj: Path) -> list[tuple[str, str, str]]:
    out = run(sys.executable, str(LINT), "--wiki-dir", str(proj / "wiki-demo"), "--json-only")
    return [(f["id"], f["severity"], f["message"]) for f in json.loads(out.stdout)["findings"] if f["id"] in ("L17", "L18", "L19")]


def test_install_creates_everything_and_is_idempotent(project: Path):
    code, r = install(project)
    assert code == 0 and r["branch"] == "main"
    assert (project / "wiki-demo/son-durum/main.md").is_file()
    for rel in (".claude/settings.json", ".codex/hooks.json", ".agents/hooks.json"):
        assert "llm-wiki-keeper/scripts/session_start.py" in (project / rel).read_text()
        assert "$HOME/.agents/skills/" in (project / rel).read_text()
    assert "llm-wiki-keeper:son-durum:start" in (project / "AGENTS.md").read_text()
    assert ".hook-izi.json" in (project / "wiki-demo/.gitignore").read_text()
    code, r = install(project)
    assert r["created"] == [] and r["missing"] == []


def test_check_mode_writes_nothing(project: Path):
    code, r = install(project, "--check")
    assert code == 0 and r["created"] == [] and len(r["missing"]) == 6
    assert not (project / "wiki-demo/son-durum").exists()


def test_refuses_nested_git(tmp_path: Path):
    proj = tmp_path / "p"
    shutil.copytree(CLEAN, proj / "wiki-demo")
    (proj / "app").mkdir()
    git(proj / "app", "init", "-q")
    code, r = install(proj)
    assert code == 2 and r["mode"] == "refused" and "app" in r["problem"]


def test_old_project_local_command_is_refreshed(project: Path):
    old = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "keep-me"}]},
                                      {"hooks": [{"type": "command", "command":
                                                  'python3 "$CLAUDE_PROJECT_DIR/.agents/skills/llm-wiki-keeper/scripts/session_start.py" --harness claude'}]}]}}
    (project / ".claude").mkdir()
    (project / ".claude/settings.json").write_text(json.dumps(old))
    code, r = install(project)
    assert any("refreshed" in c for c in r["created"])
    cmds = [h["command"] for g in json.loads((project / ".claude/settings.json").read_text())["hooks"]["SessionStart"] for h in g["hooks"]]
    assert "keep-me" in cmds and sum("session_start.py" in c for c in cmds) == 1
    assert all("CLAUDE_PROJECT_DIR" not in c for c in cmds)


def test_legacy_single_file_is_moved(project: Path):
    (project / "wiki-demo/son-durum.md").write_text("# Son durum\n\n- eski not\n")
    install(project)
    assert not (project / "wiki-demo/son-durum.md").exists()
    assert "eski not" in (project / "wiki-demo/son-durum/main.md").read_text()


@pytest.mark.parametrize("harness", ["claude", "codex", "antigravity"])
def test_hook_prints_branch_file_and_records_trace(project: Path, harness: str):
    install(project)
    (project / "wiki-demo/son-durum/main.md").write_text("# Son durum\n\n## Son yapılan\n\n- Harita bitti.\n")
    text = hook(project, harness, cwd=project / "wiki-demo")  # started in a subfolder
    assert "git dalı: main" in text and "Harita bitti." in text
    trace = json.loads((project / "wiki-demo/.hook-izi.json").read_text())
    assert harness in trace


def test_hook_shows_parallel_worktree(project: Path, tmp_path: Path):
    install(project)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "hook")
    wt = tmp_path / "proj-wt-1"
    git(project, "worktree", "add", "-q", str(wt), "-b", "feat/x")
    (wt / "wiki-demo/son-durum/feat-x.md").write_text("# Son durum\n\n- Paralel iş.\n")
    (project / "wiki-demo/son-durum/main.md").write_text("# Son durum\n\n- Ana iş.\n")
    main_text = hook(project, "codex")
    assert "feat/x (proj-wt-1): Paralel iş." in main_text
    wt_text = hook(wt, "codex")
    assert "git dalı: feat/x" in wt_text and "Paralel iş." in wt_text and "main (proj): Ana iş." in wt_text


def test_hook_is_silent_without_wiki(tmp_path: Path):
    (tmp_path / "empty").mkdir()
    assert hook(tmp_path / "empty", "codex") == ""


def test_lint_l17_l18_l19(project: Path):
    assert lint_ids(project) == [("L17", "info", "session status hook is not installed (optional)")]
    install(project)
    found = lint_ids(project)
    assert sorted(f[0] for f in found if f[1] == "warn") == ["L19", "L19", "L19"]
    hook(project, "claude")
    found = lint_ids(project)
    assert any(f[0] == "L19" and f[1] == "info" and f[2].startswith("claude") for f in found)
    (project / ".agents/hooks.json").write_text("{}")
    assert any(f[0] == "L18" and "antigravity" in f[2] for f in lint_ids(project))
    git(project, "branch", "gone")
    (project / "wiki-demo/son-durum/gone.md").write_text("x")
    assert not any("no longer exists" in f[2] for f in lint_ids(project))
    git(project, "branch", "-D", "gone")
    assert any("no longer exists" in f[2] for f in lint_ids(project))
