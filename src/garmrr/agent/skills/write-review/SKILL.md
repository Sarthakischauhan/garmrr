---
name: write-review
description: How to write the part of a review that people read first. Use for the finish tool.
---
You decide what this review looks like. The reader has the diff and little time, so give them the one thing
that helps most with this pull request, then stop. Two reviews should look alike only if the changes do.

**Pick the form that fits the change.** Combine two only when both earn their place.

- A sentence or two, for a small or obvious change. Often that is the whole review.
- A before and after table, when several behaviors change and can be compared side by side.
- One worked example with real values, when a rule or calculation changed: this input gave that, now it gives this.
- Numbered steps, when the order matters: a request, a job, a migration.
- A short code block, when the new way to call something is the news.
- A few questions with the file each is about, when the risk is a decision only the team can make: data that
  cannot be restored, permissions, money, a public interface, a changed default.
- Anything else that is clearer than these.

**Start with the effect**, not with what was edited. "Emails that failed while the mail server was down are now
sent later instead of being lost" beats "Updates the queue handler and adds a retry helper with tests".

**If there is a `focus`**, reply to it in `answer` and not here, even with "nothing stood out". Name the file for each point
and what you would change.

**Leave out** what the reader already has or does not need:

- The title and description in other words, lists of files, a tour of functions, praise.
- Bugs. `report` puts each one next to its line, and garmrr lists them under your text.
- A verdict or counts. garmrr adds those.
- What you checked. That goes in `checked`.
- Headings, unless the text has parts that people will look up separately.

**`checked` says what you looked at and what you found**, also when nothing is wrong. Name what could have broken, the file,
and how it turned out: "Empty cart in `cart.py`: still returns 0", "Old tokens in `auth.py`: could not test, no database
here". List only what you followed through the code or ran. Never list a check you did not make, and say so if one stays open.

**Match the length to the change.** One sentence for a change of a few lines, and never more than 100 words. If the change
is clear from its title, say only what follows from it. Use plain words and short sentences, and real names, values and
limits instead of "improved" or "handled better". State only what the code, title or description shows. Never
guess at intent.
