"""Offline checks for finding_triage: the report parser on three real (redacted) review texts, grading
labels on a five-finding fixture, and convergence on a two-round fixture. Uses a stub jev on JEV_BIN."""

import atexit
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
FIX = ROOT / "tests/fixtures/findings"
TMP = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, TMP, True)

# JEV resolves at import, so JEV_BIN must point at the stub before the import below.
os.environ["JEV_BIN"] = str(TMP / "jev")
os.environ["TYPESAFE_API_KEY"] = "k"
sys.path.insert(0, str(ROOT))

import calibrate_findings as cal  # noqa: E402
import corpus_findings as cf  # noqa: E402
import finding_triage as ft  # noqa: E402
import redaction  # noqa: E402

# The stub answers per finding id from answers.json; round questions get the "round" entry.
STUB = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
state = json.loads(sys.stdin.read())
qs = json.loads(sys.argv[sys.argv.index("-q") + 1])
table = json.loads((Path(__file__).parent / "answers.json").read_text())
key = state.get("id") or "round"
answers = {}
for qid, q in qs.items():
    if q["type"] == "choice":
        answers[qid] = {"type": "choice", "choice": table["keystone"], "confidence": 0.9}
    elif q["type"] == "score":
        answers[qid] = {"type": "score", "score": table[key][qid], "confidence": 0.9}
    else:
        answers[qid] = {"type": "noul", "noul": table[key][qid]}
