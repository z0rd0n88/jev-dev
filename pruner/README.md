# jev-pruner

Runtime copy of [`tamaratran/jev-pruner`](https://github.com/tamaratran/jev-pruner) at commit `edbc60262a5edc07e18d646c1a3f8a9f0ae868c5` (MIT, see `LICENSE`). Usage is in the JevDev `README.md`. Compare against that exact commit and re-run the security review before taking any upstream change.

## Kept from upstream

`hooks/fast-jev-output.ts`, `src/jev.ts`, `src/output.ts`, `src/retention.ts`, `src/secrets.ts`, `.claude-plugin/plugin.json`, and the tests in `tests/` for that code. Upstream's Codex wrapper, evals, training, demo, login skills, and npm packaging are not here.

## Changed from upstream

| Change | Where | Review item |
|---|---|---|
| Hardcoded the OpenRouter URL and `jev-latest`; removed the `baseUrl`, `apiKey`, and `model` options | `src/jev.ts`, `.claude-plugin/plugin.json` | HIGH-4 |
| Key comes from `with_jev_key.sh` in an empty environment with `HOME` from the passwd file, and must start with `sk-or-` | `hooks/fast-jev-output.ts` | HIGH-4, H-1 |
| A secret in the command or output skips scoring and archiving | `hooks/fast-jev-output.ts` | HIGH-1 |
| Detector uses `redaction.py`'s patterns, plus a bare PEM header, a token as a URL's user name, wallet keys, more key names and token prefixes, and a quoted flag value | `src/secrets.ts` | HIGH-2, S-1 |
| Closed the misses this file used to list: seed phrases, byte-array and bare 64-hex and 128-hex keys, Discord tokens, tuple, `=>`, XML, `%3D` and space-separated values, `AUTH=`, `/proc/*/environ`, and `ps` with `e` in any option group that has no dash (`ps e`, `ps axeo pid`, `ps -o … e`); also tokens right after an escaped `\n`, and the shapes `redaction.py` had gained since the copy | `src/secrets.ts`, `hooks/fast-jev-output.ts` | secret filter 2026-12-22 |
| The archive folder check reads `$.fs.stat`'s `kind` as `dir`, the value the engine returns. It compared with `directory`, so output under the inline cap was never trimmed (`no_archive_dir`) | `hooks/fast-jev-output.ts`, `tests/hook.test.ts` | live notice 2026-12-22 |
| Removed conversation history; leading injected tag blocks are stripped, a message with a secret in its first 4,000 characters is dropped, and the rest are clipped to 500 | `src/output.ts`, `hooks/fast-jev-output.ts` | HIGH-3 |
| Replaced `\s*` after `^` with `[ \t]*`; rewrote the four quadratic retention patterns; added a 1,000,000-character cap and a 60 s scoring budget | `src/retention.ts`, `hooks/fast-jev-output.ts` | MEDIUM-1, M-1 |
| Protected `fatal:`, `command not found`, `No such file or directory`, and `denied`, `refused` or `timed out` at a line's end | `src/retention.ts` | M-4 |
| Archive moved out of the project to `pruner/` under the passwd home's `.local/state/jevdev/`; refuses a symlinked state dir; rejects unsafe tool ids | `hooks/fast-jev-output.ts` | MEDIUM-3 |
| Diagnostics on and written to the debug log; failures log their HTTP status; the first failure of each kind (no key, no archive folder, hook error) in a session also prints one transcript line | `hooks/fast-jev-output.ts` | MEDIUM-2, M-4 |
| Removed `userConfig`, so a project's `pluginConfigs` cannot change the defaults | `.claude-plugin/plugin.json` | L-3 |
| No scoring request goes out once the 60 s budget has passed | `hooks/fast-jev-output.ts` | L-1 |
| Raised the drop floor from 0.1 to 0.2, calibrated on OpenRouter Jev: stock Jev scores most noise just above 0.1, so upstream's floor dropped almost nothing; needed chunks scored 0.42 or more | `src/retention.ts` | calibration 2026-11-02 |
| Protected test failures (`FAIL`, `not ok`, nonzero failure counts), `make` errors, `npm ERR!`, Rust `error[E...]`, `Failed to`, crashes and resource exhaustion, merge conflicts and rejected pushes | `src/retention.ts` | floor review M1 |
| Kept `stderr` when pruning persisted output: there it holds host notices that are in no file | `hooks/fast-jev-output.ts` | L-3 of the first review |
| Persisted output is trimmed to `persistedMaxChars` (8,000) instead of core's ~2,200-character preview, which no trim fit, so every persisted output was left untrimmed (`budget_unfit`) | `hooks/fast-jev-output.ts` | debug-log audit 2026-11-12 |
| Lowered the inline threshold from 10,000 to 3,000 estimated tokens: core caps inline Bash output at 15,000 characters (about 4,200 tokens), so nothing inline ever reached 10,000 | `src/output.ts` | debug-log audit 2026-11-12 |
| When Jev's kept chunks overflow the persisted-output budget, keep the must-keep chunks (first, last, protected lines and their neighbours) plus the highest-scored rest that fit, unscored last, instead of returning the whole output: core would show only its ~2 KB head preview | `src/output.ts` | live repro 2026-11-12 |
| Tests run on `claude plugin test` through `tests/kit.ts` instead of vitest; removed the tests for history | `tests/` | npm audit |

## What the detector misses

`src/secrets.ts` is a denylist, so an unlisted shape is sent. Known misses:

- A 32-byte base58 key. It has the same shape as every Solana address, so catching it would skip any output that names one.
- A space-separated value under 16 characters or with no digit (`password hunter2`), which reads like prose.
- A seed phrase in capitals, or split by bullets or table bars.
- A key wrapped across lines without a PEM header.
- Any value whose name and shape both look ordinary (`FOO=hunter2`).

These always skip pruning though they are usually harmless: 64 or 128 hex characters not labelled `sha256:` or `sha512:`, 87-88 base58 characters (transaction hashes, bare digests, signatures), 32 or more comma-separated byte values, and 12 or more lowercase words of 3 to 8 letters in a row that are not common English. So does a `ps` command with a word that only looks like an option group holding `e` (`ps -u peter`, `docker compose ps cache`), or with a substitution or an unpaired quote in its arguments and such a word anywhere after it (`ps -p $(pgrep node)`). `compgen -e`, `aws configure list` and `gh auth status` are allowed: they print names or masked values.
