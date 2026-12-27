# How garmrr works

What happens to an event, what the agent can reach and where data goes. The [package layout](CONTRIBUTING.md#layout) is in the contributor guide.

## From event to review

1. GitHub calls the Cloudflare Worker, which checks the signature and puts the event on a Queue. The Queue delivers it to `/jobs` on garmrr with a second signature.
2. garmrr claims a 90-second lease for the pull request from a Durable Object and renews it while it works. Only one job per PR runs at a time. A job gets three attempts, or one if the model account is out of quota. Then garmrr says so in a comment on the pull request. See [failure behavior](render.md#failure-behavior-and-limits).
3. The pull request service reads `.garmrr.json` and the [profiles](usage.md#profiles) with their skills from the base branch. It prepares the code when `REPO_TOOLS=true`.
4. The pull request's agent wakes up with [what it remembers](#what-the-agent-remembers) and one message that says what is new: commits to review, something a person asked, or both. It decides itself what to open, run and test. It calls `report` for each bug. `report` checks the changed line, the quoted evidence and earlier comments, and runs the test if there is one. A bug that takes a crash or unlucky timing is medium unless a test reproduced it. A refusal goes back to the agent, which corrects the finding or withdraws it with a reason. `finish` is refused while one is open, and a review that ends with one is never "safe". Refusals are stored in the run report. `finish` hands in the text, the labels, the earlier findings to close and notes for the agent itself. If someone asked something, the last message of the agent is the reply.
5. garmrr filters exact repeats, ranks high severity first and publishes every eligible finding. It checks the head before publication. A running model call can finish after a push. GitHub writes and SQLite commits are separate, so the bot checks for an existing review marker on retry.

## What the agent remembers

There is one agent for each pull request. Commits, commands and comments all wake it the same way, with the same prompt and tools. Only the message differs.

- **Log:** when it stops, garmrr adds everything from that time to a log in the pull request's Durable Object. That includes a run that was cut short by a new push or a limit. Only the job that holds the lease can read or add to it. An entry can contain source, diffs, comments and tool output. It is compressed, not encrypted by garmrr, and deleted after 30 days.
- **Context:** the next time, Symphony starts the session with what the log says, without anything the agent can read again: diffs, files and the output of commands. What stays is what it said, each report with its refusal, what it closed and why, and the notes it left in `finish`. At most `worker.memory_chars` come back, newest first.
- **Sandbox:** new every time. Nothing is kept in it.

Conclusions belong to the commit they were made on, which every entry names. If the log cannot be read, the agent works without it. Runs from the command line have no log.

## What the agent has

Set `REPO_TOOLS=true` to let the reviewer look beyond the patch. How it does that depends on `EXECUTION_BACKEND`.

**With a sandbox** (`sprites` or `docker`) it gets `bash` in a checkout of the pull request, with the base branch in `../base` and recent commits to the changed files in `../history.json`. It can search, run tests and edit the code to try an idea. There is no network and there are no credentials. A Sprite clones the code itself. For Docker, garmrr downloads both commits and copies them in.

**Without one** (`snapshot`) it gets `read_file`, `search_code` and `git_history` over the downloaded commits, and runs nothing. Absolute paths, `..` and symlinks are refused, and files over 1 MB or binary files are skipped. Each result is at most 32,000 bytes. Snapshots are capped at 20,000 files and 300 MB, and garmrr keeps up to 30 per repository.

Either way:

- The message that wakes it holds every diff it has not reviewed yet, up to 800,000 characters (`worker.patch_chars`), and lists the files that did not fit and those it reviewed before. `read_diff` shows the numbered diff of one file. A file whose diff was not opened to the end counts as skipped, so the pull request cannot be approved.
- `spawn_agent` and `message_agent` are Symphony's own subagents. The reviewer briefs a helper on anything it likes, with or without a [profile](usage.md#profiles), waits for it or carries on, and can write to it again. A helper has its own context and the same tools, except `report`, `finish` and these two. It gets half of the time that is left, and none outlives the review. The reviewer decides whether to ask, up to six times (`subagents`).
- `codemode` runs a Python script that the agent wrote, with its other tools as functions, so that it can loop over files, start several helpers at once and read only the result. The agent decides whether to write one. The script runs in [Monty](https://github.com/pydantic/monty) inside garmrr, not in the sandbox, where pull request code could forge its calls. It has no files, network or packages, 10 seconds of its own running time and 64 calls. Its `bash` calls run in the sandbox as usual, `subagents` counts the helpers it starts, and it cannot call `report` or `finish`.
- `skill` opens a [skill](usage.md#skills) that the profile names. The lead and each helper have their own.
- `mcp` asks an [outside service](usage.md#outside-services) that the run policy lists and the profile names. garmrr makes the call, so the sandbox still has no network and the agent never sees the key.
- Files matching `exclude` are in neither the sandbox nor the snapshot.
- Quotes are checked against GitHub or the snapshot, never against the sandbox, so nothing that ran there can change them.
- If the code cannot be prepared, the review falls back to the patches and the details say so.

## The review queue

The Worker also serves the [review queue](queue.md). It is on the Worker because that is always awake, sees every event and already holds the leases, while Render sleeps and can lose its disk. When an event that asks for a review enters the Queue, the Worker notes it at the pull request's Durable Object and removes the note when the event is done. garmrr sends the kind of job and the commit with its lease. The queue joins that with what GitHub shows the signed-in person. Nothing in a review waits for it.

## Limits

- A renamed file without changes counts as reviewed. Other files without a patch are skipped. When a session fills the context of the model, Symphony drops the oldest tool results and keeps the first message.
- Rules live in the tools. `report` refuses a finding unless it sits on a changed line and its quoted evidence matches the source, and tells the agent why. Bugs caused by deleted code are posted on the removed line.
- A test given to `report` runs twice on clean copies of base and the pull request, which undoes what the agent changed in the sandbox. garmrr decides the result from exit codes. A finding is marked reproduced only when the test passes on base and fails on the pull request.
- Everything people write goes through the same queue. The Worker marks it as a `question` (it mentions garmrr) or a `comment` (a reply in a thread). If garmrr is already working on that pull request it is a `steer`: the running job reads it from GitHub and passes it to Symphony's inbox, and the agent gets it at its next turn. The message stays in the queue until the comment is answered. If the agent never saw it, it becomes the next job, so nothing is lost.
- Each event gets three attempts, then garmrr comments that it gave up. If the model account is out of quota, it gives up after one. A new command allows another. SQLite keeps finished commits, the last reviewed commit per PR and answered comments. Base-only changes do not trigger review.
- `src/garmrr/agent/skills/write-review/SKILL.md` tells the agent how to choose the form of a review. `agent/models/markdown.py` keeps it from linking, mentioning or embedding anything.
- garmrr checks the head again before posting. A clean report only describes the reviewed scope. Excluded-only changes are silent.

## Run policy

Set `GARMRR_RUN_CONFIG` to a trusted YAML file or edit [runs.yaml](../src/garmrr/agent/runs.yaml) before building. Restart to apply. A PR cannot supply this policy. The default leaves turns, tokens, calls, total repository output and stage runtime uncapped, but stops the whole PR after `worker.review_seconds` (30 minutes) and posts what was found so far. One model call may take `model_call_seconds` (2 minutes) and is then tried twice more, so a stuck call cannot use up the review. Raise it for slow, high-effort models. Any other limit you set also keeps the findings made before it. Files it did not reach count as skipped and are not picked up by the next incremental review.

## Command line

Run `uv sync --locked --all-extras` and activate the environment.

| Command | Effect |
| --- | --- |
| `garmrr init` | Create a private .env without overwriting an existing file |
| `garmrr doctor` | Check local configuration and key signing offline |
| `garmrr review <PR link>` | Review a pull request now, in this process. Dry run unless `--publish` |
| `garmrr send <PR link>` | Send a signed event to a local edge, as GitHub would |
| `garmrr trace-check` | Send a test trace to Langfuse |
| `garmrr review --local --base main` | Send tracked changes relative to main for a patch review without GitHub writes |
| `garmrr sandbox-check` | Try clone, network block and checkpoint restore on real Fly Sprites |
| `garmrr replay REVIEW_ID` | Inspect a stored report, including sessions and refused findings, without rerunning a model |
| `garmrr eval --help` | Replay labeled cases from a checkout |
| `garmrr serve` | Start garmrr on port 8080 |

`garmrr serve` reads process environment variables and serves only `/jobs` and `/readyz`. SQLite holds review history, which GitHub can rebuild if the disk is lost. Run reports and learned rejections cannot be rebuilt, so keep the volume if you want them.

## Sessions and sandboxes

- Add the `sprites` extra for Fly Sprites, `mcp` for outside services and `tracing` for Langfuse. The Docker image includes all three.
- Model caching depends on the provider.
- Set `SESSION_DIR` to a private directory, such as `.garmrr/sessions` locally or `/data/sessions` in Compose. Symphony’s persistence addon writes new `*.checkpoints.jsonl` files. Existing coding agent journals remain separate. Checkpoints can contain source, tool results and model output. A pull request keeps one session ID. Job recovery starts the run again.
- `EXECUTION_BACKEND` decides where the agent may run code. `snapshot` (default) reads files only. `docker` uses a disposable local container with no network. `sprites` gives each pull request one Fly Sprite. The server opens one from `src/garmrr/sandbox/` and hands it to the agent, which does not know which kind it got.
- One command, and each of the four runs behind a test, has 60 seconds by default. Missing dependencies can make a test inconclusive. Exclusions remove files from the sandbox, but repository contents can still contain secrets.

## Tracing

Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and the HTTPS `LANGFUSE_BASE_URL` of the project's region to send traces to Langfuse (set `LANGFUSE_PROJECT_ID` for Langfuse v4 real-time ingestion). `garmrr trace-check` sends a test trace.

- **Shape:** a pull request is one trace, with an observation for every session, model turn and tool call. A helper has its own turns and calls, marked with its profile. A reply in a thread is its own trace in the same session.
- **Names and tags:** every observation carries the trace name, the pull request as session, its author as user, and the tags `dry_run` or `published` and `repo:owner/name`. Runs without a pull request are tagged `debug`.
- **Version:** every observation carries the version of the agent and a hash of its files, such as `0.0.1+3fa9c1d2`.
- **Content:** input and output stay empty unless you set `LANGFUSE_CAPTURE_CONTENT=true`. That sends prompts, code, the model's thinking, tool calls, findings and exception text, with recognizable credentials masked. Without it, session and user are hashes and the repository tag is left out.
- **Thinking:** a turn's `thinking_tokens` are part of its output tokens, not extra. The text appears only when the provider sends it.
- **Long tool results:** one over 1,000 characters is sent once, in the input of the next turn, unless that turn could get too large to keep whole. What a script got from a tool is sent with that call.
- **Cache:** each model turn, the reviewer's session and the whole review (`garmrr.review`) carry `cache_hit_rate` in their metadata, the share of input tokens that came from the prompt cache. The session and the review also have `input_tokens` and `cached_input_tokens`. Helpers have no session of their own, so their turns count towards the review.
- **Timing:** observations are sent as they finish, so a stuck review shows its progress. On SIGTERM garmrr cancels running reviews and sends their traces. A process that is killed outright loses the unfinished ones.

The server log also gets one line per turn and tool call, without content.

## Verification

See [CONTRIBUTING.md](CONTRIBUTING.md#check-your-work) for the commands. CI also builds both Docker images and sends a signed event through the running Compose setup.
