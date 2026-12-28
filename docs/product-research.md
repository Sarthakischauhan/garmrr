# What should Garmrr build next?

Checked 2026-12-26. These are proposals. The [commitments](product.md) are separate.

**First, test whether maintainers can tell what Garmrr is reviewing.** A maintainer
asked for a cross-PR view. That is one signal. We have no frequency or time-saved
baseline. The current [command reactions](usage.md#commands) show progress on a
single PR, and interrupted reviews can leave the eyes reaction in place. A maintainer
looking across repositories still has to piece together which commit is active.

## Market evidence

| Public source | Observation | Implication for Garmrr |
| --- | --- | --- |
| [Graphite inbox](https://graphite.com/docs/use-pr-inbox) | Groups PRs by what needs attention. | Test a single view of active and stalled reviews before building a general PR inbox. |
| [CodeRabbit](https://docs.coderabbit.ai/) | Prioritizes a queue by value and risk and offers running-app tests. | Show reliable state first. Ranking would need an explanation and evidence that users trust it. |
| [Kodus](https://docs.kodus.io/en/cookbook/kodus-sprint-workflow) | Checks implementation against a linked task. | Try explicit acceptance examples on historical PRs before adding tracker permissions. |
| [Greptile v6](https://www.greptile.com/blog/greptile-v6), released 2026-12-23 | Combines multiple models. Its benchmark numbers are vendor claims. | Compare on the same cases and budget before adding another pass. |

The first three sources describe capabilities. No release date is inferred.

## Proposed experiment A — Review status

When an operator checks several PRs, show which head is actively being reviewed,
which work needs attention and when the status was last confirmed. Start with a
read-only prototype using recorded events. No new dashboard service, priority
score, cancel button or automatic retry in this experiment.

- With two PRs in flight, show the correct repo, number and short SHA for each.
  Duplicate delivery must not create a second active row for the same attempt.
- After a new push, a late completion for the old SHA cannot mark the new one done.
- After lease expiry or missing telemetry, show stale or unknown. Never infer queue
  position from a lease. Show queued only with evidence of enqueue.
- Restrict the view to repositories the viewer can access. Keep code and logs out.

Compare the prototype with today's GitHub flow on ten timed status lookups covering
retries, superseded heads and worker loss. Proposed bar: halve median lookup time
with zero stale heads reported as active and no extra model calls. Stop if users
already answer reliably from GitHub or state cannot be proven. The strongest
objection is that a per-PR check with better status may solve the whole problem.

## Next if evidence changes

**B — Requirements coverage.** If disputed findings recur, replay accepted and rejected
examples with explicit criteria. Measure incorrect objections removed and real bugs
lost. Keep results advisory until exceptions can be distinguished reliably.

**C — Keep the current reviewer.** Prefer this over a default second model unless
a cost-matched replay shows additional verified severe findings without increasing
false positives. Published vendor recall alone cannot answer that question.
