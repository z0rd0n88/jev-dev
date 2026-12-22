"""measure_hint_use.py against a made-up log and transcripts."""

import json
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
}
LOG = [
    (2, ASK),
    (62, "ok"),
    (122, ASK),
    (182, ASK),
    (300, "<agent-message>\nFind why this test fails"),
]


def main() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / "projects/p").mkdir(parents=True)
        for name, events in SESSIONS.items():
            lines = [json.dumps(e, separators=(",", ":")) for e in events]
            (root / f"projects/p/{name}.jsonl").write_text("\n".join(lines))
        rows = [
            {"ts": stamp(at), "prompt": text, "suggestion": "pack:debug-it"}
            for at, text in LOG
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
            "unmatched",
        ], out
        assert [x["kind"] for x in out] == [
            "typed, 20+",
            "typed, under 20",
            "typed, 20+",
            "typed, 20+",
            "agent-message",
        ], out
        assert ASK not in done.stdout + (root / "out.jsonl").read_text()
    print("PASS: hint use labels")


if __name__ == "__main__":
    main()
