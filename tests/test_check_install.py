"""Phase 7 checks: install-check table cells and exit codes on tmp copies of the configs."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import check_install  # noqa: E402
from test_install_user import JEVDEV  # noqa: E402  (checkout copy with bin/ stubs; see there)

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
ROUTER = "workflow router hook"
SKILL_ROUTER = "skill router hook"
PRUNER_LIKE = ["bash output pruner", ROUTER, SKILL_ROUTER]  # Claude user scope only
HOOK_KEYS = ["pre_tool_use:0:0", "pre_tool_use:1:0", "stop:0:0"]
# Stands in for `codex app-server`, so no test runs a real codex: the hash "sha256:abc" is the trusted one,
# any other reads as changed. Like the real server it stays up after replying, until stdin closes.
CODEX_STUB = f"""#!{sys.executable}
import json, os, sys, tomllib
for line in sys.stdin:
    if json.loads(line).get("id") == 2:
        with open(os.environ["CODEX_HOME"] + "/config.toml", "rb") as f:
            state = tomllib.load(f)["hooks"]["state"]
        hooks = [
            {{
                "key": k,
                "trustStatus": "trusted" if v["trusted_hash"] == "sha256:abc" else "modified",
                "enabled": v.get("enabled", True),
            }}
            for k, v in state.items()
        ]
        print(json.dumps({{"method": "configWarning", "params": {{}}}}))
        print(json.dumps({{"id": 2, "result": {{"data": [{{"hooks": hooks}}]}}}}), flush=True)
"""
STUB_DIR = JEVDEV.parent / "codex-stub"
STUB_DIR.mkdir()
(STUB_DIR / "codex").write_text(CODEX_STUB)
(STUB_DIR / "codex").chmod(0o755)
os.environ["PATH"] = f"{STUB_DIR}{os.pathsep}{os.environ['PATH']}"


def make_root(tmp):
    """Copy the three configs, the skill files, and the CLI into tmp; skills stay relative symlinks."""
    root = Path(tmp) / "repo"
    for rel in [
        ".claude/settings.json",
        ".codex/config.toml",
        ".agents/hooks.json",
        ".agents/skills/hyper-jev/SKILL.md",
        ".agents/skills/ask-jev/SKILL.md",
        "ask_jev_files.py",
        "scope_sentinel.py",
        "jev_patterns.py",
        "redaction.py",
    ]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, root / rel)
    (root / ".claude/skills").mkdir(parents=True)
    for name in ["hyper-jev", "ask-jev"]:
        (root / ".claude/skills" / name).symlink_to(f"../../.agents/skills/{name}")
    return root


def make_home(tmp, root, keys=HOOK_KEYS):
    home = Path(tmp) / "home"
    (home / ".codex").mkdir(parents=True)
    body = "[hooks.state]\n"
    for k in keys:
        body += f'\n[hooks.state."{root}/.codex/config.toml:{k}"]\ntrusted_hash = "sha256:abc"\n'
    (home / ".codex/config.toml").write_text(body)
    return home


def run_cli(root, home):
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "check_install.py"),
            "--root",
            str(root),
            "--home",
            str(home),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )


def check_all_ok():
    """AC-7.1: wired and trusted tree reads ok except the agy compaction advisor and the pruner (n/a); exit 0."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root)
        table = check_install.check(root, home, "project")
        assert list(table) == FEATURES, list(table)
        for feature, cells in table.items():
            assert list(cells) == ["claude", "codex", "agy"], cells
            for host, cell in cells.items():
                want = "ok"
                if feature == SKILL_ROUTER and host != "claude":
                    want = "n/a (not checked)"
                elif (feature, host) == ("compaction advisor", "agy") or (
                    feature in PRUNER_LIKE and host != "claude"
                ):
                    want = "n/a (unavailable)"
                elif feature in PRUNER_LIKE:
                    want = "n/a (user scope only)"
                assert cell == want, (feature, host, cell)
        r = run_cli(root, home)
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "| bash gate |" in r.stdout and "ok (unavailable here)" not in r.stdout, (
            r.stdout
        )


