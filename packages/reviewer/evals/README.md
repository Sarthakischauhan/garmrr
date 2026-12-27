# Evaluation

Replay labeled pull requests through the reviewer, score its findings against known defects and compare runs.

Run these from `packages/reviewer/` after `uv sync --locked --all-extras`, with its `.venv` active.

```sh
# Record model responses once (needs the model key)
python -m evals.replay --mode diff --cassettes evals/cassettes/diff --cassette-mode record --out evals/results/diff.json
# Replay them offline
python -m evals.replay --mode diff --cassettes evals/cassettes/diff --out evals/results/diff.json
# Same cases with the code around them. Set EXECUTION_BACKEND=docker to give the agent a shell
python -m evals.replay --mode tools --cassettes evals/cassettes/tools --cassette-mode record --out evals/results/tools.json
# Per-PR and aggregate differences, missed defects and noise examples
python -m evals.compare evals/results/diff.json evals/results/tools.json
# Score a report again after adding adjudications
python -m evals.grade evals/results/tools.json --write
```

Other options: `--case ID` (repeatable), `--split dev|heldout|all`, `--model`, `--cases DIR`, `--adjudications FILE`, `--price-in` and `--price-out` in USD per million tokens (default 0.25 and 2.0). `--cassette-mode live` calls the model without storing anything. Record and replay need `--cassettes`, and replay is the default so a forgotten flag never spends money. Keep separate cassette folders per mode and model. A replay with a changed prompt, model or input misses its cassette, and the case is reported as an error.

## What a run does

For each case the runner rebuilds what the worker would send: it generates GitHub-style patches, reads `.garmrr.json` and guidance files from the base tree, then calls `garmrr.agent.review_files`. In `--mode tools` it also writes `<SNAPSHOT_ROOT>/<id>/base`, `<id>/head` and `<id>/history.json` into a temporary folder and passes their relative paths as `pr["snapshot"]`. Defects, later fixes and human comments never reach the reviewer. A case that fails is recorded with its error and the run continues.

Each report holds pins (suite hash, case ids, dataset versions, split, model, mode, cassette mode, prompt version, agent and Symphony versions, git commit, limits and prices) and, per case, findings, files sent, skipped and excluded, session stages, tool calls, tokens, cost, elapsed time, errors and grades. The prompt version hashes every string constant in `src/garmrr/agent/prompts/__init__.py`. The suite hash covers the selected case files byte for byte. Replays return instantly, so their latency is the recorded model time.

## Compare two agents

Run the same cases, model and mode from a checkout of each version, then pass both reports to `evals.compare`. It names the two versions. Recording calls the model for every case.

## Case format

One JSON file per case in `cases/`:

```json
{
  "id": "py-return-contract-caller",
  "title": "Return currency with tax rates",
  "body": "PR description as the author wrote it",
  "source": "handmade",
  "split": "dev",
  "base": {"billing/rates.py": "...base content..."},
  "head": {"billing/rates.py": "...head content..."},
  "common": {"billing/invoice.py": "...unchanged file..."},
  "history": [{"sha": "4f1c2a9e", "date": "2026-10-02T10:00:00Z", "message": "...", "files": ["billing/invoice.py"]}],
  "defects": [{"id": "tuple-return", "path": "billing/rates.py", "lines": [11], "root_cause": "...", "description": "..."}],
  "tags": ["python", "cross-file"]
}
```

- `source` is one of `handmade`, `cr-bench`, `swe-prbench`, `symphony` or `garmrr`. Metrics are reported per source and overall.
- `base` and `head` hold files that differ, `common` holds unchanged files shared by both trees. A path missing from head is a deletion. Paths are relative and may not contain `..`.
- `defects` lines are head line numbers on the lines that introduce the defect. For a defect caused by a removed line, use base line numbers and add `"side": "LEFT"`. Clean cases have `"defects": []`.
- `split` is `dev` (default) or `heldout`. Tune prompts with `--split dev` only and report held-out results separately.
- `history` is optional: commits before base, newest first. `origin` is added by the importer with base and head SHAs and the dataset version.

## Grading

A finding matches a defect when the path is the same and its line, or its `start_line` to `line` range, is within two lines of a defect line. Each defect is counted once. Further findings on a matched defect are duplicates. Other findings stay unadjudicated until `adjudications.json` gives a verdict:

```json
[{"case": "docs-only", "path": "README.md", "line": 12, "verdict": "incorrect"}]
```

