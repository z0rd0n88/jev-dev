"""category-v1 against a local mock of the Jev HTTP API."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

SOURCE = Path(__file__).parents[1] / "skill_router.py"
os.environ.setdefault("JEV_BIN", str(SOURCE.parent / "bin/jev"))
sys.path.insert(0, str(SOURCE.parent))
spec = importlib.util.spec_from_file_location("skill_router", SOURCE)
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)
import skill_router_agy as agy  # noqa: E402


class MockJev(BaseHTTPRequestHandler):
    calls = []
    low_gate = False
    fit = 0.9
    category = {}

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.calls.append(body)
        answers = {}
        for key, question in body["questions"].items():
            if question["type"] == "choice":
                names = list(question["criteria"])
                assert 1 <= len(names) <= 255
                if key == "category":
                    probabilities = {n: self.category.get(n, 0.0) for n in names}
                else:
                    probabilities = {n: float(n == names[0]) for n in names}
                choice = max(names, key=lambda n: probabilities[n])
                answers[key] = {"type": "choice", "choice": choice, "probabilities": probabilities}
            else:
                probability = 0.1 if key == "gate::prose_suffices" else 0.9
                if key.startswith("fits::"):
                    probability = self.fit
                if self.low_gate and key.startswith("gate::"):
                    probability = 1 - probability
                answers[key] = {"type": "noul", "noul": probability}
        response = json.dumps(
            {"model": "jev-latest", "answers": answers, "usage": {"input_tokens": 100}}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def entry(name: str, description: str) -> dict:
    return {"name": name, "description": description, "body": "", "path": None}


ROSTER = [
    entry("my-skills:chiquita", "Cuts fluff from a doc while keeping every fact."),
    entry("superpowers:systematic-debugging", "Find the root cause before fixing."),
    entry("my-skills:addyosmani-debugging-and-error-recovery", "Systematic root-cause debugging."),
    entry("my-skills:ci-parity-run", "Run a repo's CI job list locally."),
    entry("my-skills:spec-tacular", "User-invoked spec writer."),
    entry("my-skills:addyosmani-interview-me", "Interview the user about requirements."),
]


def route(request: str, roster=ROSTER, **category) -> dict:
    MockJev.calls.clear()
    MockJev.category = category
    return router.suggest_by_category(request, roster)


def run_hook(prompt: str) -> str:
    stdin, stdout = sys.stdin, sys.stdout
    sys.stdin, sys.stdout = io.StringIO(json.dumps({"prompt": prompt, "session_id": "s1"})), io.StringIO()
    try:
        router.run_prompt_hook("claude", "category-nogate-v2", "library")
        return sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = stdin, stdout


def check_hook_log() -> None:
    old_entries, old_dir = router.entries_for, os.environ.get("JEV_LOG_DIR")
    router.entries_for = lambda host, mode: ROSTER
    with tempfile.TemporaryDirectory() as raw:
        os.environ["JEV_LOG_DIR"] = raw
        try:
            MockJev.category = {"debug": 0.9}
            out = run_hook("Find why this fails; my key is ghp_abcdefghijklmnop")
            assert "superpowers:systematic-debugging" in out, out
            log = Path(raw) / "skill-router.jsonl"
            assert oct(log.stat().st_mode & 0o777) == "0o600"
            (row,) = map(json.loads, log.read_text().splitlines())
            assert "ghp_abcdefghijklmnop" not in row["prompt"], row["prompt"]
            assert row["suggestion"] == "superpowers:systematic-debugging" and row["suggestion_fit"] == 0.9
            assert row["router_version"] == "category-nogate-v2" and row["roster_mode"] == "library"
            router.entries_for = lambda host, mode: 1 / 0
            assert "failed open" in run_hook("Anything else worth checking here?")
            assert json.loads(log.read_text().splitlines()[1])["error"] == "ZeroDivisionError"
            # Too short to route, a slash command, or not typed by the user: no Jev call, no hint, and a `skipped` row
            # without the prompt. A routable roster is back in place, so a prompt that slipped through
            # would reach MockJev.
            router.entries_for = lambda host, mode: ROSTER
            calls = len(MockJev.calls)
            short = "Find why tests fail"
            assert len(short) == 19
            skipped = {
                short: "short",
                "<system-reminder>\nYou are in a worktree.\n</system-reminder>\nYes, merge": "short",
                '  <agent-message from="a1">\n[Subagent hand-back] Find why this test fails in utils.py': "not_typed",
                "<task-notification>\n<summary>Background job finished; find why it failed</summary>\n</task-notification>": "not_typed",
                '<cross-session-message from="local_1">Find why this test fails in utils.py</cross-session-message>': "not_typed",
                "<system-reminder>\nA session you started finished.\n</system-reminder>\n<side-sessions-event>\nFind why this test fails in utils.py\n</side-sessions-event>": "not_typed",
                "<system-reminder>\nA job ended.\n</system-reminder>\n<task-notification>\nFind why it failed\n</task-notification>": "not_typed",
                "<!-- reply 1 -->\n> Find why this test fails in utils.py\n> and in main.py\n\nwhat changed": "short",
                "/idea": "slash",
                "<system-reminder>\nYou are in a worktree.\n</system-reminder>\n/my-skills:idea Find why this test fails in utils.py": "slash",
                "/run find why this test fails": "slash",  # also a folder, but listed as a command
                "/init find why this test fails": "slash",
                "<!-- attach -->\n> Find why this test fails in utils.py": "short",
                "<system-reminder>\nA\n</system-reminder> <system-reminder>\nFind why this fails\n</system-reminder>\nok": "short",
                "  <system-reminder>\nFind why this test fails in utils.py\n</system-reminder>\nok": "short",
                '<artifact-view-context artifact="a1">\nThe user is viewing page 3 of the report.\n</artifact-view-context>\nfix it': "short",
                '<system-reminder source="app">\nYou are in a worktree.\n</system-reminder>\nYes, merge': "short",
                '<in-app-browser-context source="x">\nThe open tab is a dashboard.\n</in-app-browser-context>\nok': "short",
                # A voice call: Claude's own lines are not the user's, and neither is the wrapper sentence.
                "Claude (voice): PR 38 is merged.\nClaude (voice): Find why this test fails in utils.py": "short",
                "Claude (voice): Find why this test fails in utils.py\nUser (voice): Okay.": "short",
                "Spoken on a voice call, by a caller who may not know of the latest messages above: Yes.": "short",
                # Written by a session or a tool, not typed.
                "Background (from the session that started this one):\nFind why this test fails.\n\nTask:\nFix it.": "not_typed",
                "You are generating pull request details.\nReturn ONLY compact JSON. Find why this test fails.": "not_typed",
            }
            for prompt, reason in skipped.items():
                assert run_hook(prompt) == "", prompt
                last = json.loads(log.read_text().splitlines()[-1])
                assert last.get("skipped") == reason and "prompt" not in last, (prompt, last)
                assert last["session_id"] == "s1" and last["hook_rule"] == router.HOOK_RULE, last
                assert last["typed_chars"] < 20 or reason != "short", last
            assert len(MockJev.calls) == calls
            assert "superpowers:systematic-debugging" in run_hook(short + "!")  # 20 characters: routed
            assert len(MockJev.calls) > calls
            for path in (  # a path, not a command
                "/home/alex/utils.py fails; find why",
                "/tmp is full, find why",
                "/etc has wrong permissions",
                "/var: no space left on device",
                "/README.md is out of date",
                "/.env is not loaded, why",
            ):
                assert "superpowers:systematic-debugging" in run_hook(path), path
            # Jev and the log get only the typed text; a > line the user typed is theirs.
            calls, typed = len(MockJev.calls), "Find why this test fails:\n> AssertionError in utils.py"
            wrapped = f"<system-reminder>\nHOSTTEXT\n</system-reminder>\n<!-- reply 1 -->\n> HOSTTEXT\n\n{typed}"
            assert "superpowers:systematic-debugging" in run_hook(wrapped)
            sent = json.dumps(MockJev.calls[calls:])
            assert "HOSTTEXT" not in sent and json.dumps(typed)[1:-1] in sent, sent
            last = json.loads(log.read_text().splitlines()[-1])
            assert last["prompt"] == typed and last["typed_chars"] == len(typed), last
            assert last["session_id"] == "s1" and last["hook_rule"] == 3, last
            # On a voice call Jev and the log get what the caller said: no wrapper sentence, none of Claude's lines.
            said = "Find why this test fails in utils.py"
            spoken = "Spoken on a voice call, by a caller who may not know of the latest messages above: "
            for prompt, typed in {
                spoken + said: said,
                f"{spoken}{said}\n\n\n{spoken}Then fix it.": f"{said}\n\n\nThen fix it.",
                f"Claude (voice): HOSTTEXT one.\nUser (voice): {said}\nClaude (voice): HOSTTEXT two.": said,
                f"User (voice): Yeah.\nClaude (voice): HOSTTEXT\nUser (voice): {said}": f"Yeah.\n{said}",
                f"{said}\nClaude (voice): HOSTTEXT": said,  # text above the first speaker line is the user's
            }.items():
                calls = len(MockJev.calls)
                assert "superpowers:systematic-debugging" in run_hook(prompt), prompt
                sent = json.dumps(MockJev.calls[calls:])
                assert "HOSTTEXT" not in sent and "Spoken on a voice call" not in sent, sent
                last = json.loads(log.read_text().splitlines()[-1])
                assert last["prompt"] == typed and last["typed_chars"] == len(typed), (prompt, last)
            # A tag the user mentions is theirs, even with a real block after it.
            for typed in (
                "Find why <system-reminder> is kept but </system-reminder> is not",
                "<system-reminder> is kept but </system-reminder> is not, find why",
                "Fix these tags:\n<system-reminder> is dropped\nand more typed text here",
            ):
                for prompt in (typed, f"{typed}\n<system-reminder>\nHOSTTEXT\n</system-reminder>"):
                    run_hook(prompt)
                    assert json.loads(log.read_text().splitlines()[-1]).get("prompt") == typed, prompt
        finally:
            router.entries_for = old_entries
            if old_dir is None:
                os.environ.pop("JEV_LOG_DIR", None)
            else:
                os.environ["JEV_LOG_DIR"] = old_dir


def check_agy_hook() -> None:
    old, sent = (agy.suggest, agy.agy_roster), []
    agy.suggest = lambda request, entries: sent.append(request) or {"suggestion": "debug-skill"}
    agy.agy_roster = lambda: []
    try:
        for prompt, routed in {
            "": False,
            "go": False,
            "<task-notification>\nFind why it failed\n</task-notification>": False,
            "<system-reminder>\nHOSTTEXT\n</system-reminder>\nFind why this test fails": True,
        }.items():
            stdin, stdout = sys.stdin, sys.stdout
            sys.stdin, sys.stdout = io.StringIO(json.dumps({"lastUserInput": prompt})), io.StringIO()
            try:
                agy.run_prompt_hook()
                out = sys.stdout.getvalue()
            finally:
                sys.stdin, sys.stdout = stdin, stdout
            assert ("debug-skill" in out) == routed and (routed or out.strip() == "{}"), (prompt, out)
        assert sent == ["Find why this test fails"], sent
    finally:
        agy.suggest, agy.agy_roster = old


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockJev)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    old = {k: os.environ.get(k) for k in ("JEV_BASE_URL", "OPENROUTER_API_KEY", "JEV_ALLOW_LOCAL")}
    os.environ["JEV_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    os.environ["OPENROUTER_API_KEY"] = "mock-key"
    os.environ["JEV_ALLOW_LOCAL"] = "1"
    try:
        result = route("This total is wrong; find out why.", debug=0.9, test=0.05)
        first, second = MockJev.calls
        assert set(first["questions"]) == {"category", *router.gate_questions()}
        assert "other" in first["questions"]["category"]["criteria"]
        assert set(second["questions"]["which"]["criteria"]) == {
            "superpowers:systematic-debugging",
            "my-skills:addyosmani-debugging-and-error-recovery",
        }
        assert result["suggestion"] == "superpowers:systematic-debugging", result
        assert result["requests"] == 2 and result["input_tokens"] == 200
        assert result["chosen_categories"] == ["debug"] and not result["fallback"]
        assert result["router_version"] == "category-v1"
        assert len(result["catalog_sha256"]) == 64

        result = route("Debug the flaky CI run.", debug=0.6, test=0.3)
        assert result["chosen_categories"] == ["debug", "test"]
        assert "my-skills:ci-parity-run" in result["pool"]

        result = route("Write me a PRD.", **{"plan-and-spec": 0.95})
        assert result["pool"] == ["my-skills:addyosmani-interview-me"], result["pool"]

        result = route("Hmm.", debug=0.2, test=0.2, security=0.2)
        assert result["fallback"] and result["requests"] == 3, result
        assert result["router_version"] == "category-v1"

        unknown = [*ROSTER, entry("mystery-tool", "Does something unusual.")]
        assert route("Odd task.", unknown, other=0.9)["fallback"]
        result = route("Odd task.", other=0.9)
        assert result["requests"] == 1 and result["suggestion"] is None

        MockJev.low_gate = True
        result = route("What is the capital of Iceland?", debug=0.9)
        assert result["requests"] == 1 and result["suggestion"] is None
        assert router.ROUTERS["category-v1"] is router.suggest_by_category

        nogate = router.ROUTERS["category-nogate-v2"]
        MockJev.calls.clear()
        MockJev.category = {"debug": 0.9}
        result = nogate("What is the capital of Iceland?", ROSTER)
        first, _ = MockJev.calls
        assert set(first["questions"]) == {"category"}, "no gate questions"
        fits_text = MockJev.calls[1]["questions"]["fits::superpowers:systematic-debugging"]["instructions"]
        assert "improve the execution" in fits_text, fits_text
        assert result["suggestion"] == "superpowers:systematic-debugging", result
        assert result["router_version"] == "category-nogate-v2" and result["gate"] is None
        MockJev.calls.clear()
        MockJev.category = {"other": 0.9, "debug": 0.1}
        result = nogate("What is the capital of Iceland?", ROSTER)
        assert result["requests"] == 1 and result["suggestion"] is None
        MockJev.calls.clear()
        MockJev.category = {"other": 0.3, "debug": 0.2, "test": 0.1}
        result = nogate("Hmm.", unknown)
        assert result["chosen_categories"] == ["debug", "test"] and not result["fallback"]
        assert result["requests"] == 2 and "mystery-tool" in result["pool"], result
        MockJev.fit = 0.4
        MockJev.category = {"debug": 0.9}
        assert nogate("Rename tmp in utils.py.", ROSTER)["suggestion"] is None, "below 0.55"
        MockJev.low_gate = False
        assert route("Rename tmp in utils.py.", debug=0.9)["suggestion"], "gated keeps 0.30"
        MockJev.fit = 0.9

        check_hook_log()
        check_agy_hook()
        print(
            "PASS: category-v1 two-request path, runner-up category, user-invoked excluded, "
            "low-confidence and uncategorized fallback, gate abstention; nogate variant"
        )
    finally:
        server.shutdown()
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    main()
