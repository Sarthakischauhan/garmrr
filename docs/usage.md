# Using garmrr

What garmrr does on a pull request and how to control it. To run your own, see [Setup](setup.md).

## When it reviews

Open a pull request or push a commit. garmrr reviews it when it is opened, reopened, marked ready for review or gets new commits.

- Drafts wait until they are ready.
- "The team" below means people GitHub reports as OWNER, MEMBER or COLLABORATOR. A pull request from anyone else, including bots, is reviewed only after someone on the team comments `/garmrr`, once per command.

## Commands

Only the team can give commands. Start a pull request comment, or a reply to a finding, with one.

| Command | Also | What it does |
| --- | --- | --- |
| `/garmrr` or `/garmrr review` | `fetch` | Review now. If this commit was already reviewed, the whole pull request is reviewed again |
| `/garmrr full` | `sniff` | Review the whole pull request |
| `/garmrr pause` | `sit` | Stop automatic reviews here. Review commands still work |
| `/garmrr resume` | `walk` | Start them again |
| `/garmrr help` | `speak` | List the commands |

`review`, `full`, `pause` and `resume` can have more words after them. The others are commands only on their own, so `@garmrr help me understand this` and `@garmrr walk me through it` are requests.

Say what to look at after `review` or `full`, such as `/garmrr review the error handling`. That does not change what counts as a bug. garmrr reviews, and then replies to you.

`@garmrr` works in place of `/garmrr`.

garmrr reacts with 👀 when it picks up a command and swaps it for 🎉 when it is done. 🎉 only means finished, not that the code is fine: the overview says that. If new commits interrupt the review, 👀 stays until the next one is posted. For commands in the main conversation this needs the Issues write permission.

## New commits

The same agent wakes up and goes on from what it knew: what it reported, what it dropped and why, and what it traced. It gets the diffs of the files touched since the last reviewed commit and can open the others. The details say `changed since <sha>`. After a force push, or if GitHub cannot compare the commits, the whole pull request is reviewed again. A finding that was already posted on a file is not repeated, even if the code has moved.

## Ask it anything

Mention `@garmrr` anywhere in a comment, or reply to one of its findings. It works in the main conversation, in any thread on the code, and on drafts and closed pull requests.

| You say | What it does |
| --- | --- |
| `@garmrr does this break old clients?` | Follows the callers and tells you |
| `why?` under a finding | Checks its finding again, and says so if it was wrong |
| `Not sure about this lock, @garmrr can you write a test for it?` | Writes one, runs it in the sandbox and shows you both |
| `@garmrr check the retries again` | Checks that part, posts any bug on its line and tells you how it went |
| `@garmrr can you go over all of this again` | Reviews the whole pull request and updates the verdict |

It is the same agent that reviews, and it goes on from its earlier work on the pull request. It decides what your request takes. Most get only a reply, in the thread where you asked. It changes the verdict only after reviewing the whole pull request because you asked, but still comments on a bug that it comes across on an open pull request.

- You can add to a request or correct it while garmrr works, also during an automatic review. It takes that into account from its next step, and answers everything in one reply. A question in another thread waits for its own turn.
- It reads the last 12 comments by the team and itself, so "that" and "why?" work.
- It answers the team, each comment once and for a day after it was written. If it fails three times, it says so.
- It cannot push commits, merge or browse the web.
- A reply that only says "not an issue", "false positive", "won't fix" or "ignore" rejects the finding and gets no answer.
- Links, mentions and HTML in an answer are shown as code or plain text.

## Repository settings

Each repository can have an optional `.garmrr.json` on its base branch.

```json
{
  "automatic": true,
  "exclude": ["generated/*", "*.lock", "vendor/*"],
  "rules": [
    "Flag handlers that acknowledge a job before its database transaction commits.",
    "Flag changes to public event names without a compatibility alias."
  ],
  "path_rules": [
    {"path": "migrations/*", "rules": ["Flag migrations that lock large tables."]}
  ],
  "guidance": ["AGENTS.md", "CLAUDE.md"],
  "min_severity": "medium",
  "approve": true,
  "block": true,
  "labels": ["bug", "enhancement", "documentation"]
}
```

