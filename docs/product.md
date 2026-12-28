# Garmrr product decisions

Garmrr helps a maintainer decide whether to merge and an author decide what to fix.
Our bet is that a small number of verifiable findings earns more trust than a long
list of plausible concerns. Prefer showing what happened, what was checked and what
remains uncertain. Keep the self-hosted path practical for a single maintainer.

Every pull request is checked against the commitments below. A rule in [.garmrr.json](../.garmrr.json) tells Garmrr's
reviewer to ask its [product profile](../.agents/profiles/product.yaml), which reads them from the base branch. It does
no research and proposes no features. For those, give an agent this page and ask, for example:

- “What should we build next? Refresh the research and argue against your top pick.”
- “Write acceptance criteria for the first release of review status.”

## Existing commitments

These IDs summarize shipped documentation. The linked sources govern details.
They are not a record of separate approvals.

| ID | User promise | Distinguishing check | Source |
| --- | --- | --- | --- |
| R1 | Maintainers control when reviews run. | Pause stops automatic reviews. A team member can still request one. An outside contributor cannot trigger it by commenting. | [Commands](usage.md#commands) |
| R2 | Silence is insufficient for approval. | A clean but incomplete review cannot approve. A complete clean review can approve only with opt-in. Blocking requires its own opt-in and a high finding. | [Verdicts](usage.md#verdicts-and-labels) |
| R3 | Withdrawn 2026-12-27: garmrr no longer marks a finding as reproduced. The agent says in the comment what it ran and what came out ([decision](https://github.com/Sarthakischauhan/garmrr/pull/71)). | No comment carries a **Reproduced** chip. | [What a review looks like](usage.md#what-a-review-looks-like) |
| R4 | A contributor cannot change the rules judging their own change. | A PR that edits review settings, profiles or their skills is judged under the base policy. | [Profiles](usage.md#profiles) |
| R5 | Work on one PR is serialized. | A second delivery while a lease is held must not start a concurrent review of that PR. | [Architecture](architecture.md) |
| R6 | Feedback has a defined scope. | A rejection can inform future reviews. A reaction from someone without write access cannot itself close a finding. | [Learning](usage.md#learning) |

For a new commitment, record a stable ID, the affected user, observable outcome,
exception, acceptance example and dated maintainer decision link in a merged change.
For a reversal, retain the old ID and link its replacement and migration decision.
An idea, competitor feature or recent implementation alone cannot authorize a change.

## Decide what to build

1. Start with the user's pain. Inspect recent local history, relevant docs, tests,
   eval results and supplied issue or review feedback. Separate observed problems
   from assumptions. Check whether Garmrr already solves them.
2. Refresh the [research brief](product-research.md). Check official changelogs,
   releases and docs for Kodus, CodeRabbit, Graphite and Greptile since the last
   scan. Look for a counterexample outside that group when useful. Record URLs,
   release dates when available and the date checked. Distinguish shipped, preview
   and vendor claims. Undated docs show availability, not novelty. If search fails,
   mark gaps and do not claim a fresh scan.
3. Compare at most three options, including doing nothing. Weigh recurring user
   impact and evidence against false positives, latency, inference cost, permissions
   and operational burden. Name one priority, the strongest objection and what
   would change the decision. No new feature is a valid result.
4. Return a proposed requirement with user and trigger, current failure, desired
   outcome, non-goals, acceptance cases including a failure path, and a success
   measure with a guardrail. Give the smallest experiment and a stop condition.
   Include a dated replacement for changed research entries so a maintainer can
   save it. Never promote proposals automatically.

## Check a change

Resolve the target and head commits. Use their merge base for the diff. Read the
target branch's requirements and linked decisions with git show, including any
newer decisions since divergence. If the target lacks this document, use its
published docs and tests. Identify missing refs or stale evidence explicitly.

Map changed user paths to applicable IDs. Follow one concrete trigger through
old and new code, including the nearest intentional exception. Check tests and
callers. Compare head edits to the requirements as proposed changes. If the target
has moved, distinguish an integration risk from a regression introduced by the PR.

Lead with **compatible**, **breaks a commitment**, **needs a product decision**
or **insufficient evidence**. Give only affected IDs, source and changed lines,
before and after, user impact and a test that distinguishes the two. For an
intentional reversal, identify the migration or owner decision needed. For an
ambiguous promise ask one precise question. Never count a missing roadmap feature
as a regression. Skip market research during a focused compatibility check.
