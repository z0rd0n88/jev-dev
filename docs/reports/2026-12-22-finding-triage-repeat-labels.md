# Finding triage: a second labeled set, with 58 repeats

**Date:** 2026-12-22. **Status:** labels only. Jev has not graded these rows, so no threshold changes here.

The [first calibration](2026-10-31-finding-triage-calibration.md) had two true repeats, too few to judge `duplicate_of_prior_round`. This repo's own pull requests hold the review loops it was missing: #12, #58 and #63 each had three Multi-Agent Review rounds.

## The set

| PR | Round | Findings | Repeat | Follow-on | New | Unsure |
|---|---|---|---|---|---|---|
| 12 | 2 | 5 | 3 | 2 | 0 | 0 |
| 12 | 3 | 5 | 1 | 1 | 3 | 0 |
| 58 | 2 | 27 | 5 | 14 | 8 | 0 |
| 58 | 3 | 27 | 5 | 16 | 6 | 4 |
| 63 | 2 | 49 | 17 | 26 | 6 | 9 |
| 63 | 3 | 45 | 27 | 12 | 6 | 5 |
| **Total** | | **158** | **58** | **71** | **29** | **18** |

- **Repeat:** the same defect as a prior-round finding, at the same or more sites with the same cause. A fix that left part of a defect open counts.
- **Follow-on:** a new defect about a prior subject, such as one the fix created or a weak test for it.
- **Unsure:** a second annotator could fairly disagree. The report prints the 0.5 cut again without these rows.

The labels were written before any Jev score existed for these rows, and the question was worded on other data. This is therefore the first set the question can fail on.

## What the labels show without Jev

- Comparing titles finds 11 of the 58 repeats, with no false alarms. That is the baseline Jev has to beat.
- 71 of 158 findings are follow-ons. A triage step that treats these as repeats would hide defects the fix created.

## Limits

- One annotator (Claude) read each finding's title, location and first line, not the code.
- 17 repeats say "prior" in their title, because the reviewer named the earlier finding. They are easier than the rest.
- PR 12's rounds two and three are cut short. Each quotes a private-key header with no end marker, and the strict redactor hides everything after it. The builder now prints `CUT SHORT` when this happens.
- PR 63's first round was reviewed at a commit that was later rebased away, so its 32 rows have no code. Eleven rows in other rounds have none either.
- `introduced_by_this_diff` stays untestable: 202 of the 215 rows with readable blame cite lines the PR wrote.
- All three PRs are about redaction or this tool. A result here may not carry over to other code.

## Grade it

This needs a Jev key and makes about 270 calls. At the first run's rate that costs about $0.03.

```bash
git fetch origin pull/12/head pull/58/head pull/63/head
python3 corpus_findings.py --repo-slug z0rd0n88/jev-dev --checkout . --pr 12 --pr 58 --pr 63 --no-transcripts --out .local/corpus-jev-dev.jsonl
bash with_jev_key.sh python3 calibrate_findings.py --corpus .local/corpus-jev-dev.jsonl --checkout . --out .local/calibration-jev-dev.jsonl
```

Read the `duplicate_of_prior_round` block first. The bar from the ideas document is precision above 0.85. Choose a threshold on one PR and check it on the others, because rows from one PR share a subject.
