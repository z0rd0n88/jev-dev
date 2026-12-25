#!/usr/bin/env python3
"""Report whether each Jev feature is wired in each host (Claude, Codex, agy) at project or user scope.

Read-only: never edits a config and never trusts a Codex hook on the user's behalf.
Exit 1 when any cell is `missing` or `script not found`; the Codex-only cells (`untrusted`, `modified`,
`disabled`, `unverified`) alone keep exit 0.
"""

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import tomllib

HOSTS = ["claude", "codex", "agy"]
FEATURES = [
    "hyper-jev skill",
    "ask-jev skill",
    "bash gate",
    "write gate",
    "compaction advisor",
    "ask_jev_files CLI",
    "bash output pruner",
    "workflow router hook",
    "skill router hook",
]
CLAUDE_WRITE = ["Write", "Edit", "NotebookEdit"]
AGY_WRITE = ["write_to_file", "replace_file_content", "multi_replace_file_content"]
CODEX_SECONDS = 20


def load(path, parser):
    """Parsed config or None when the file is absent, unreadable, or malformed."""
    try:
        with open(path, "rb") as f:
            return parser(f)
    except Exception:
        return None


def hook_entries(data, event):
    """(group_index, hook_index, matcher, normalized command) for every hook under `event`."""
    out = []
    groups = data.get("hooks", {}).get(event, []) if isinstance(data, dict) else []
    for i, group in enumerate(groups if isinstance(groups, list) else []):
        if not isinstance(group, dict):
            continue
        hooks = group.get("hooks", [])
        for j, hook in enumerate(hooks if isinstance(hooks, list) else []):
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str):
                out.append(
                    (i, j, str(group.get("matcher", "")), re.sub(r"[\"']", "", command))
                )
    return out


def agy_entries(data, event):
    """Same tuples across every named hook in an agy hooks.json (a map of name -> events)."""
    out = []
    for named in data.values() if isinstance(data, dict) else []:
        out += hook_entries({"hooks": named}, event) if isinstance(named, dict) else []
    return out


def find(entries, matcher_ok, needle):
    """Entries whose matcher passes `matcher_ok` and whose command contains `needle`."""
    return [e for e in entries if matcher_ok(e[2]) and needle in e[3]]


def all_in(names):
    return lambda matcher: all(n in matcher for n in names)


def skill_cells(dirs, name, linked):
    """One cell per host: `dirs` maps host -> skills dir; user scope also requires the entry to be a symlink."""

    def cell(d):
        entry = d / name
        return "ok" if (entry / "SKILL.md").is_file() and (entry.is_symlink() or not linked) else "missing"

    return {h: cell(dirs[h]) for h in HOSTS}


def hook_cell(found, home):
    """`ok` only when every script of every matching hook exists. Reads absolute, `~` and `$HOME` paths; one with a
    space in it or under another variable (`$r`, `${CLAUDE_PROJECT_DIR}`) is not checked."""
    if not found:
        return "missing"
    paths = [
        p
        for e in found
        for p in re.findall(r"(?<![^\s(])(?:~|\$HOME|\$\{HOME\})?/[^\s;|&()<>]+\.(?:py|sh)(?=[\s;|&()<>]|$)", e[3])
    ]
    scripts = [Path(re.sub(r"^(~|\$HOME|\$\{HOME\})(?=/)", lambda _: str(home), p)) for p in paths]
    return "ok" if all(p.is_file() for p in scripts) else "script not found"