print(json.dumps({"model": "stub", "answers": answers, "usage": {"input_tokens": 10}}))
"""
(TMP / "jev").write_text(STUB)
(TMP / "jev").chmod(0o755)


def answers(table: dict) -> None:
    (TMP / "answers.json").write_text(json.dumps(table))


def finding(fid: str, sev: str, title: str) -> dict:
    return {"id": fid, "severity": sev, "title": title, "where": "a.kt:1-2", "locations": [], "failure": None, "fix": "x", "skeptic": None, "prior_refs": []}


def test_parses_sweep_comment_with_demoted_and_refuted() -> None:
    fs = ft.parse_report((FIX / "pr1110-sweep-comment.md").read_text())
    assert [(f["id"], f["severity"], f["verdict"]) for f in fs] == [
        ("F1", "LOW", "DEMOTED"), ("F2", "LOW", "DEMOTED"), ("F3", "MEDIUM", "CONFIRMED"), ("F4", "LOW", "CONFIRMED"), ("F5", None, "REFUTED")], fs
    assert fs[0]["reviewer_said"] == "MEDIUM"
    assert fs[0]["locations"] == [("Merchant/src/main/kotlin/com/vista/merchant/withdrawal/WithdrawalService.kt", 1224, 1231)]
    assert fs[0]["skeptic"].startswith("Mechanism real") and fs[2]["fix"].startswith("Add log capture")
    assert fs[4]["skeptic"].startswith("Not a defect in the diff")


def test_parses_vista_dw_review_table() -> None:
    fs = ft.parse_report((FIX / "pr1063-vista-dw-review-comment.md").read_text())
    assert [(f["id"], f["severity"], f["verdict"]) for f in fs] == [("L1", "LOW", "CONFIRMED"), ("L2", "LOW", "CONFIRMED")], fs
    assert fs[1]["fix"].startswith("Names `perseus08`")


def test_parses_saved_dw_review_headings_and_prior_refs() -> None:
    fs = ft.parse_report((FIX / "pr1065-dw-review-saved.md").read_text())
    sev = [(f["id"], f["severity"], f["verdict"]) for f in fs]
    assert sev[:3] == [("F1", "HIGH", "CONFIRMED"), ("F2", "HIGH", "CONFIRMED"), ("F3", "MEDIUM", "CONFIRMED")], sev
    assert fs[0]["must_fix"] and not fs[1]["must_fix"]
    assert fs[3]["title"].startswith("Finding 1 (SOL decimals") and fs[3]["prior_refs"] == [1]
    refuted = [f for f in fs if f["verdict"] == "REFUTED"]
    assert len(refuted) == 4 and refuted[0]["title"].startswith("F2's claim"), refuted


def test_parses_multi_agent_review_buckets() -> None:
    text = "# Multi-Agent Review: PR #9\n\n## High Findings\n\n### NUM-1 — Sweep omits fee\n\n- **Location:** `a/B.kt:317–322`\n- **Description:** wrong\n- **Suggested fix:** add fee\n\n## Low Findings\n\n### R2-03 — Typo [LOW]\n\n- **Location:** `docs/x.md:4`\n"
    fs = ft.parse_report(text)
    assert [(f["id"], f["severity"], f["where"], f["fix"]) for f in fs] == [("NUM-1", "HIGH", "`a/B.kt:317–322`", "add fee"), ("R2-03", "LOW", "`docs/x.md:4`", None)], fs
    assert fs[0]["locations"] == [("a/B.kt", 317, 322)], fs[0]["locations"]  # en dash ranges keep their end line
    assert fs[1]["locations"] == [("docs/x.md", 4, 4)]


def test_parses_finding_fixer_report_lines() -> None:
    text = "F1  fix-here                    applied   now rejects\nF3  refuted                     no edit   unreachable\nnot a line\n"
    assert ft.parse_fixer_report(text) == {"F1": {"ruling": "fix-here", "action": "applied", "note": "now rejects"}, "F3": {"ruling": "refuted", "action": "no edit", "note": "unreachable"}}


def test_redacts_tokens() -> None:
    assert ft.redact("x ghp_abcdefghijklmnop y Bearer abcdefghijklmnop.q") == "x [REDACTED] y [REDACTED]"
    cases = {
        "TYPESAFE_API_KEY=vck_FAKEFAKEFAKEFAKE1234": "TYPESAFE_API_KEY=[REDACTED]",
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEFghiJKL": "jwt [REDACTED]",
        "-----BEGIN RSA PRIVATE KEY-----\nMIIE\nabc\n-----END RSA PRIVATE KEY-----": "[REDACTED]",
        "password: hunter2hunter2hunter2": "password: [REDACTED]",
        'DISCORD_BOT_TOKEN="MTIzNDU2Nzg5MDEyMzQ1Njc4OTA"': "DISCORD_BOT_TOKEN=[REDACTED]",
        "postgres://alex:s3cretpassw0rd@db.local/x": "postgres://[REDACTED]@db.local/x",
        "AIzaSyFAKEFAKEFAKEFAKEFAKEFAKEFAKE": "[REDACTED]",
    }
    for raw, want in cases.items():
        assert ft.redact(raw) == want, (raw, ft.redact(raw))
    doc = {"body": 'token="ghp_abcdefghijklmnop", pw=password=abcdefghijklmn0p; ok', "n": 1}
    out = ft.redact(json.dumps(doc))
    assert "ghp_" not in out and "abcdefghijklmn0p" not in out, out
    assert ft.redact("password=abcdefghijklmnop") == "password=[REDACTED]"  # only all-caps constants are exempt
    escaped = ft.redact(json.dumps({"b": "x\nghp_abcdefghijklmnop", "c": "t\tvck_abcdefghijklmnop"}))
    assert "ghp_" not in escaped and "vck_" not in escaped, escaped  # a JSON escape before the prefix is not a word
    for plain in ("WithdrawalService.kt:1224-1231 reads skip_question and the ok_token", "ask_jev_files.py files -q ask-jev"):
        assert ft.redact(plain) == plain, ft.redact(plain)


def test_redaction_reaches_every_json_form() -> None:
    s = "abcdef1234567890ghij"
    docs = (f'"TOKEN={s}"', f'password={s}"', {"password": s}, {"body": f'TOKEN="{s}"'}, {"body": f'{{"api_key": "{s}"}}'}, {"body": f"key=x TOKEN=\\\"{s}\\\""})
    for doc in docs:
        as_text = ft.redact(json.dumps(doc))
        assert s not in as_text, doc
        assert s not in json.dumps(redaction.redact_json(doc)), doc
    # once decoded a value has no `key=` beside it, so its own key decides, spaces and short values included
    assert redaction.redact_json({"password": "correct horse", "l": [{"secret": "x y"}], "n": 1, "token": "A_CONSTANT", "body": "ok"}) == {"password": "[REDACTED]", "l": [{"secret": "[REDACTED]"}], "n": 1, "token": "[REDACTED]", "body": "ok"}


def test_redaction_catches_digit_bearing_caps_and_vendor_shapes() -> None:
    for raw in ("API_KEY=A1B2C3D4E5F6A1B2C3D4", "secret=483920184739201", "SECRET=JBSWY3DPEHPK3PXP", "accessToken=abcdefghijklmnop", "secretKey: abcdefghijklmnop", '"api_key": "abcdefghijklmnop"', "auth_tokens=abcdefghijklmnop"):
        assert "[REDACTED]" in ft.redact(raw) and not ft.redact(raw).endswith(("mnop", 'mnop"')) and "A1B2" not in ft.redact(raw) and "4839" not in ft.redact(raw) and "JBSW" not in ft.redact(raw), (raw, ft.redact(raw))
    for raw in ("sk-ant-api03-abcDEF123456789xyzabc", "sk_live_abcDEF123456789xyzabc", "sk-abc123def456", "hf_abcdefghijklmnopqrstuvwxyz123456", "npm_abcdefghijklmnopqrstuvwxyz1234567890", "ghp_abcdefghijklmnop"):
        assert ft.redact(raw) == "[REDACTED]", (raw, ft.redact(raw))
    assert ft.redact("x_ghp_abcdefghijklmnop") == "x_[REDACTED]" and ft.redact("k_xoxb-abcdefghijklmnop") == "k_[REDACTED]"


def test_redaction_fails_closed_on_key_spellings_delimiters_and_typed_forms() -> None:
    s = "abcdefghijklmnop"
    for key in ("password1", "API_KEY2", "TOKEN2", "secret1", "apikey2", "mypassword9", "secretkey", "tokenvalue", "passwordhash", "secretaccesskey", "private_key", "privateKey", "mnemonic", "credentials", "DB_PASS", "passphrase", "pwd"):
        assert ft.redact(f"{key}={s}") == f"{key}=[REDACTED]", key
        assert redaction.redact_json({key: s}) == {key: "[REDACTED]"}, key
    for raw, tail in (("password=ab\\cdefghijklmnop1234", "1234"), ("PASSWORD=Sup3r\\!SecretTail99", "Tail99"), ("password=abc,defghijklmnop1234", "1234"), ("DB_PASSWORD=Ab1;Cd2efGh3ijKl4mnOp", "mnOp"), ("password=abcdefghijklmnop;tailsecret123", "tail"),
                      ("password=correct.horse.battery.staple", "staple"), ("secret=hunter(abcdefghijkl)", "hunter")):
        assert tail not in ft.redact(raw) and "[REDACTED]" in ft.redact(raw), (raw, ft.redact(raw))
    for raw in (f'val apiKey: String = "{s}"', f'val secret: Map<String, String>? = "{s}"', f'ApiKey("{s}")', f'"password" to "{s}"', f"token := {s}", f'secret => "{s}"'):
        assert s not in ft.redact(raw), (raw, ft.redact(raw))
    assert redaction.redact_json({"secrets": {"db": "abc"}}) == {"secrets": {"db": "[REDACTED]"}}  # a nested value under a secret key
    assert ft.parse_fixer_report(f"F1  fix-here  applied  password={s}\n")["F1"]["note"] == "password=[REDACTED]"
    # names, calls and references are redacted too: a lost word costs nothing, a leaked secret does
    for raw in ("tokenizer = AutoTokenizer.from_pretrained(path)", 'val token = request.headers["Authorization"]', "secret = System.getenv(name)", "token = config.authHeaderName"):
        assert "[REDACTED]" in ft.redact(raw), raw


def test_redaction_of_url_credentials() -> None:
    for raw, want in (
        ("postgres://alex:s3cretpassw0rd@db.local/x", "postgres://[REDACTED]@db.local/x"),
        ("postgres://alex:pa/ss?w0rd@db.local/x", "postgres://[REDACTED]@db.local/x"),  # a raw slash in a password
        ("postgres://alex:2024/pw@db", "postgres://[REDACTED]@db"),
        ("postgres://alex:2024/@db", "postgres://[REDACTED]@db"),
        ("postgres://alex:p@ss@db/x", "postgres://[REDACTED]@db/x"),  # a raw `@` in a password
        ("postgres://me@corp.com:pw0@db", "postgres://[REDACTED]@db"),  # `@` in a user name
        ("postgres://alex:" + "p/" * 2500 + "@db/x", "postgres://[REDACTED]@db/x"),  # no length cap to slip past
        ("redis://:pw0123456@host:6379", "redis://[REDACTED]@host:6379"),  # empty user name
        ("amqp://:pw@h", "amqp://[REDACTED]@h"),
        ("mssql://CORP\\svc:pw0123456@db.local/x", "mssql://[REDACTED]@db.local/x"),  # domain user
        ("https://abcdef0123456789xyz@host/x", "https://[REDACTED]@host/x"),  # a token as user name
        ("http://localhost:8080/api/@me,postgres://alex:pw@db", "http://[REDACTED]@db"),  # fails closed on the whole run
    ):
        assert ft.redact(raw) == want, (raw, ft.redact(raw))
    for plain in ("ssh://git@github.com/x", "https://github.com/a/b", "http://localhost:8080/x", "see https://github.com/a/b/pull/58#issuecomment-1 now"):
        assert ft.redact(plain) == plain, (plain, ft.redact(plain))


def test_redaction_leaves_ordinary_names_alone() -> None:
    for plain in ("npm_package_version is set", "hf_hub_download(repo)", "sk-learn-extras==1.0", "ask_jev_files.py"):
        assert ft.redact(plain) == plain, (plain, ft.redact(plain))
    for raw in ("password=abcdefgh(ijklmnop1234", "password=hunter[2hunter2hunter2", "token=ABC_DEF/xyz123456789", "token=ABC_DEF.real1234567", "token=ABC_DEF,real1234567", "password=ABC_DEF\\secrettail123", "secret=abcdefgh.ijklmnop/qrst", "password=abc(hunter2hunter2)", "token=abcdefgh[xyz1234567]"):
        assert ft.redact(raw).endswith("=[REDACTED]"), (raw, ft.redact(raw))
    assert redaction.redact_json({"password": "ABC_DEF correct horse", "token": "getenv(x) real1234"}) == {"password": "[REDACTED]", "token": "[REDACTED]"}
    assert redaction.redact_json({"ghp_abcdefghijklmnop": 1}) == {"[REDACTED]": 1}  # a key can hold a token too


def test_redaction_of_a_truncated_private_key_runs_to_the_end_of_the_text() -> None:
    assert ft.redact("x\n-----BEGIN PRIVATE KEY-----\nMIIE\nabc") == "x\n[REDACTED]"


def test_redaction_stays_fast_on_long_runs() -> None:
    for text in ("token" * 13000, "token_" * 11000, "sk-" * 22000, "eyJ" * 22000, "-----BEGIN PRIVATE KEY-----\n" * 2400, "http://a:1/" * 6000, "http://a:1/@" * 6000, "http://a:" + "b" * 65000):
        start = time.perf_counter()
        ft.redact(text)
        assert time.perf_counter() - start < 1.0, text[:20]


def test_json_cache_decodes_before_redacting_and_refetches_a_corrupt_file() -> None:
    s = "abcdef1234567890ghij"
    path = TMP / "cache" / "x-pr-1-issue.json"
    path.parent.mkdir()
    body = [{"body": f'see TOKEN="{s}" and password={s}"', "password": s}]
    assert s not in cf.cached(path, lambda: json.dumps(body))
    assert json.loads(path.read_text())[0]["password"] == "[REDACTED]"
    assert path.stat().st_mode & 0o777 == 0o600
    # reused while it parses, refetched once it does not
    assert json.loads(cf.cached(path, lambda: 1 / 0))[0]["password"] == "[REDACTED]"
    path.write_text('[{"body": "cut off')
    assert json.loads(cf.cached(path, lambda: "[]")) == []


def _round_rows(pr: int) -> list[dict]:
    return [{**finding("F1", "LOW", "x"), "pr": pr, "round": 1, "merged_at": "2026-10-30T00:00:00Z", "reviewed_sha": "abc", "pr_commits": [], "prior_round": []}]


def test_failed_grade_leaves_the_previous_calibration_file_intact() -> None:
    out = TMP / "cal" / "calibration.jsonl"
    out.parent.mkdir()
    out.write_text("previous complete run\n")
    seen = []

    def fake(fs, prior, **kw):
        seen.append(fs[0]["pr"])
        if len(seen) == 2:
            raise RuntimeError("jev down")
        return {"findings": [dict(f) for f in fs], "same_as_previous_p": None, "converged": False, "keystone": None, "calls": 1, "estimated_usd": 0.0, "input_tokens": 1}

    real, ft.grade_round = ft.grade_round, fake
    try:
        try:
            cal.grade(_round_rows(1) + _round_rows(2), TMP, None, out)
            raise AssertionError("grade should have raised")
        except RuntimeError:
            pass
        assert out.read_text() == "previous complete run\n"
        assert [json.loads(line)["pr"] for line in out.with_name(out.name + ".tmp").read_text().splitlines()] == [1]  # the finished rounds survive until the next run
        seen.clear()
        cal.grade(_round_rows(1), TMP, None, out)
        assert [json.loads(line)["pr"] for line in out.read_text().splitlines()] == [1] and not out.with_name(out.name + ".tmp").exists()
    finally:
        ft.grade_round = real


def test_pr_subset_does_not_replace_the_full_calibration_file() -> None:
    assert cal.live_out(cal.DEFAULT_OUT, []) == Path(cal.DEFAULT_OUT)
    assert cal.live_out(cal.DEFAULT_OUT, [1110, 1065]) == Path(cal.DEFAULT_OUT).with_name("calibration-pr1110-1065.jsonl")
    assert cal.live_out("/x/mine.jsonl", [1110]) == Path("/x/mine.jsonl")
    assert cal.live_out(os.path.relpath(cal.DEFAULT_OUT), [1110]).name == "calibration-pr1110.jsonl"  # the same file by another spelling


def test_pr_matching_no_corpus_rows_leaves_the_output_alone() -> None:
    corpus, out = TMP / "corpus.jsonl", TMP / "keep.jsonl"
    corpus.write_text(json.dumps(_round_rows(1)[0]) + "\n")
    out.write_text("previous complete run\n")
    argv, sys.argv = sys.argv, ["calibrate_findings.py", "--corpus", str(corpus), "--out", str(out), "--pr", "999"]
    try:
        assert cal.main() == 1
    finally:
        sys.argv = argv
    assert out.read_text() == "previous complete run\n"


def _graded(fid: str, p: float, verdict: str = "CONFIRMED") -> dict:
    return {**finding(fid, "LOW", fid), "pr": 1, "round": 2, "tool": "x", "verdict": verdict, "duplicate_p": p, "duplicate": False, "prior_round": [finding("P1", "LOW", "p")], "introduced_p": 0.5, "severity_jev": "LOW", "severity_score": 0.0,
            "pre_existing": False, "mechanical": False, "noted_not_blocking": False, "round_same_p": 0.1, "round_converged": False, "round_keystone": fid, "blame": None, "state_error": "no location cited", "fixer": None}


def test_report_keeps_refuted_rows_out_of_the_duplicate_gate_numbers() -> None:
    labels = {(cal.FIRST_REPO, 1, 2): {"A": {"duplicate": True, "follow_on": False}, "B": {"duplicate": False, "follow_on": True}, "R": {"duplicate": False, "follow_on": False}}}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cal.report([_graded("A", 0.6), _graded("B", 0.2), _graded("R", 0.9, "REFUTED")], labels, 0, 0.0, 0, "test")
    text = buf.getvalue()
    assert "at 0.5: n=2 tp=1 fp=0 fn=0 tn=1" in text, text
    assert "rank: 1 of 1 (duplicate, other) pairs" in text, text
    assert "R=0.90[R]" in text, text
    assert "unsure" not in text, text


def test_report_shows_the_duplicate_numbers_without_unsure_labels() -> None:
    labels = {(cal.FIRST_REPO, 1, 2): {"A": {"duplicate": True, "follow_on": False}, "B": {"duplicate": True, "follow_on": False, "unsure": True}}}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cal.report([_graded("A", 0.6), _graded("B", 0.2)], labels, 0, 0.0, 0, "test")
    assert "at 0.5 without the 1 rows labelled unsure: n=1 tp=1 fp=0 fn=0 tn=0" in buf.getvalue(), buf.getvalue()


def test_parses_multi_agent_review_bold_ids_and_table_without_ids() -> None:
    text = "\n".join((
        "# Multi-Agent Review: PR #9", "", "## Critical Findings", "None.", "", "## High Findings", "", "### Theme: leaks", "",
        "**H1. A value swallows `&&`**", "- **Location:** `a.py:3-5`, `b.py:9`", "- **Description:** Hides the next command.", "  - `x**y`", "- **Suggested fix:** Stop at `&`.", "",
        "**H-2. The gate stalls** (prior C2 reopened)", "- **Location:** `a.py:8`", "",
        "## Medium and Low Findings", "", "| Severity | Title | Location | Reviewer(s) | One-line description |", "|---|---|---|---|---|",
        r"| MEDIUM | Bare `\|\|` is hidden | `c.py:7` | code-reviewer | `a\|\|b` loses `b` |", "| MEDIUM | Second | `c.py:8` | x | d |", "| LOW | Third | README | x | mean |d| is 2 |",
        "", "## Coverage Report", "**H3. not a finding here**"))
    fs = ft.parse_report(text)
    assert [(f["id"], f["severity"], f["title"]) for f in fs] == [
        ("H1", "HIGH", "A value swallows `&&`"), ("H-2", "HIGH", "The gate stalls (prior C2 reopened)"),
        ("M1", "MEDIUM", "Bare `||` is hidden"), ("M2", "MEDIUM", "Second"), ("L1", "LOW", "Third")], fs
    assert fs[0]["locations"] == [("a.py", 3, 5), ("b.py", 9, 9)] and fs[0]["failure"] == "Hides the next command." and fs[0]["fix"] == "Stop at `&`."
    assert fs[2]["where"] == "`c.py:7`" and fs[2]["failure"] == "`a||b` loses `b`" and fs[4]["failure"] == "mean | d | is 2"


def test_reads_the_commit_a_review_covered() -> None:
    assert cf.reviewed_sha("# Multi-Agent Review: PR #58: x \u2014 delta b41926c4..27b8fd8 (second pass)\nat `b41926c4`") == "27b8fd8"
    assert cf.reviewed_sha("# Multi-Agent Review: PR #63: x\n\nSix reviewers (five) reviewed PR 63 at 6aa46ff with") == "6aa46ff"
    assert cf.reviewed_sha("Six reviewers read PR 63 at 0558fee and reproduced") == "0558fee"
    assert cf.reviewed_sha("reviewed at `5f9d7e3`") == "5f9d7e3"
    assert cf.reviewed_sha("no commit named") is None


def test_merged_prs_reads_rest_and_skips_closed_unmerged() -> None:
    pull = lambda n, merged: {"number": n, "title": f"t{n}", "merged_at": merged, "head": {"sha": f"head{n}"}}  # noqa: E731
    seen = []

    def fake(*args: str) -> str:
        seen.append(args)
        return json.dumps([{"sha": "c1"}] if "/commits?" in args[-1] else [pull(3, None), pull(2, "2026-01-02T00:00:00Z"), pull(1, "2026-01-01T00:00:00Z")])

    real, cf.sh = cf.sh, fake
    try:
        assert cf.merged_prs("o/r", 1, []) == [{"number": 2, "title": "t2", "mergedAt": "2026-01-02T00:00:00Z", "headRefOid": "head2", "commits": [{"oid": "c1"}]}]
        assert [p["number"] for p in cf.merged_prs("o/r", 5, [])] == [2, 1]  # fewer merged PRs than asked for
    finally:
        cf.sh = real
    assert all(a[:2] == ("gh", "api") for a in seen), seen


def test_labels_are_keyed_by_repo_and_pinned_to_a_title() -> None:
    row = {**_graded("A", 0.6), "repo": "o/r", "title": "same"}
    lab = {"duplicate": True, "follow_on": False, "title": "same"}
    assert cal.label_of(row, {("o/r", 1, 2): {"A": lab}}) == lab
    assert cal.label_of(row, {(cal.FIRST_REPO, 1, 2): {"A": lab}}) is None  # PR 1 of another repo
    try:
        cal.label_of({**row, "title": "moved"}, {("o/r", 1, 2): {"A": lab}})
        raise AssertionError("a label for another title should be refused")
    except ValueError as e:
        assert "for another finding" in str(e)


def test_label_files_name_a_prior_only_on_a_repeat_or_follow_on() -> None:
    labels = cal.load_labels()
    assert (cal.FIRST_REPO, 1065, 2) in labels
    for key, rows in labels.items():
        for fid, r in rows.items():
            assert not (r["duplicate"] and r["follow_on"]), (key, fid)
            if key[0] != cal.FIRST_REPO:
                assert r["title"] and bool(r["prior"]) == (r["duplicate"] or r["follow_on"]), (key, fid)


def test_duplicate_question_covers_additional_sites_and_excludes_follow_ons() -> None:
    q = ft.FINDING_QUESTIONS["duplicate_of_prior_round"]
    assert "additional sites" in q["instructions"] and "additional sites" in q["criteria"]["true"]
    assert "missing test" in q["criteria"]["false"]
    assert "additional sites" in json.loads((FIX / "labels-pr1065-r2.json").read_text())["note"]


def test_resolves_bare_paths_and_reads_blame_from_a_repo() -> None:
    import subprocess

    repo = TMP / "repo"
    (repo / "a").mkdir(parents=True)
    (repo / "b").mkdir()
    (repo / "a/Same.kt").write_text("one\ntwo\nthree\n")
    (repo / "b/Same.kt").write_text("x\n")
    (repo / "Only.kt").write_text("l1\nl2\nl3\nl4\n")
    (repo / "Key.kt").write_text('val password = "abcdefghijklmnop"\n')
    (repo / "Pem.kt").write_text("before\n-----BEGIN PRIVATE KEY-----\n" + "MIIEsecretbody\n" * 50 + "-----END PRIVATE KEY-----\nafter\n")
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x", "PATH": os.environ["PATH"], "HOME": str(TMP)}
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "one"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, env=env, capture_output=True, text=True).stdout.strip()
    assert ft.resolve_path(repo, sha, "Same.kt") is None  # ambiguous: two files share the basename
    assert ft.resolve_path(repo, sha, "Only.kt") == "Only.kt"
    assert ft.resolve_path(repo, sha, "Missing.kt") is None
    assert ft.resolve_path(repo, sha, "a/Same.kt") == "a/Same.kt"
    now = ft.datetime.now(ft.timezone.utc)
    b = ft.blame(repo, sha, "Only.kt", 2, 3, {sha}, now)
    assert b["lines"] == 2 and b["written_in_this_change"] == 1.0 and b["median_age_days"] == 0, b
    assert ft.hunk(repo, sha, "Only.kt", 2, 2, context=1) == "1: l1\n2: l2\n3: l3"
    ambiguous = {**finding("F1", "LOW", "x"), "locations": [("Same.kt", 1, 1)]}
    state = ft.finding_state(ambiguous, [], repo, sha, {sha}, now)
    assert state["blame"] is None and state["hunk"] == "" and "ambiguous" in state["state_error"], state
    missing = {**finding("F2", "LOW", "x"), "locations": [("Only.kt", 40, 41)]}
    state = ft.finding_state(missing, [], repo, sha, {sha}, now)
    assert state["blame"] is None and "unreadable" in state["state_error"], state
    good = {**finding("F3", "LOW", "x"), "locations": [("Only.kt", 1, 2)]}
    state = ft.finding_state(good, [], repo, sha, {sha}, now)
    assert state["state_error"] is None and state["blame"]["lines"] == 2 and state["hunk"].startswith("1: l1"), state
    assert ft.finding_state(finding("F4", "LOW", "x"), [], repo, sha, {sha}, now)["state_error"] == "no location cited"
    keyed = {**finding("F5", "LOW", "x"), "locations": [("Key.kt", 1, 1)]}
    assert "abcdefghijklmnop" not in ft.finding_state(keyed, [], repo, sha, {sha}, now)["hunk"]
    in_key = ft.finding_state({**finding("F6", "LOW", "x"), "locations": [("Pem.kt", 30, 30)]}, [], repo, sha, {sha}, now)["hunk"]
    assert "MIIE" not in in_key and in_key.startswith("15: [REDACTED]"), in_key  # the cited window sits wholly inside the key
    assert ft.hunk(repo, sha, "Pem.kt", 54, 54, context=0) == "54: after"  # line numbers hold after the block


def test_grades_five_findings_two_duplicates_one_pre_existing() -> None:
    prior = [finding("P1", "HIGH", "reject() loses the audit row"), finding("P2", "LOW", "typo in spec")]
    fs = [finding(f"F{i}", s, t) for i, (s, t) in enumerate([
        ("HIGH", "reject() still loses the audit row"), ("LOW", "spec typo remains"), ("MEDIUM", "old log line leaks the throwable"),
        ("MEDIUM", "missing assertion in fallback test"), ("HIGH", "new 500 on GET /withdrawable")], 1)]
    answers({
        "F1": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.95, "severity": 2, "fix_is_mechanical": 0.2},
        "F2": {"introduced_by_this_diff": 0.8, "duplicate_of_prior_round": 0.9, "severity": 0, "fix_is_mechanical": 0.95},
        "F3": {"introduced_by_this_diff": 0.05, "duplicate_of_prior_round": 0.1, "severity": 1, "fix_is_mechanical": 0.9},
        "F4": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.2, "severity": 1, "fix_is_mechanical": 0.9},
        "F5": {"introduced_by_this_diff": 0.95, "duplicate_of_prior_round": 0.02, "severity": 2, "fix_is_mechanical": 0.3},
        "round": {"round_materially_same_as_previous": 0.3},
        "keystone": "F5",
    })
    res = ft.grade_round(fs, prior)
    g = {x["id"]: x for x in res["findings"]}
    assert [x["id"] for x in res["findings"] if x["duplicate"]] == ["F1", "F2"]
    # no fixture row cites a location, so there is no blame evidence and nothing may be called pre-existing
    assert [x["id"] for x in res["findings"] if x["pre_existing"]] == [] and not any(x["noted_not_blocking"] for x in res["findings"])
    assert all(x["blame"] is None and x["state_error"] == "no location cited" for x in res["findings"])
    f3 = {"introduced_by_this_diff": {"noul": 0.05}, "duplicate_of_prior_round": {"noul": 0.1}, "severity": {"score": 1}, "fix_is_mechanical": {"noul": 0.9}}
    assert ft.label(f3, has_blame=True)["pre_existing"] is True and ft.label(f3, has_blame=True)["noted_not_blocking"] is True
    assert ft.label(f3, has_blame=False)["pre_existing"] is False
    assert [x["id"] for x in res["findings"] if x["mechanical"]] == ["F2", "F3", "F4"]
    assert g["F1"]["severity"] == "HIGH" and g["F1"]["severity_jev"] == "HIGH" and g["F3"]["severity_jev"] == "MEDIUM"
    assert res["keystone"] == "F5" and res["same_as_previous_p"] == 0.3 and res["converged"] is False
    assert res["calls"] == 7 and res["input_tokens"] == 70, res


def test_convergence_over_two_rounds() -> None:
    r1 = [finding("F1", "HIGH", "reject() loses the audit row"), finding("F2", "MEDIUM", "no fallback test")]
    r2 = [finding("G1", "MEDIUM", "fallback test still thin"), finding("G2", "LOW", "comment wording")]
    answers({
        "F1": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.0, "severity": 2, "fix_is_mechanical": 0.1},
        "F2": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.0, "severity": 1, "fix_is_mechanical": 0.8},
        "G1": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.9, "severity": 1, "fix_is_mechanical": 0.9},
        "G2": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.1, "severity": 0, "fix_is_mechanical": 0.95},
        "round": {"round_materially_same_as_previous": 0.9},
        "keystone": "F1",
    })
    first = ft.grade_round(r1, [])
    assert first["same_as_previous_p"] is None and first["converged"] is False and first["calls"] == 3
    second = ft.grade_round(r2, r1)
    assert second["converged"] is True, second
    # a new HIGH in the round blocks convergence even when the round reads as "the same"
    answers({**json.loads((TMP / "answers.json").read_text()), "G2": {"introduced_by_this_diff": 0.9, "duplicate_of_prior_round": 0.1, "severity": 2, "fix_is_mechanical": 0.2}})
    assert ft.grade_round(r2, r1)["converged"] is False
    # the same new HIGH, once the skeptic refuted it, no longer keeps the loop open
    r2[1]["verdict"] = "REFUTED"
    assert ft.grade_round(r2, r1)["converged"] is True
    assert ft.converged(0.84, []) is False and ft.converged(0.85, []) is True


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
