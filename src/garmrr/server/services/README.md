# services

What garmrr does. A service decides and calls the other packages for the rest, so it has no HTTP calls, SQL or environment variables.

| | |
| --- | --- |
| `jobs.py` | Runs one job from the queue under the lease of its pull request |
| `pull_request.py` | Decides whether a pull request needs a review, and lets the agent answer what people asked |
| `target.py` | The commit under review, and the names garmrr remembers it by |
| `review.py` | Reviews one commit: runs the agent on the files, decides the verdict and has it posted |
| `brief.py` | What the agent gets: the files since the last review, what is known about the pull request, and the code |
| `posting.py` | Writes the start, replies, findings and overview on the pull request, or prints them in a dry run |
| `live.py` | Posts each finding as soon as the agent has backed it up |
| `session.py` | Runs the agent within the time that is left, and counts what it left unread |
| `profiles.py` | Loads the profiles of a repository from its base branch, next to garmrr's own |
| `skills.py` | Loads the skills that those profiles name, from the same branch |
| `overview.py` | Finds the overview comment, and counts its open bugs again when someone resolves a conversation |
| `conversation.py` | Finds what people asked garmrr and have no reply to yet, passes on what they add during a run, and posts the reply |
| `feedback.py` | Reads what people thought of earlier findings, and which are still open |
| `failures.py` | Tells the pull request when garmrr gave up |

A job goes `jobs` → `pull_request` → `review` → `session` → the agent. `review` calls `brief` before it and `posting` after it.