def check_missing_stop():
    """AC-7.2: Codex config without the Stop hook -> codex/compaction missing, exit 1."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root)
        cfg = root / ".codex/config.toml"
        text = cfg.read_text()
        cfg.write_text(text[: text.index("[[hooks.Stop]]")])
        table = check_install.check(root, home, "project")
        assert table["compaction advisor"]["codex"] == "missing", table
        assert table["bash gate"]["codex"] == "ok", table
        assert run_cli(root, home).returncode == 1


def check_agy_array():
    """AC-7.3: hooks.json as a top-level array -> agy hook cells missing, no traceback, exit 1."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root)
        (root / ".agents/hooks.json").write_text("[]")
        table = check_install.check(root, home, "project")
        assert table["bash gate"]["agy"] == "missing", table
        assert table["write gate"]["agy"] == "missing", table
        r = run_cli(root, home)
        assert r.returncode == 1 and "Traceback" not in r.stderr, (r.stdout, r.stderr)


def check_untrusted():
    """AC-7.4: no hooks.state entries -> codex hook cells untrusted, exit stays 0."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root, keys=[])
        table = check_install.check(root, home, "project")
        for feature in ["bash gate", "write gate", "compaction advisor"]:
            assert table[feature]["codex"] == "untrusted", (feature, table[feature])
        assert run_cli(root, home).returncode == 0
        # A missing user config reads the same way.
        (home / ".codex/config.toml").unlink()
        assert (
            check_install.check(root, home, "project")["bash gate"]["codex"]
            == "untrusted"
        )


def check_skills():
    """Dangling skill symlink reads missing without raising; a skill dir without SKILL.md too."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root)
        shutil.rmtree(root / ".agents/skills/hyper-jev")
        table = check_install.check(root, home, "project")
        assert table["hyper-jev skill"] == {
            "claude": "missing",
            "codex": "missing",
            "agy": "missing",
        }, table
        assert table["ask-jev skill"]["claude"] == "ok"


def check_malformed():
    """Malformed TOML/JSON and a missing CLI give missing cells, never a traceback."""
    with tempfile.TemporaryDirectory() as tmp:
        root = make_root(tmp)
        home = make_home(tmp, root)
        (root / ".codex/config.toml").write_text("not [valid toml")
        (root / ".claude/settings.json").write_text("{nope")
        (root / "ask_jev_files.py").unlink()
        table = check_install.check(root, home, "project")
        assert (
            table["bash gate"]["codex"] == "missing"
            and table["bash gate"]["claude"] == "missing"
        ), table
        assert table["ask_jev_files CLI"] == {
            "claude": "missing",
            "codex": "missing",
            "agy": "missing",
        }, table
        r = run_cli(root, home)
        assert r.returncode == 1 and "Traceback" not in r.stderr


