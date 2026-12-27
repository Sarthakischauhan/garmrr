# models

Data and rules that work without the outside world: no network, files, database or settings. Everyone may import these.

| | |
| --- | --- |
| `profile.py` | The rules for a profile in `.agents/profiles/` |
| `skill.py` | The rules for a `SKILL.md` |
| `diff.py` | Patches: which lines can hold a comment, what changed since, which lines fixed a finding |
| `evidence.py` | Whether the source really has the code that the agent quotes |
| `proof.py` | The script for one run of a test, and what the exit codes prove. `report` runs it |
| `comment.py` | A finding as a comment on changed lines |
| `markdown.py`, `text.py` | Make what the model wrote safe to show, and mask credentials |
| `usage.py` | Tokens in and out of a review, how much came from the prompt cache, and the cost |
