#!/usr/bin/env python3
"""Which prompts the hook routes, and what text it sends. No network. Run: python3 test_jev_route.py"""
import contextlib, importlib.util, io, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("jev_route", os.path.join(HERE, "jev_route.py"))
jev_route = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jev_route)

TASK = "Find why this test fails in utils.py"
REMINDER = "<system-reminder>\nHOSTTEXT\n</system-reminder>\n"
QUOTED = "Find why this test fails:\n> AssertionError in utils.py"
MENTIONS = ["Find why <system-reminder> is kept but </system-reminder> is not",
            "<system-reminder> is kept but </system-reminder> is not, find why",
            "Fix these tags:\n<system-reminder> is dropped\nand more typed text here"]

SKIPPED = [
    # Not typed by the user.
    '  <agent-message from="a1">\n' + TASK + "\n</agent-message>",
    "<task-notification>\n" + TASK + "\n</task-notification>",
    '<cross-session-message from="local_1">' + TASK + "</cross-session-message>",
    REMINDER + "<side-sessions-event>\n" + TASK + "\n</side-sessions-event>",
    REMINDER + "<task-notification>\n" + TASK + "\n</task-notification>",
    # Slash commands.
    "/idea",
    "/idea " + TASK,
    REMINDER + "/my-skills:idea " + TASK,
    "/run " + TASK,  # also a folder, but listed as a command
    "/init " + TASK,
    # Too short once the host's text is gone.
    "Find why tests fail",
    REMINDER + "Yes, merge",
    '<system-reminder source="app">\nYou are in a worktree.\n</system-reminder>\nYes, merge',
    "<!-- reply 1 -->\n> " + TASK + "\n> and in main.py\n\nwhat changed",
    "<!-- attach -->\n> " + TASK,
    "<system-reminder>\nA\n</system-reminder> " + REMINDER + "ok",
    "  " + REMINDER + "ok",
    '<artifact-view-context artifact="a1">\nThe user is viewing page 3.\n</artifact-view-context>\nfix it',
    '<in-app-browser-context source="x">\nThe open tab is a dashboard.\n</in-app-browser-context>\nok',
]
ROUTED = {  # prompt: the text Jev must get
    "Find why tests fail!": "Find why tests fail!",  # 20 characters
    "/home/alex/utils.py fails; find why": "/home/alex/utils.py fails; find why",  # a path, not a command
    "/tmp is full, find why": "/tmp is full, find why",
    **{path: path for path in ("/etc has wrong permissions", "/var: no space left on device",
                               "/README.md is out of date", "/.env is not loaded, why")},
    # A tag the user mentions is theirs, even with a real block after it.
    **{text + block: text for text in MENTIONS for block in ("", "\n" + REMINDER)},
    REMINDER + "<!-- reply 1 -->\n> HOSTTEXT\n\n" + QUOTED: QUOTED,  # a > line the user typed is theirs
}


def run_hook(prompt):
    """What the hook prints for a prompt, and every text it asked Jev about."""
    asked, out = [], io.StringIO()
    jev_route.ask = lambda task, context="": asked.append(task) or {
        "process": "debugging", "process_conf": 1.0, "opt_in": 0.0, "strong": 0.0}
    old, sys.stdin = sys.stdin, io.StringIO(json.dumps({"prompt": prompt}))
    try:
        with contextlib.redirect_stdout(out):
            assert jev_route.main(["jev_route.py", "hook"]) == 0
    finally:
        sys.stdin = old
    return out.getvalue(), asked


failed = 0
for prompt, want in [(p, None) for p in SKIPPED] + list(ROUTED.items()):
    out, asked = run_hook(prompt)
    if asked != ([want] if want else []) or ("Process: Debugging" in out) != bool(want):
        failed += 1
        print("FAIL %r\n  asked Jev about %r" % (prompt, asked))
print("%d of %d failed" % (failed, len(SKIPPED) + len(ROUTED)))
sys.exit(1 if failed else 0)
