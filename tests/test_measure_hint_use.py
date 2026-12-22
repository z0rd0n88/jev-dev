"""measure_hint_use.py against a made-up log and transcripts."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).parents[1] / "measure_hint_use.py"
FILE = "/skills/debug-it/SKILL.md"
HINT = f"Jev skill router suggests pack:debug-it. Its instructions are at {FILE}; read that file and follow it. Use it only if it fits the task."
ASK = "Find why this test fails"


def stamp(second: int) -> str:
    return f"2026-12-02T00:{second // 60:02}:{second % 60:02}Z"


def prompt(second: int, text: str) -> dict:
    return {"type": "user", "timestamp": stamp(second), "message": {"content": text}}


def hint(second: int) -> dict:
    return {
        "type": "attachment",
        "timestamp": stamp(second),
        "attachment": {"type": "hook_additional_context", "content": [HINT]},
    }


def tool(second: int, name: str, **inputs) -> dict:
    return {
        "type": "assistant",
        "timestamp": stamp(second),
        "message": {"content": [{"type": "tool_use", "name": name, "input": inputs}]},
    }


WRAPPED_OLD = f"<system-reminder>\nAn older session.\n</system-reminder>\n{ASK}"
SESSIONS = {
    # A Skill call under another plugin's prefix, then the same hint again once the skill is loaded.
    "skill": [
        prompt(0, ASK),
        hint(1),
        tool(2, "Skill", skill="other:debug-it"),
        prompt(60, "ok"),
        hint(61),
        tool(62, "Read", file_path="/a.py"),
    ],
    "file": [
        prompt(120, ASK),
        hint(121),
        tool(122, "Bash", command=f"head -80 {FILE}"),
    ],
    # An edit of the skill's file is not following it, and neither is a load after the next prompt.
    "ignored": [
        prompt(180, ASK),
        hint(181),
        tool(182, "Edit", file_path=FILE),
        prompt(200, "next"),
        tool(201, "Skill", skill="debug-it"),
    ],
    # The hook logs only the typed text, so the transcript's wrapped prompt must still match its row.
    "wrapped": [
        prompt(240, f"<system-reminder>\nIn a worktree.\n</system-reminder>\n{ASK} again"),
        hint(241),
        tool(242, "Read", file_path=FILE),
    ],
    # Two sessions get the same hint for the same prompt at once; only the second follows it.
    "twin-a": [prompt(360, ASK), hint(361), tool(362, "Read", file_path="/a.py")],
    "twin-b": [prompt(360, ASK), hint(361), tool(362, "Read", file_path=FILE)],
    # Older rows logged the raw prompt, wrapper included.
    "raw": [prompt(420, WRAPPED_OLD), hint(421), tool(422, "Read", file_path=FILE)],
}
LOG = [
    (2, ASK),
    (62, "ok"),
    (122, ASK),
    (182, ASK),
    (242, f"{ASK} again"),
    (300, "<agent-message>\nFind why this test fails"),
    (362, ASK, {"session_id": "twin-b", "typed_chars": 3000}),
    (362, ASK, {"session_id": "twin-a"}),
    (422, WRAPPED_OLD),
]


def main() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / "projects/p").mkdir(parents=True)
        for name, events in SESSIONS.items():
            lines = [json.dumps(e, separators=(",", ":")) for e in events]
            (root / f"projects/p/{name}.jsonl").write_text("\n".join(lines))
        rows = [
            {"ts": stamp(at), "prompt": text, "suggestion": "pack:debug-it", **dict(*more)}
            for at, text, *more in LOG
        ]
        (root / "log.jsonl").write_text("\n".join(map(json.dumps, rows)))
        command = [
            sys.executable,
            str(SOURCE),
            "--log",
            str(root / "log.jsonl"),
            "--transcripts",
            str(root / "projects"),
        ]
        done = subprocess.run(
            [*command, "--out", str(root / "out.jsonl")], capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        out = [
            json.loads(line) for line in (root / "out.jsonl").read_text().splitlines()
        ]
        assert [x["outcome"] for x in out] == [
            "followed",
            "already",
            "followed",
            "ignored",
            "followed",
            "unmatched",
            "followed",
            "ignored",
            "followed",
        ], out
        assert out[6]["typed_chars"] == 3000 and out[7]["typed_chars"] == len(ASK), out
        assert [x["kind"] for x in out] == [
            "typed, 20+",
            "typed, under 20",
            "typed, 20+",
            "typed, 20+",
            "typed, 20+",
            "agent-message",
            *["typed, 20+"] * 3,
        ], out
        assert [x["raw_prompt_found"] for x in out] == [True] * 5 + [False] + [True] * 3, out
        assert ASK not in done.stdout + (root / "out.jsonl").read_text()
        # Without --log it reads the log the hook writes to, and an empty window is a message, not a traceback.
        (root / "log.jsonl").rename(root / "skill-router.jsonl")
        command = [sys.executable, str(SOURCE), "--transcripts", str(root / "projects")]
        env = {**os.environ, "JEV_LOG_DIR": str(root), "HOME": str(root / "home")}
        done = subprocess.run(command, capture_output=True, text=True, env=env)
        assert done.returncode == 0 and "rows 2026-12-02T00:00:02Z" in done.stdout, done.stderr
        done = subprocess.run([*command, "--since", "2026-12-13"], capture_output=True, text=True, env=env)
        assert done.returncode == 1 and "no routed prompts" in done.stderr, done.stderr
        assert "Traceback" not in done.stderr, done.stderr
    print("PASS: hint use labels")


if __name__ == "__main__":
    main()