def run_user(home):
    return subprocess.run(
        [sys.executable, str(ROOT / "check_install.py"), "--scope", "user", "--home", str(home)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def user_home(tmp, trusted=False):
    """A tmp home populated by install_user.py; optionally with Codex trust for its three hooks."""
    import install_user

    home = Path(tmp) / "home"
    result = install_user.install(home, JEVDEV)
    if trusted:
        body = "[hooks.state]\n"
        for k in HOOK_KEYS:
            body += f'\n[hooks.state."{home}/.codex/hooks.json:{k}"]\ntrusted_hash = "sha256:abc"\n'
        (home / ".codex/config.toml").write_text(body)
    return home, result["claude_snippet"]


def apply_claude_snippet(home, snippet):
    """What the ClaudeConfig PR does: merge the printed hooks into settings.json and add the two symlinks."""
    hooks = json.loads(snippet[snippet.index("{") : snippet.rindex("}") + 1])
    (home / ".claude").mkdir(exist_ok=True)
    (home / ".claude/settings.json").write_text(json.dumps(hooks))
    (home / ".claude/skills").mkdir()
    for name in ["hyper-jev", "ask-jev"]:
        (home / ".claude/skills" / name).symlink_to(JEVDEV / ".agents/skills" / name)


ROUTER_SCRIPT = "Projects/my-skills/skills/workflow-router/hooks/jev_route.py"
ROUTER_CMD = f"python3 ~/{ROUTER_SCRIPT} hook"
SKILL_ROUTER_CMD = (
    f"bash -c 'exec bash {JEVDEV}/with_jev_key.sh python3 {JEVDEV}/skill_router.py "
    "--host claude --roster library hook' || true"
)


def add_router_hook(home, *commands):
    """Set the tmp home's Claude UserPromptSubmit hooks to `commands`; the workflow router's script exists there."""
    script = home / ROUTER_SCRIPT
    script.parent.mkdir(parents=True, exist_ok=True)
    script.touch()
    path = home / ".claude/settings.json"
    settings = json.loads(path.read_text())
    settings.setdefault("hooks", {})["UserPromptSubmit"] = [
        {"hooks": [{"type": "command", "command": c}]} for c in commands
    ]
    path.write_text(json.dumps(settings))


def check_workflow_router_hook():
    """The row reads ok only for a UserPromptSubmit hook that runs workflow-router's jev_route.py hook."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp)
        apply_claude_snippet(home, snippet)
        cell = lambda: check_install.check(JEVDEV, home, "user")[ROUTER]["claude"]
        assert cell() == "missing"
        add_router_hook(home, "python3 ~/Projects/other/jev_route.py hook")
        assert cell() == "missing"
        add_router_hook(home, "python3 ~/Projects/my-skills/skills/workflow-router/hooks/jev_route.py ask 'x'")
        assert cell() == "missing"
        add_router_hook(home, ROUTER_CMD)
        assert cell() == "ok"
        (home / ROUTER_SCRIPT).unlink()
        assert cell() == "script not found"


def check_skill_router_hook():
    """The row reads ok only for a UserPromptSubmit hook that runs this repo's skill_router.py."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp)
        apply_claude_snippet(home, snippet)
        cell = lambda: check_install.check(JEVDEV, home, "user")[SKILL_ROUTER]["claude"]
        assert cell() == "missing"
        add_router_hook(home, ROUTER_CMD)
        assert cell() == "missing"
        add_router_hook(home, SKILL_ROUTER_CMD)
        assert cell() == "ok"
        add_router_hook(home, SKILL_ROUTER_CMD.replace(str(JEVDEV), f"{tmp}/gone"))
        assert cell() == "script not found"


def check_script_not_found():
    """2026-12-21: hooks that ran scripts under a deleted checkout read ok on every host."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp, trusted=True)
        apply_claude_snippet(home, snippet)
        add_router_hook(home, ROUTER_CMD, SKILL_ROUTER_CMD)
        assert run_user(home).returncode == 0
        configs = [
            home / rel
            for rel in (".claude/settings.json", ".codex/hooks.json", ".gemini/config/hooks.json")
        ]
        wired = {p: p.read_text() for p in configs}
        gates = ["bash gate", "write gate", "compaction advisor"]
        # The whole checkout gone, then only the wrapper script every command starts with.
        for old, new in (
            (str(JEVDEV), f"{tmp}/gone"),
            (f"{JEVDEV}/with_jev_key.sh", "$HOME/gone/with_jev_key.sh"),
        ):
            for p, text in wired.items():
                p.write_text(text.replace(old, new))
            table = check_install.check(JEVDEV, home, "user")
            for feature in gates:
                for host in ["claude", "codex", "agy"]:
                    want = "script not found"
                    if (feature, host) == ("compaction advisor", "agy"):
                        want = "n/a (unavailable)"
                    assert table[feature][host] == want, (new, feature, host, table[feature])
        for p, text in wired.items():
            p.write_text(text)
        # Codex alone is enough for exit 1.
        codex = home / ".codex/hooks.json"
        codex.write_text(codex.read_text().replace(str(JEVDEV), f"{tmp}/gone"))
        r = run_user(home)
        assert r.returncode == 1 and "| script not found |" in r.stdout, (r.stdout, r.stderr)


def check_every_match_counts():
    """One live hook must not hide a second one that is dead, or that Codex will not run."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp, trusted=True)
        apply_claude_snippet(home, snippet)
        for rel in (".claude/settings.json", ".codex/hooks.json"):
            path = home / rel
            data = json.loads(path.read_text())
            live = data["hooks"]["PreToolUse"][0]
            data["hooks"]["PreToolUse"].append(json.loads(json.dumps(live).replace(str(JEVDEV), f"{tmp}/gone")))
            path.write_text(json.dumps(data))
        gate = lambda: check_install.check(JEVDEV, home, "user")["bash gate"]
        assert gate()["claude"] == gate()["codex"] == "script not found", gate()
        path = home / ".codex/hooks.json"
        path.write_text(path.read_text().replace(f"{tmp}/gone", str(JEVDEV)))
        cfg = home / ".codex/config.toml"
        cfg.write_text(cfg.read_text() + f'\n[hooks.state."{path}:pre_tool_use:2:0"]\ntrusted_hash = "sha256:old"\n')
        assert gate()["codex"] == "modified", gate()


def check_script_paths():
    """Which script paths in a command are found, whatever shell syntax follows them."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "live.py").touch()
        cell = lambda command: check_install.hook_cell([(0, 0, "", command)], home)
        shapes = ("python3 {}", "python3 {}||true", "python3 {}&", "python3 {}>/dev/null", "(python3 {})", "echo $({})")
        for shape in shapes:
            for base in (tmp, "~", "$HOME", "${HOME}"):
                assert cell(shape.format(f"{base}/live.py")) == "ok", (shape, base)
                assert cell(shape.format(f"{base}/gone.py")) == "script not found", (shape, base)


def check_codex_modified():
    """2026-12-21: a changed hook keeps its trust key, but Codex marks it modified and does not run it."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp, trusted=True)
        apply_claude_snippet(home, snippet)
        add_router_hook(home, ROUTER_CMD, SKILL_ROUTER_CMD)
        cfg = home / ".codex/config.toml"
        cfg.write_text(cfg.read_text().replace("sha256:abc", "sha256:old", 1))
        codex = lambda: {
            f: check_install.check(JEVDEV, home, "user")[f]["codex"]
            for f in ("bash gate", "write gate", "compaction advisor")
        }
        want = {"bash gate": "modified", "write gate": "ok", "compaction advisor": "ok"}
        assert codex() == want, codex()
        r = run_user(home)
        assert r.returncode == 0, (r.stdout, r.stderr)  # like untrusted: only the user can trust it


def check_codex_disabled():
    """A trusted hook the user switched off in Codex does not run, so it must not read ok."""
    with tempfile.TemporaryDirectory() as tmp:
        home, _ = user_home(tmp, trusted=True)
        cfg = home / ".codex/config.toml"
        cfg.write_text(cfg.read_text().replace('"sha256:abc"\n', '"sha256:abc"\nenabled = false\n', 1))
        table = check_install.check(JEVDEV, home, "user")
        assert table["bash gate"]["codex"] == "disabled", table["bash gate"]
        assert table["write gate"]["codex"] == "ok", table["write gate"]


def check_codex_cannot_be_asked():
    """No codex on PATH, or one that dies or talks nonsense: a trust entry reads unverified, never ok."""
    with tempfile.TemporaryDirectory() as tmp:
        home, _ = user_home(tmp, trusted=True)
        path = os.environ["PATH"]
        bad = Path(tmp) / "bin"
        bad.mkdir()
        try:
            os.environ["PATH"] = str(bad)
            for stub in (None, "exit 1", "echo not json", 'echo \'{"id": 2, "error": {"code": -1}}\''):
                if stub:
                    (bad / "codex").write_text(f"#!/bin/sh\n{stub}\n")
                    (bad / "codex").chmod(0o755)
                cell = check_install.check(JEVDEV, home, "user")["bash gate"]["codex"]
                assert cell == "unverified", (stub, cell)
            # A wrapper script whose child keeps stdout open must not outlive the time limit.
            (bad / "codex").write_text("#!/bin/sh\n/bin/sleep 20\necho done\n")
            limit, check_install.CODEX_SECONDS = check_install.CODEX_SECONDS, 0.5
            start = time.monotonic()
            cell = check_install.check(JEVDEV, home, "user")["bash gate"]["codex"]
            assert cell == "unverified" and time.monotonic() - start < 10, cell
            check_install.CODEX_SECONDS = limit
        finally:
            os.environ["PATH"] = path


def check_user_scope():
    """AC-8.4: before the Claude snippet every claude wiring cell is missing; after it, all ok; exit 1 then 0."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp)
        table = check_install.check(JEVDEV, home, "user")
        assert list(table) == FEATURES, list(table)
        for feature in [
            "hyper-jev skill",
            "ask-jev skill",
            "bash gate",
            "write gate",
            "compaction advisor",
            "bash output pruner",
            ROUTER,
            SKILL_ROUTER,
        ]:
            assert table[feature]["claude"] == "missing", (feature, table[feature])
        assert table["bash output pruner"]["codex"] == "n/a (unavailable)", table
        assert table[ROUTER]["codex"] == table[ROUTER]["agy"] == "n/a (unavailable)", table
        for feature in ["hyper-jev skill", "ask-jev skill"]:
            assert table[feature]["codex"] == table[feature]["agy"] == "ok", table[feature]
        for feature in ["bash gate", "write gate", "compaction advisor"]:
            assert table[feature]["codex"] == "untrusted", (feature, table[feature])
        assert table["bash gate"]["agy"] == table["write gate"]["agy"] == "ok", table
        assert table["compaction advisor"]["agy"] == "n/a (unavailable)", table
        r = run_user(home)
        assert r.returncode == 1 and r.stdout.startswith("jevdev checkout: "), (r.stdout, r.stderr)

        apply_claude_snippet(home, snippet)
        table = check_install.check(JEVDEV, home, "user")
        # The snippet is install_user's; both router hooks are added by hand, so they stay missing here.
        routers = [ROUTER, SKILL_ROUTER]
        assert all(row["claude"] == "ok" for f, row in table.items() if f not in routers), table
        assert all(table[f]["claude"] == "missing" for f in routers), table
        add_router_hook(home, ROUTER_CMD, SKILL_ROUTER_CMD)
        table = check_install.check(JEVDEV, home, "user")
        assert all(table[f]["claude"] == "ok" for f in routers), table
        r = run_user(home)
        assert r.returncode == 0, (r.stdout, r.stderr)  # untrusted alone keeps exit 0


def check_pruner_dir_must_hold_the_plugin():
    """The env var alone is not enough: a listed folder without the plugin reads missing."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp)
        apply_claude_snippet(home, snippet)
        settings = json.loads((home / ".claude/settings.json").read_text())
        assert settings["env"]["CLAUDE_CODE_PLUGIN_DIRS"] == f"{JEVDEV}/pruner", settings["env"]
        settings["env"]["CLAUDE_CODE_PLUGIN_DIRS"] = f"{tmp}/nope/pruner"
        (home / ".claude/settings.json").write_text(json.dumps(settings))
        assert check_install.check(JEVDEV, home, "user")["bash output pruner"]["claude"] == "missing"


def check_pruner_dir_accepts_tilde_and_needs_this_plugin():
    """Claude expands `~` in the var, and only the jev-pruner manifest counts, whatever the folder's name."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp)
        apply_claude_snippet(home, snippet)
        settings = json.loads((home / ".claude/settings.json").read_text())
        for name, plugin, want in (("pinned", "jev-pruner", "ok"), ("pruner", "other", "missing")):
            manifest = home / name / ".claude-plugin/plugin.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"name": plugin}))
            settings["env"]["CLAUDE_CODE_PLUGIN_DIRS"] = f"~/{name}"
            (home / ".claude/settings.json").write_text(json.dumps(settings))
            cell = check_install.check(JEVDEV, home, "user")["bash output pruner"]["claude"]
            assert cell == want, (name, cell)


def check_user_scope_trusted():
    """Codex trust is keyed on ~/.codex/hooks.json, not the project config path."""
    with tempfile.TemporaryDirectory() as tmp:
        home, snippet = user_home(tmp, trusted=True)
        apply_claude_snippet(home, snippet)
        table = check_install.check(JEVDEV, home, "user")
        want = {"bash gate": "ok", "write gate": "ok", "compaction advisor": "ok"}
        assert {f: table[f]["codex"] for f in want} == want, table
        (home / ".codex/hooks.json").write_text("{nope")
        table = check_install.check(JEVDEV, home, "user")
        assert table["bash gate"]["codex"] == "missing", table
        (home / ".gemini/config/hooks.json").write_text("[]")
        r = run_user(home)
        assert r.returncode == 1 and "Traceback" not in r.stderr, (r.stdout, r.stderr)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("check_") and callable(fn):
            fn()
            print("ok", name)
    print("all check_install tests passed")
