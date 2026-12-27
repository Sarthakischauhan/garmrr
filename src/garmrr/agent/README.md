# agent

The agent: what it is told, what it can do, and the file that puts those together and runs it.

| | |
| --- | --- |
| `agent.py` | Builds Symphony's `CoreHarness` from a model, a prompt, tools and addons, and runs it. `review` runs it on new commits, on what someone asked for in `ask`, or on both |
| `memory.py` | What the agent gets back of its earlier work on the pull request, and what is added when it stops |
| `prompts/` | `agent.md` for the agent, whatever woke it, `heard.md` for what someone adds during a run, and `helper.md` for whoever the reviewer asks for help |
| `profiles/` | Who does the work, one YAML file each. `reviewer` leads, the others help when it asks. A repository can add or replace them in `.agents/profiles/` |
| `skills/` | Longer instructions for one part of the job, each a `SKILL.md`. The prompt includes garmrr's two, `settle-findings` only when there are any. A profile names the others it may open with the `skill` tool |
| `tools/` | What the agent can call. A file has the name of its tool. `bash.py` is how the agent explores. `files.py` holds the read-only tools it gets instead when there is no sandbox. `codemode.py` runs a script that calls the others, `mcp.py` asks an outside service |
| `addons/` | What garmrr adds to a Symphony session: `trace` for Langfuse and the log, `refusals` to stop a stuck agent, `watchdog` for model calls that never end, `journal` to load and keep the session, `steering` to pass on what people write during a run, `subagents` to tell Symphony's subagents about profiles, time and cost |
| `session.py` | Chooses the files, opens the code and runs one review |
| `codebase.py` | Opens the code that the agent may read and run: a [sandbox](../sandbox/README.md) it was given, a local copy or only the diff |
| `snapshot.py` | Reads and searches the two downloaded commits, and never leaves them |
| `models/` | Data and rules with no I/O |
| `settings.py`, `runs.yaml` | The model and the limits |
| `tracing.py` | Langfuse |
| `version.py` | The version saved with every review. Raise it when a change should make reviews different |

**Use Symphony first.** It already runs the loop, the tools, the time and token limits, retries and persistence. Write an addon only for what it lacks.

**What belongs elsewhere:** anything about GitHub, which is in the [server](../server/README.md). The agent never sees GitHub or a key: `mcp.py` adds the key of a service to the call itself. It gets the code it may read as an argument.

**To change what it does:** put advice in a prompt or skill, and anything that must hold in the tool that enforces it. Read [evals/README.md](../../../evals/README.md) first.
