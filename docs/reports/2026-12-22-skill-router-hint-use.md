# How often the skill router hook's hints are followed

**Date:** 2026-12-22. **Issue:** [jev-dev#92](https://github.com/z0rd0n88/jev-dev/issues/92). **Scope:** 1,302 logged prompts, 2026-12-01T03:26:03Z to 2026-12-14T07:23:40Z, when every prompt was still routed. Host Claude, router `category-nogate-v2`, roster mode `library`, roster hashes `748edd99b24d` (489 rows), `9c3e0f95ba41` (574) and `4dd42e2d2984` (237); 2 rows failed. The log does not record the model of the session that got the hint.

## Result

Hints on text the user typed were followed 25 times in 330. Hints on everything else were followed once in 299. Both counts pool three roster snapshots; the split is below.

| Kind of prompt | Prompts | Hints | Followed | Already loaded | Ignored | Unmatched | Followed, of matched |
|---|---|---|---|---|---|---|---|
| Typed, 20+ characters | 435 | 263 | 21 | 7 | 220 | 15 | 8.5% |
| Typed, under 20 | 281 | 82 | 4 | 7 | 71 | 0 | 4.9% |
| Scripted "Rank jobs." | 188 | 33 | 0 | 0 | 33 | 0 | 0.0% |
| Task notification | 188 | 115 | 0 | 15 | 100 | 0 | 0.0% |
| Agent message | 164 | 129 | 1 | 42 | 86 | 0 | 0.8% |
| Slash command | 37 | 15 | 0 | 0 | 15 | 0 | 0.0% |
| Message from another session | 5 | 3 | 0 | 0 | 3 | 0 | 0.0% |
| Child-session status | 4 | 4 | 0 | 0 | 4 | 0 | 0.0% |

| Typed characters | Prompts | Hints | Followed | Followed, of matched |
|---|---|---|---|---|
| 1 to 9 | 120 | 21 | 2 | 9.5% |
| 10 to 14 | 88 | 35 | 1 | 2.9% |
| 15 to 19 | 73 | 26 | 1 | 3.8% |
| 20 to 24 | 25 | 8 | 3 | 37.5% |
| 25 to 34 | 39 | 19 | 2 | 10.5% |
| 35 to 49 | 64 | 38 | 4 | 11.1% |
| 50 to 99 | 109 | 51 | 4 | 7.8% |
| 100+ | 198 | 147 | 8 | 6.0% |

The two tables above pool three roster snapshots, because single bands are too small to split. By snapshot, followed of matched hints:

| Roster | Typed, 20+ | Typed, under 20 | Agent message | Task notification | Slash command | "Rank jobs." |
|---|---|---|---|---|---|---|
| `748edd99b24d` | 9 of 83 | 1 of 30 | 0 of 38 | 0 of 39 | no hints | no hints |
| `9c3e0f95ba41` | 11 of 122 | 2 of 34 | 1 of 77 | 0 of 43 | 0 of 15 | no hints |
| `4dd42e2d2984` | 1 of 43 | 1 of 18 | 0 of 14 | 0 of 33 | no hints | 0 of 33 |

Untyped prompts get the same answer in every snapshot. Typed ones vary, so do not read the pooled 8% as a stable rate.

## Decisions (2026-12-22)

1. **Route typed text only, on every host.** Agent messages gave 1 followed hint in 129, a `finding-fixer` hint; that skill was hinted 21 times on them. No Codex prompt has been logged, so Codex follows the same rule until there is data.
2. **Cutoff 20, down from 25.** The 25 cutoff dropped 7 followed hints of 90. Three of the 7 were 20 to 24 characters, and that band adds about 25 calls in two weeks. Eight hints is thin evidence, so check it again.
3. **Skip slash commands.** They already name what to run. A prompt that opens with a path is still routed, except a one-part path such as `/data` or `/Makefile`; the usual top-level folders and names with an extension are routed.
4. **"Rank jobs." is fixed in its caller.** `vista_wyd.py` in vista-root sends it. It was 63% of spend ($0.41 of $0.66). Its ranking run now passes `--setting-sources project` ([vista-root#51](https://github.com/VistaMarkets/vista-root/pull/51), merged 2026-12-22), as its publish run already did: before that, none of 86 publish transcripts showed a prompt hook, and all 80 ranking ones did.

## Method

`python3 measure_hint_use.py` prints the counts above from the local log and transcripts. It labels every hint, not a sample:

- **Followed:** before the next prompt, a Skill call for the hinted skill, or a tool call other than an edit that names the skill's file. Library mode gives a path, so reading the file counts.
- **Already loaded:** not followed, and the skill was loaded earlier in the session.
- **Ignored:** neither. **Unmatched:** the hint was not found in a transcript.

Checks made by hand: the log reproduces the issue's 86 hints in 309 short prompts, 41 with fit 0.8 or more. All 26 followed hints were read. Two of the 18 on prompts of 25 or more characters are doubtful: one is a `wc -c` over several skill files, the other a load 24 tool calls after the hint. Only 2 ignored hints were followed later in the session.

## Limits

- **Followed does not mean caused.** Before the router existed, 15 of 131 short prompts that said "merge" loaded `pr-merge-cleanup` with no hint. With the hint it was 5 of 20. Both counts leave out sessions that had already loaded it.
- **Followed does not mean useful,** and ignored does not mean wrong. Nobody judged whether each hint fit its task.
- **Often no tool call followed at all.** That was so for 68 of 129 agent-message hints, all 33 "Rank jobs." hints and 15 of 115 task-notification hints, against 26 of 330 matched hints on typed text. Some of those agents replied in text only, and others were cut off by the next message, so the rates for untyped prompts mix hints that were passed over with hints there was no time to follow.
- **"Typed" includes some scripted prompts.** 38 hints were for `big-next-job`, mostly unattended runs, and 1 was followed.
- Raw text was found for 1,087 of 1,302 prompts. The rest were classed from the log's 500-character copy.
- Skipped rows show how many prompts were skipped and how long they were, not which hint was lost. Trying a lower cutoff means routing those prompts again.