| Key | What it does |
| --- | --- |
| `automatic` | `false` reviews only on command |
| `exclude` | Files to leave out. Case-sensitive patterns on the path from the root, where `*` also matches `/` |
| `rules` | What to look for |
| `path_rules` | Up to 30 sets of rules that apply only when a matching file changed |
| `guidance` | Up to ten files from the base branch to review against, 8,000 characters in total. `AGENTS.md` and `CLAUDE.md` unless you set it. `[]` turns it off |
| `min_severity` | `high` drops medium findings |
| `approve`, `block`, `labels` | Off unless you set them. See [below](#verdicts-and-labels) |

The file can be up to 12 KB. A mistake in it stops the review.

## Profiles

What garmrr is told has two parts. The base prompt is the job: how to look, what to report, how to hand in a review and which rules always hold. It is the same for every agent and a repository cannot change it. A profile is who does the job: what it cares about, how it works and how it writes.

garmrr brings three profiles:

| Profile | What it does |
| --- | --- |
| `reviewer` | Leads every review and writes it: a sentence or two, then a list, table or code block if it shows more |
| `scout` | Reads a large or unfamiliar area |
| `health` | Looks after the structure: names, where files live, imports between packages, and patterns such as factories. It needs a written rule or two places that keep the pattern, so taste does not count |

Add your own in `.agents/profiles/` on the base branch, one YAML file each. A file with the name of a built-in one changes it: what you leave out stays as it was.

```yaml
# .agents/profiles/migrations.yaml
description: Knows our database. Use it when a migration or a query changes
effort: high
instructions: |
  You have run this database for years. Every table over a million rows needs an online migration.
  Look for locks, for code that runs before the migration has, and for a way back.
```

The reviewer sees the description of each profile and decides whether it needs help, so a small change may use none. It can also brief a helper without any profile. To change how garmrr reviews and writes, put your own `instructions` in a `reviewer.yaml`. They replace the ones it came with, its way of writing included. Leave `instructions` out to keep both. This one only adds a skill and a service:

```yaml
# .agents/profiles/reviewer.yaml
skills: [security-audit, our-migrations]
mcp: [context7]
```

| Field | What it does |
| --- | --- |
| `instructions` | Who the agent is, what it cares about and how it writes. Required, unless you change a built-in profile |
| `description` | When to ask it. Without one, the first line of the instructions |
| `tools` | Only these, out of `bash`, `read_file`, `search_code`, `git_history`, `read_diff`, `spawn_agent` and `codemode`. `read_diff` is always there |
| `skills` | Up to ten [skills](#skills) it can open |
| `mcp` | Up to ten [outside services](#outside-services) it can read from |
| `effort` | `minimal`, `low`, `medium`, `high` or `xhigh` |
| `model` | Such as `openai:gpt-5.4`. Used only if whoever runs garmrr lists it under `profile_models` in the [run policy](architecture.md#run-policy) |
| `wakes` | The events that wake it, which makes it a [little agent](#little-agents) |
| `face` | The emoji in front of its name when it posts |
| `name` | Optional. Must match the file name |

- A profile adds to the rules of a review and cannot remove them. What counts as a bug and the verdict stay the same.
- The base branch decides, so a pull request that edits a profile is still reviewed by the old one.
- A file with a mistake is left out. So is a second file with the same name (`sql.yaml` and `sql.yml`) and any after the first 20. The details say why, and that review does not approve.
- A Symphony agent profile works here if its `tools` have the names above. Symphony does not know `description`, `effort`, `skills`, `mcp`, `wakes` and `face` yet.

### Little agents

A profile that names an event under `wakes` is an agent of its own. It does not help the reviewer. It sleeps until the event, does one job and may leave one comment.

```yaml
# .agents/profiles/docs.yaml
face: 🦫
wakes: [merged]
effort: low
instructions: |
  You look after the documentation. When a change is merged, find sentences that it made wrong.
  Name the file and line, and show the sentence as it should be.
```

- `merged` is the only event so far. garmrr already hears it, so the GitHub App needs no new permission.
- It says something only through its `say` tool. If nobody has to act, it stays silent and nothing is posted.
- It cannot approve, block, label, push or merge. If it is woken again, it edits its comment.
- It starts from the base branch, so a pull request cannot add an agent that runs on itself.
- `/garmrr pause` keeps it asleep on that pull request. `automatic` does not, because the file is how you turn it on.
- Each one costs a model run for every event. The `events` part of the [run policy](architecture.md#run-policy) limits how many wake, their turns and their time.

garmrr keeps [one for its own documentation](../.agents/profiles/docs.yaml). Copy it to try it.

### Skills

A skill is a `SKILL.md` that says how to do one job, in the [Agent Skills](https://agentskills.io) format. Put it in `.agents/skills/NAME/` on the base branch and name it in a profile:

```yaml
# .agents/profiles/billing.yaml
description: Knows how money moves here. Use it when a change touches billing or refunds
skills: [ledger-rules]
instructions: |
  You run our ledger. Follow each amount from the request to the row it ends up in.
```

The agent sees the name and description of its skills and opens one when the job comes up, so an unused skill costs almost nothing. Scripts and other files next to the `SKILL.md` can be read, and run in the sandbox. To give the lead a skill, name it in your `reviewer.yaml`. It already has `security-audit`, which garmrr brings. A skill of yours with that name replaces it.

A skill that is missing or has a mistake is left out. The details say why, and that review does not approve. A text can be up to 30,000 characters.

### Outside services

A profile can look things up over [MCP](https://modelcontextprotocol.io), such as an error tracker or your documentation. Whoever runs garmrr sets up the servers in the [run policy](architecture.md#run-policy), with the tools that may be called:

```yaml
# runs.yaml
mcp:
  context7: {url: "https://mcp.context7.com/mcp", tools: [resolve-library-id, query-docs]}  # Library docs, no key needed
  sentry: {url: "https://mcp.example.com/mcp", key: SENTRY_MCP_TOKEN, tools: [search_issues]}
```

Then a profile names the ones it needs: `mcp: [sentry]`. No other profile can call them.

- `key` is the name of the environment variable with the bearer token, never the token. It ends in `_KEY`, `_TOKEN` or `_SECRET`, so garmrr masks its value in everything it posts. With Docker Compose, add the variable to `environment` in `compose.yaml`.
- List only tools that read. A tool that its server marks as one that writes is left out even if you list it.
- Every repository that garmrr reviews can name every server you set up.
- The text of a pull request can try to make the agent send something to a server. Set up only servers that may see your code.
- Only servers over HTTPS work, without a sign-in page. A server that does not answer within a minute is skipped and the review goes on.

### Downloads

By default the sandbox has no network, so a test whose packages are missing cannot run. Whoever runs garmrr can list hosts that a Fly Sprite may download from:

```yaml
# runs.yaml
sandbox:
  hosts: [pypi.org, files.pythonhosted.org, registry.npmjs.org]
```

The agent then installs what it needs itself. The hosts open once the clone token is gone, and Fly lets only `GET` and `HEAD` through, so code cannot be uploaded to them. A URL can still carry a little text, so list package registries and not sites where a stranger can read the requests. Installing from a git repository does not work. Run `garmrr sandbox-check` after a change. It tries every host except wildcards such as `*.npmjs.org`. Docker sandboxes never have a network.

To read a web page or the documentation of a library, use an [outside service](#outside-services) instead.

**About this review** names every profile that was asked, and `helper` for one without a profile.

## Verdicts and labels

Every review says whether the pull request looks safe to merge. Fixed rules decide from the open findings, not the model.

| Verdict | When | GitHub review |
| --- | --- | --- |
| All clear, safe to merge | Every changed file was reviewed with repository tools and no finding is open | Approves with `"approve": true` |
| Open bugs, your call | Only medium findings are open | Comment |
| Open bugs to fix before merging | A high finding is open | Requests changes with `"block": true` |
| Some of this went unchecked | Files were excluded or skipped, a limit was hit, or tools were unavailable. A changed binary other than an image counts as skipped | Comment |

**Open findings** count until they are closed. garmrr checks them again on every new commit and closes one as:

- **Fixed**, if code changed since and that stopped the bug. The reply shows the commit, the changed lines and the reason. If only the indentation changed, it leaves the finding to you.
- **Withdrawn**, if the finding was wrong. The reply says what convinced it, including your argument if that did it.

Either way it resolves the conversation, which needs the Contents write permission. The overview lists everything the review closed.

**To close one yourself**, resolve the conversation or reply "false positive". The overview and the approval follow within about a minute, without a new review. Reopening the conversation brings the finding back. A 👎 (needs write access) counts too, but GitHub does not announce reactions, so comment `/garmrr` after it.

**Approvals** go only to pull requests from the team and cover one commit. garmrr withdraws an approval when new commits arrive, and a block once no high finding is open. If GitHub refuses, the job fails and is tried again. To close that gap, turn on **Dismiss stale approvals** in branch protection. A model reads the pull request, so keep a human approval on sensitive branches.

After an incomplete review, `/garmrr full` checks everything again.

**Labels:** garmrr adds up to three labels that the repository already has, when it reviewed the whole pull request without skipping anything. Give a list of allowed names, or `true` for any. Use a list if a label starts automation.

## What a review looks like

- **One overview comment**, edited by every review: the verdict, garmrr's own take on the change, and every open finding. Commit, coverage, model, tokens and cost are folded under **About this review**. GitHub does not notify anyone about edits.
  - The cost is for the whole pull request so far: every review, question and helper. The line below it says what the last review used. Thinking counts as output.
  - The cost is an estimate from the list prices that ship with Symphony, not your bill. It leaves out sandboxes and model calls that were cut off and tried again. A model without a known price, such as one behind a gateway, shows tokens only and is missing from the total.
- **One comment per finding**, all posted when the review is done. Each sits on the changed line, with its severity and the model that found it.
- **A suggestion you can commit** when the fix fits in up to 20 added lines. garmrr does not test it.
- **A GitHub review** carries new comments, an approval or a block.

## For coding agents

The `garmrr-reviews` skill teaches an agent to open a pull request, wait for garmrr in the background and act on what it finds. Add it to any repository where garmrr is installed:

```sh
npx skills add Sarthakischauhan/garmrr --skill garmrr-reviews
```

Or copy [the folder](../.agents/skills/garmrr-reviews) to `.agents/skills/`, or to `.claude/skills/` for Claude Code. Its script needs Python 3.9 and a signed-in GitHub CLI, only reads, and tells the agent when the verdict on the newest commit is in.

## Learning

Before each review garmrr reads how people responded to its findings on that pull request:

- 👎 or 😕 from anyone, or a reply such as "false positive" from the team: rejected.
- 👍, ❤️ or 🎉 from anyone: accepted. If there is both, rejected wins.

This only teaches garmrr what to stop repeating. Closing a finding with 👎 needs write access.

The 15 most recent rejected findings of the repository go to the model, so that it stops repeating them. If GitHub does not return this feedback, the review goes on without it.
