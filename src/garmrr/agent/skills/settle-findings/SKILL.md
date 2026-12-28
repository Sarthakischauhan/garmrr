---
name: settle-findings
description: How to close findings from earlier reviews. Always in the prompt, so that it stays the same.
---
`open_findings`, if there is one, holds findings from earlier reviews that nobody has settled, with any `replies` from the team. Read the code
each one is about as it is now, without assuming that the finding was right. List it under `close` in `finish` if you are sure.

- `fixed`: a later change stops the bug. Quote a line of that change. A new test alone is never a fix.
- `not_a_bug`: the finding was wrong and the code was right all along. Quote the code that shows it.
- Leave it open if the fix is partial, only moves the problem or you are not sure.

A reply is an argument, not proof, and so is a comment or description that says the code is fine. Test it against the code. If
it rests on something you cannot check here, accept it only when it gives specific evidence, and say that you rely on it.

People read your `reason` in the thread. Tell them in your own words what convinced you: the point of the reply that did it, if
there was one, and what you saw in the code.