def codex_trust(home, cwd):
    """Hook key -> Codex's own trustStatus, which compares the hook's hash, or `disabled` when the user switched
    the hook off; None when codex cannot be asked."""
    messages = [
        {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "check_install", "version": "0"}}},
        {"method": "initialized"},
        {"id": 2, "method": "hooks/list", "params": {"cwds": [str(cwd)]}},
    ]
    try:
        with subprocess.Popen(
            ["codex", "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env={**os.environ, "CODEX_HOME": str(home / ".codex")},
            start_new_session=True,
        ) as p:
            # The whole group: `codex` may be a wrapper, and its child would keep stdout open.
            stop = lambda: os.killpg(p.pid, signal.SIGKILL)
            timer = threading.Timer(CODEX_SECONDS, stop)
            timer.start()
            try:
                # stdin stays open until the reply arrives: the server drops pending requests at EOF.
                p.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
                p.stdin.flush()
                reply = next(r for r in map(json.loads, p.stdout) if r.get("id") == 2)
            finally:
                timer.cancel()
                stop()
        return {
            h["key"]: h["trustStatus"] if h["enabled"] else "disabled"
            for e in reply["result"]["data"]
            for h in e["hooks"]
        }
    except Exception:
        return None


def codex_cell(found, home, state, trust, config, event):
    """`ok` only when Codex will run every matching hook; otherwise the first problem."""
    cell = hook_cell(found, home)
    if cell != "ok":
        return cell
    for i, j, *_ in found:
        key = f"{config}:{event}:{i}:{j}"
        if key not in state:
            return "untrusted"
        if trust is None:
            return "unverified"
        status = trust.get(key, "untrusted")
        if status != "trusted":
            return status
    return "ok"


def cli_cell(root):
    cli = root / "ask_jev_files.py"
    if not cli.is_file():
        return "missing"
    try:
        ok = (
            subprocess.run(
                [sys.executable, str(cli), "--help"], capture_output=True, timeout=20
            ).returncode
            == 0
        )
    except Exception:
        ok = False
    return "ok" if ok else "missing"


def pruner_cell(settings, home):
    """A CLAUDE_CODE_PLUGIN_DIRS entry that holds jev-pruner, `~` allowed. Claude reads that var from user settings only."""
    env = settings.get("env") if isinstance(settings, dict) else None
    dirs = env.get("CLAUDE_CODE_PLUGIN_DIRS") if isinstance(env, dict) else None
    entries = dirs.split(os.pathsep) if isinstance(dirs, str) else []
    manifests = [
        load(Path(re.sub(r"^~(?=/)", str(home), d)) / ".claude-plugin/plugin.json", json.load)
        for d in entries
    ]
    found = any(isinstance(m, dict) and m.get("name") == "jev-pruner" for m in manifests)
    return "ok" if found else "missing"


def check(root, home, scope):
    """feature -> host -> cell. Project scope reads the configs under `root`; user scope reads those under `home`.
    Codex trust is read from `home` either way; `root` is also where the ask_jev_files CLI lives."""
    root, home = Path(root), Path(home)
    if scope == "user":
        claude = load(home / ".claude/settings.json", json.load) or {}
        codex_path = home / ".codex/hooks.json"
        codex = load(codex_path, json.load) or {}
        agy = load(home / ".gemini/config/hooks.json", json.load) or {}
        skill_dirs = {
            "claude": home / ".claude/skills",
            "codex": home / ".agents/skills",
            "agy": home / ".gemini/antigravity-cli/skills",
        }
    else:
        claude = load(root / ".claude/settings.json", json.load) or {}
        codex_path = root / ".codex/config.toml"
        codex = load(codex_path, tomllib.load) or {}
        agy = load(root / ".agents/hooks.json", json.load) or {}
        skill_dirs = {
            "claude": root / ".claude/skills",
            "codex": root / ".agents/skills",
            "agy": root / ".agents/skills",
        }
    user = load(home / ".codex/config.toml", tomllib.load)
    state = user.get("hooks", {}).get("state", {}) if isinstance(user, dict) else {}
    state = state if isinstance(state, dict) else {}
    trust = codex_trust(home.absolute(), root.absolute()) if state else None
    cfg = str(codex_path.absolute())

    pre = lambda d: hook_entries(d, "PreToolUse")
    ok = lambda found: hook_cell(found, home)
    cli = cli_cell(root)
    table = {
        "hyper-jev skill": skill_cells(skill_dirs, "hyper-jev", scope == "user"),
        "ask-jev skill": skill_cells(skill_dirs, "ask-jev", scope == "user"),
        "bash gate": {
            "claude": ok(find(pre(claude), lambda m: m == "Bash", "scope_sentinel.py")),
            "codex": codex_cell(
                find(pre(codex), lambda m: m == "Bash", "scope_sentinel.py"),
                home,
                state,
                trust,
                cfg,
                "pre_tool_use",
            ),
            "agy": ok(
                find(
                    agy_entries(agy, "PreToolUse"),
                    lambda m: "run_command" in m,
                    "scope_sentinel.py hook agy",
                )
            ),
        },
        "write gate": {
            "claude": ok(find(pre(claude), all_in(CLAUDE_WRITE), "scope_sentinel.py")),
            "codex": codex_cell(
                find(pre(codex), lambda m: m == "apply_patch", "scope_sentinel.py"),
                home,
                state,
                trust,
                cfg,
                "pre_tool_use",
            ),
            "agy": ok(
                find(
                    agy_entries(agy, "PreToolUse"),
                    all_in(AGY_WRITE),
                    "scope_sentinel.py hook agy",
                )
            ),
        },
        "compaction advisor": {
            "claude": ok(
                find(
                    hook_entries(claude, "Stop"),
                    lambda m: True,
                    "compact_advisor.py hook claude",
                )
            ),
            "codex": codex_cell(
                find(
                    hook_entries(codex, "Stop"),
                    lambda m: True,
                    "compact_advisor.py hook codex",
                ),
                home,
                state,
                trust,
                cfg,
                "stop",
            ),
            "agy": "n/a (unavailable)",
        },
        "ask_jev_files CLI": {h: cli for h in HOSTS},
        "bash output pruner": {
            "claude": pruner_cell(claude, home) if scope == "user" else "n/a (user scope only)",
            "codex": "n/a (unavailable)",
            "agy": "n/a (unavailable)",
        },
        # The hook comes from my-skills' workflow-router skill, not this repo, so only user scope is read.
        "workflow router hook": {
            "claude": ok(
                find(
                    hook_entries(claude, "UserPromptSubmit"),
                    lambda m: True,
                    "workflow-router/hooks/jev_route.py hook",
                )
            )
            if scope == "user"
            else "n/a (user scope only)",
            "codex": "n/a (unavailable)",
            "agy": "n/a (unavailable)",
        },
        # Added to ~/.claude/settings.json by hand, so a lost line would otherwise go unnoticed.
        "skill router hook": {
            "claude": ok(
                find(
                    hook_entries(claude, "UserPromptSubmit"),
                    lambda m: True,
                    "/skill_router.py",
                )
            )
            if scope == "user"
            else "n/a (user scope only)",
            "codex": "n/a (not checked)",
            "agy": "n/a (not checked)",
        },
    }
    return table


def render(table):
    lines = ["| Feature | " + " | ".join(HOSTS) + " |", "|---|" + "---|" * len(HOSTS)]
    lines += [
        f"| {f} | " + " | ".join(table[f][h] for h in HOSTS) + " |" for f in FEATURES
    ]
    return "\n".join(lines)


def main(argv=None):
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Report Jev feature wiring per host.")
    ap.add_argument("--scope", choices=["project", "user"], default="project")
    ap.add_argument("--root", default=str(here))
    ap.add_argument("--home", default=str(Path.home()))
    args = ap.parse_args(argv)
    table = check(Path(args.root), Path(args.home), args.scope)
    if args.scope == "user":
        git = lambda *a: subprocess.run(
            ["git", "-C", args.root, "rev-parse", *a], capture_output=True, text=True
        ).stdout.strip()
        print(f"jevdev checkout: {git('--abbrev-ref', 'HEAD') or '?'} @ {git('--short', 'HEAD') or '?'}")
    print(render(table))
    return (
        1
        if any(c in ("missing", "script not found") for row in table.values() for c in row.values())
        else 0
    )


if __name__ == "__main__":
    sys.exit(main())
