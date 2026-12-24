"""Count how often the skill router hook's hints were followed, by kind of prompt.

    python3 measure_hint_use.py                          # rows from before the skip rule, when every prompt was routed
    python3 measure_hint_use.py --until 2027-01-01T00:00:00Z --out .local/hint-use.jsonl

Joins the hook's log to the Claude transcripts by time, then labels each hint from what the agent did before the next prompt:
  followed  = a Skill call for the hinted skill, or a tool call other than an edit that names its file (library mode
              hints give a path, so reading the file is following)
  already   = not followed, and the skill was already loaded earlier in the session
  ignored   = neither
It reads local files, calls no API, and prints counts only. --out rows hold no prompt text.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

from skill_router import CONFIG, HOOK_MIN_PROMPT_CHARS, HOOK_NOT_TYPED, HOOK_SLASH_COMMAND, typed_text

CUTOVER = "2026-12-14T07:29:32Z"  # the main checkout pulled the skip rule (PR 91); the log is in UTC
HINT = re.compile(
    r"Jev skill router suggests (?:the )?(\S+?)(?: agent)?\. Its (?:instructions are|definition is) at (\S+?\.md)[;.]"
)
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
WINDOW = 30  # seconds between a log row and its prompt or hint in the transcript
BINS = (
    (1, 9),
    (10, 14),
    (15, 19),
    (20, 24),
    (25, 34),
    (35, 49),
    (50, 99),
    (100, 10**9),
)


def seconds(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def read_session(path: Path) -> list[tuple]:
    """(time, 'prompt', text) | (time, 'hint', name, file) | (time, 'tool', name, input) in file order."""
    events = []
    try:
        lines = path.open(errors="replace")
    except FileNotFoundError:
        return events
    with lines:
        for line in lines:
            if not any(
                s in line
                for s in (
                    '"tool_use"',
                    "Jev skill router suggests",
                    '"queued_command"',
                    '"type":"user"',
                )
            ):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("isSidechain") or row.get("isMeta") or not row.get("timestamp"):
                continue
            at, kind = seconds(row["timestamp"]), row.get("type")
            if kind == "attachment":
                item = row.get("attachment") or {}
                if item.get("type") == "hook_additional_context":
                    events += [
                        (at, "hint", *m)
                        for m in HINT.findall(
                            "\n".join(map(str, item.get("content") or []))
                        )
                    ]
                elif item.get("type") == "queued_command" and isinstance(
                    item.get("prompt"), str
                ):
                    events.append((at, "prompt", item["prompt"]))
                continue
            content = (row.get("message") or {}).get("content")
            blocks = (
                [{"type": "text", "text": content}]
                if isinstance(content, str)
                else [b for b in content or [] if isinstance(b, dict)]
            )
            if kind == "user":
                text = "\n".join(
                    b.get("text", "") for b in blocks if b.get("type") == "text"
                )
                if text.strip():
                    events.append((at, "prompt", text))
            elif kind == "assistant":
                events += [
                    (at, "tool", b.get("name"), json.dumps(b.get("input")))
                    for b in blocks
                    if b.get("type") == "tool_use"
                ]
    return events


def loads(event: tuple, skill: str, file: str) -> bool:
    if event[1] != "tool" or event[2] in EDITS:
        return False
    if event[2] == "Skill":
        return (
            str(json.loads(event[3]).get("skill", "")).rsplit(":", 1)[-1]
            == skill.rsplit(":", 1)[-1]
        )
    return "/".join(Path(file).parts[-2:]) in event[3]


def label(events: list[tuple], i: int) -> str:
    """What the agent did with the hint at events[i] before the next prompt."""
    _, _, skill, file = events[i]
    for event in events[i + 1 :]:
        if event[1] == "prompt":
            break
        if loads(event, skill, file):
            return "followed"
    return "already" if any(loads(e, skill, file) for e in events[:i]) else "ignored"


def head(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:40]


def kind_of(prompt: str) -> str:
    typed = typed_text(prompt)
    for tag in HOOK_NOT_TYPED:
        if typed.startswith(tag):
            return tag.lstrip("<")
    if typed.startswith("Rank jobs."):
        return "scripted 'Rank jobs.'"
    if HOOK_SLASH_COMMAND.match(typed):
        return "slash command"
    return (
        f"typed, under {HOOK_MIN_PROMPT_CHARS}"
        if len(typed) < HOOK_MIN_PROMPT_CHARS
        else f"typed, {HOOK_MIN_PROMPT_CHARS}+"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=Path(os.environ.get("JEV_LOG_DIR") or Path.home() / ".local/state/jevdev") / "skill-router.jsonl",
        help="default: skill-router.jsonl in $JEV_LOG_DIR, else in ~/.local/state/jevdev",
    )
    parser.add_argument("--transcripts", type=Path, default=CONFIG / "projects")
    parser.add_argument("--since", default="")
    parser.add_argument("--until", default=CUTOVER)
    parser.add_argument(
        "--out", type=Path, help="write one row per logged prompt, without its text"
    )
    args = parser.parse_args()

    rows = [
        json.loads(line) for line in args.log.read_text().splitlines() if line.strip()
    ]
    rows = [r for r in rows if args.since <= r["ts"] < args.until and r.get("prompt")]
    if not rows:
        raise SystemExit(f"no routed prompts in {args.log} from {args.since or 'the start'} to {args.until}")
    start = seconds(rows[0]["ts"])
    paths = [
        p
        for p in args.transcripts.glob("*/*.jsonl")
        if p.exists() and p.stat().st_mtime >= start
    ]
    with ProcessPoolExecutor(4) as pool:
        sessions = dict(zip(paths, pool.map(read_session, paths, chunksize=8)))
    prompts, hints = defaultdict(list), defaultdict(list)
    for path, events in sessions.items():
        for i, event in enumerate(events):
            if event[1] == "prompt":
                # Rows without hook_rule logged the raw prompt, later ones only the typed text.
                for key in {head(event[2]), head(typed_text(event[2]))}:
                    prompts[key].append((event[0], event[2], path.stem))
            elif event[1] == "hint":
                hints[event[2]].append((event[0], path, i))

    out, used = [], set()
    for row in rows:
        at = seconds(row["ts"])
        ours = lambda session: row.get("session_id") in (None, session)  # older rows name no session
        raw = min(
            (p for p in prompts[head(row["prompt"])] if abs(p[0] - at) < WINDOW and ours(p[2])),
            key=lambda p: abs(p[0] - at),
            default=None,
        )
        text = raw[1] if raw else row["prompt"]
        item = {
            "ts": row["ts"],
            "kind": kind_of(text),
            "typed_chars": row.get("typed_chars", len(typed_text(text))),
            "raw_prompt_found": bool(raw),
            "roster": str(row.get("roster_sha256"))[:12],
        }
        if skill := row.get("suggestion"):
            name = skill.removeprefix("agent:")
            near = sorted(
                (abs(h[0] - at), str(h[1]), h[2])
                for h in hints[name]
                if abs(h[0] - at) < WINDOW and h[1:] not in used and ours(h[1].stem)
            )
            item |= {
                "suggestion": skill,
                "fit": row.get("suggestion_fit"),
                "outcome": "unmatched",
            }
            if near:
                _, path, i = near[0]
                used.add((Path(path), i))
                item |= {
                    "session": Path(path).stem,
                    "outcome": label(sessions[Path(path)], i),
                }
        out.append(item)

    def table(title: str, groups: dict[str, list[dict]]) -> None:
        print(
            f"\n| {title} | prompts | hints | followed | already loaded | ignored | unmatched | followed, of matched |\n|---|---|---|---|---|---|---|---|"
        )
        for name, items in groups.items():
            c = Counter(x["outcome"] for x in items if "outcome" in x)
            matched = c["followed"] + c["already"] + c["ignored"]
            rate = f"{c['followed'] / matched:.1%}" if matched else "-"
            print(
                f"| {name} | {len(items)} | {sum(c.values())} | {c['followed']} | {c['already']} | {c['ignored']} | {c['unmatched']} | {rate} |"
            )

    def group(key, items: list[dict]) -> dict[str, list[dict]]:
        groups = defaultdict(list)
        for x in items:
            groups[key(x)].append(x)
        return groups

    print(f"rows {rows[0]['ts']} to {rows[-1]['ts']}, sessions read {len(sessions)}")
    for key in ("host", "router_version", "roster_mode", "roster_sha256"):
        print(
            f"{key}: {dict(Counter(str(r.get(key))[:12] if 'sha' in key else r.get(key) for r in rows))}"
        )
    print(
        f"prompts whose raw text was found: {sum(x['raw_prompt_found'] for x in out)} of {len(out)}"
    )
    kinds = group(lambda x: x["kind"], out)
    table("Kind of prompt", dict(sorted(kinds.items(), key=lambda kv: -len(kv[1]))))
    table("Roster and kind", dict(sorted(group(lambda x: f"{x['roster']}: {x['kind']}", out).items())))
    typed = [x for x in out if x["kind"].startswith("typed")]
    table(
        "Typed characters",
        {
            f"{a} to {b}" if b < 10**9 else f"{a}+": [
                x for x in typed if a <= x["typed_chars"] <= b
            ]
            for a, b in BINS
        },
    )
    strong = [x for x in out if (x.get("fit") or 0) >= 0.8]
    table(
        "Kind, fit 0.8 or more",
        dict(
            sorted(
                group(lambda x: x["kind"], strong).items(), key=lambda kv: -len(kv[1])
            )
        ),
    )
    followed = group(
        lambda x: f"{x['kind']}: {x['suggestion']}",
        [x for x in out if x.get("suggestion")],
    )
    table(
        "Followed at least once",
        {
            k: v
            for k, v in sorted(followed.items())
            if any(x["outcome"] == "followed" for x in v)
        },
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in out))


if __name__ == "__main__":
    main()
