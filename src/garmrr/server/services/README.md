# services

What garmrr does. A service decides and calls the other packages for the rest, so it has no HTTP calls, SQL or environment variables.

| | |
| --- | --- |
| `jobs.py` | Runs one job from the queue under the lease of its pull request |
| `pull_request.py` | Decides whether a pull request needs a review |
| `review.py` | Reviews one commit: chooses the files, gets the findings, decides the verdict and posts it |
| `live.py` | Posts each finding as soon as the agent has backed it up |
| `session.py` | Runs the agent within the time that is left, and counts what it left unread |
| `profiles.py` | Loads the profiles of a repository from its base branch, next to garmrr's own |
| `skills.py` | Loads the skills that those profiles name, from the same branch |
| `overview.py` | Finds the overview comment, and counts its open bugs again when someone resolves a conversation |
| `threads.py` | Answers replies to findings |
| `feedback.py` | Reads what people thought of earlier findings, and which are still open |
| `failures.py` | Tells the pull request when garmrr gave up |

A job goes `jobs` → `pull_request` → `review` → `session` → the agent.