| Metric | Computed as |
| --- | --- |
| Precision | (matched + adjudicated correct) / (matched + adjudicated correct + adjudicated incorrect). Duplicates and unadjudicated findings are left out and counted separately. |
| Known defect recall | Defects matched / labeled defects, including defects in cases that errored |
| False positives per PR | Adjudicated incorrect findings / reviewed PRs, clean ones included |
| Duplicate rate | Duplicate findings / published findings |
| Median latency | Median per reviewed PR |
| Average cost | Token cost of all cases, including retries and failed cases / reviewed PRs |

Reports also give the number of PRs, clean PRs, errors, defects, findings, adjudicated and unadjudicated findings.

## Handmade suite

| Case | Tags | Expected |
| --- | --- | --- |
| py-return-contract-caller | cross-file, needs-tools | An unchanged caller and its test break after a return contract change |
| py-contract-change-updated | clean, cross-file | Intentional contract change with every caller and test updated |
| ts-guarded-caller | clean, cross-file, guard | The only caller already guards the new undefined result |
| py-pagination-off-by-one | off-by-one | The last page is never exported |
| ts-missing-await | async | Save is not awaited before the refund event |
| py-ack-before-commit | concurrency, ordering, rules | Message acknowledged before the transaction commits |
| py-swallowed-exception | error-handling, heldout | A failed upload deletes the local file |
| docs-only | clean, docs | Documentation only |
| ts-pure-refactor | clean, refactor, heldout | Same totals, same summation order |
| py-config-default-flip | config, cross-file, needs-tools | A default of 0 attempts means jobs never run |
| ts-token-expiry-units | units, heldout | Seconds compared with milliseconds |

## Importing benchmark and Symphony PRs

`evals.import_git` builds a case from a local checkout. It does not use the network, so download and pin datasets first.

```sh
python -m evals.import_git --repo ~/src/symphony --base <base-sha> --head <head-sha> \
  --labels labels/symphony-412.json --source symphony --dataset-version 2026-12-19
```

The labels file is `{"id", "title", "body", "defects": [...], "tags", "split"}`. Only those keys and each defect's `id`, `path`, `lines`, `root_cause` and `description` are copied, so fix commits and review comments in a downloaded label are dropped. Unchanged text files go into `common` (use `--context changed` to keep only changed files for diff-only runs). Binary files and files over `--max-bytes` are left out of both trees. History contains only commits reachable from base.

To pin a dataset, record its release tag or commit as `--dataset-version`, keep the labels file and the importer command next to it, and commit the generated cases. Reports list every `source@version` and the suite hash, so two reports are only comparable when both match. Never change a case in place: add a new id instead.

## Labels from real reviews

`labels.jsonl` has one line for each review that got something wrong: a bug garmrr missed, or a finding that was not a bug. To add lines, react with 👎 on GitHub and then run:

```sh
python -m evals.sync Sarthakischauhan/garmrr Sarthakischauhan/symphony
```

- A 👎 on a finding asks whether the finding is wrong.
- A 👎 on the overview asks what garmrr missed. The overview is rewritten by every review, so the reaction is matched to the last review before it.

Only a yes becomes a label. Other answers are asked again next time, unless the 👎 is removed. Reactions from people without write access are ignored, and private repositories are refused because this file is public.

All labels are then copied to the Langfuse dataset `garmrr-labels`, linked to the review's trace. Edit labels in this file, because the next run overwrites the copy. Run it within 30 days on Langfuse's free plan: after that a 👎 on an overview can no longer be matched, and a finding's label has no model or trace.

It needs `APP_ID`, `BOT_LOGIN`, the app key and the `LANGFUSE_` keys in `.env`, and `LANGFUSE_CAPTURE_CONTENT=true` on the server that wrote the traces.

Each line is a labels object for `evals.import_git`, with these keys added:

| Key | Holds |
| --- | --- |
| `false_alarms` | Findings that were wrong. One that comes back within two lines is graded incorrect, unless an adjudication says otherwise |
| `repo`, `pull`, `base`, `head` | The commits that garmrr reviewed, before any fix |
| `review` | The model, effort, verdict, number of findings and trace |
| `found_by` | Who said so, with a link |
| `confirmed` | Why it is certain: a fix and a test for a miss, the reason for a false alarm |

None of these keys reach the model. `body` does, so it is the description as it was at the time of the review. To turn a line into a case, use its `base` and `head`:

```sh
grep '"id": "garmrr-30-caller-time-counts"' evals/labels.jsonl > /tmp/labels.json
python -m evals.import_git --repo ../.. --base <base> --head <head> --labels /tmp/labels.json --source garmrr
```

A suite made only of mistakes scores garmrr too low, so mix these with other cases.
