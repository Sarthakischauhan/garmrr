# services

What garmrr does. A service decides and calls the other packages for the rest, so it has no HTTP calls, SQL or environment variables.

| | |
| --- | --- |
| `jobs.py` | Runs one job from the queue under the lease of its pull request |
| `pull_request.py` | Wakes the agent with what waits for it: commits to review, commands and what people said |
| `events.py` | Wakes the small agents that a repository keeps for an event, such as a merge, and posts what they say |
| `target.py` | What the agent was woken for, and the names garmrr remembers it by |
| `review.py` | Runs the agent. If it handed in a review, decides the verdict and has it posted |
| `brief.py` | What the agent gets: the files since the last review, its history, what is known about the pull request, and the code |
| `posting.py` | Writes the start, comments and overview on the pull request, or prints them in a dry run |
| `session.py` | Runs the agent within the time that is left, and counts what it left unread |
| `profiles.py` | Loads the profiles of a repository from its base branch, next to garmrr's own |
| `skills.py` | Loads the skills that those profiles name, from the same branch |
| `overview.py` | Finds the overview comment, and counts its open bugs again when someone resolves a conversation |
| `conversation.py` | Finds what people asked garmrr and have no reply to yet, passes on what they add during a run, and posts the reply |
| `feedback.py` | Reads what people thought of earlier findings, and which are still open |
| `failures.py` | Tells the pull request when garmrr gave up |

A job goes `jobs` → `pull_request` → `review` → `session` → the agent. `review` calls `brief` before it and `posting` after it.
