"""How a review looks and sounds on GitHub. Every playful word lives here, findings stay plain."""

import re
from html import escape

from core_ai.models.pricing import format_cost

from garmrr.agent.models.markdown import fold, prose
from garmrr.agent.models.text import guard, redact

ABOUT = "<!-- garmrr-about -->", "<!-- /garmrr-about -->"
STARTED = "<!-- garmrr-started -->", "<!-- /garmrr-started -->"
CHIPS = "https://raw.githubusercontent.com/Sarthakischauhan/garmrr/main/assets/chips/"
LABELS = {"high": "High", "medium": "Medium"}
CHIP_LINE = re.compile(rf'^<img src="{re.escape(CHIPS)}.*$\n?', re.M)
COST = re.compile(r"<!-- garmrr-cost:(\d+\.\d+) -->about \$[\d.,]+")
OLD_TAGS = {"high": "**High**", "medium": "**Medium**", "reproduced": "🎾 Reproduced", "fix-tested": "🦴 Fix tested"}
OLD_LINE = re.compile(rf"^(?:(?:{'|'.join(map(re.escape, OLD_TAGS.values()))})(?: · |$))+$\n?", re.M)
OLD_MODEL = re.compile(r"\n*<sub>Sniffed out by .*</sub>\s*\Z")
SAME_MAKER = {"gemini": "google", "grok": "xai", "x-ai": "xai"}
DRAWN = re.compile(r"[a-z0-9-]{1,40}/[A-Za-z0-9._:-]{1,80}")
FIELDS = ("path", "line", "side", "start_line", "start_side")
FIXED, WITHDRAWN = "<!-- garmrr-fixed -->", "<!-- garmrr-withdrawn -->"
ANSWER, QUOTE = 50_000, 200  # GitHub takes 65,536 characters. The rest is for the quoted question and for escaping.
CUT = "The rest did not fit in a comment. Ask for a smaller part of it."
GAVE_UP = "I ran out of room before I had an answer to that. Ask again, or ask for a smaller part of it."

BLOCKED = "Fix the high findings before merging."
NOT_RESOLVED = ("<sub>GitHub did not let Garmr resolve this conversation. The app needs the **Contents: Read and write** "
                "permission for that.</sub>")
TREATS = "👍 a finding to give Garmr a treat. 👎 it if there was no squirrel, and Garmr drops the scent."
SETTLE = ("Garmr checks open findings again on every push. To settle one yourself, resolve its conversation "
          "or reply \"false positive\". After a 👎, comment `/garmrr`.")

HELP = """Garmr knows these tricks. Start a PR comment or a reply to a finding with one:

| Command | Trick | What it does |
| --- | --- | --- |
| `/garmrr review` | `/garmrr fetch` | Review commits added since the last review |
| `/garmrr full` | `/garmrr sniff` | Review the whole PR diff |
| `/garmrr pause` | `/garmrr sit` | Stop automatic reviews on this PR |
| `/garmrr resume` | `/garmrr walk` | Start them again |
| `/garmrr help` | `/garmrr speak` | Show this list |

For anything else, just say it. Mention `@garmrr` in any comment or reply to a finding, such as `@garmrr does this break
old clients?` or `@garmrr check the retry logic again`. Garmr reads the code, runs what it needs and replies. It starts a
review only if you ask for one.

`/garmrr` alone fetches too. `@garmrr` and `/garmr` work in its place."""


def failure(kind, reason):
    what, again = "answer you", "ask again in a new comment"
    if kind == "review":
        what, again = "finish this review", "comment `/garmrr`"
    if reason == "quota":
        why = f"The model account is out of quota. Add credit or raise its spend limit, then {again}."
    else:
        why = f"It failed three times, and the garmrr logs say why. To try again, {again}."
    return f"## 🐾 Garmr couldn't {what}\n\n{why}"


def fitted(text, room):
    """A reply that is too long ends after a whole line, with its code block closed."""
    if len(text) <= room:
        return text
    room -= len(CUT) + 6  # The note, and what closes a code block.
    kept = text[:room].rpartition("\n")[0] or text[:room]
    open_block = sum(row.startswith("```") for row in kept.splitlines()) % 2
    return kept + "\n```" * open_block + "\n\n" + CUT


def safe(text):
    try:
        return prose(text, len(text))
    except ValueError:
        rows = (guard(row).replace("~~~", "\\~~~") for row in redact(text).strip().splitlines())
        return "\n".join(rows) or "I have no answer to this one."


def reply(text):
    room = ANSWER
    while len(shown := safe(fitted(text, room))) > ANSWER:  # Escaping makes a text longer.
        room = room * 3 // 4
    return shown


def quoted(questions):
    return "\n>\n".join(f"> {guard(' '.join(redact(q).split())[:QUOTE])}" for q in questions)


def said(comments, questions, answer):
    marks = "\n".join(f"<!-- garmrr-answer:{comment} -->" for comment in comments)
    return "\n\n".join(filter(None, (marks, quoted(questions), reply(answer) if answer else GAVE_UP)))


def settled(finding, resolved):
    stuck = None if resolved else NOT_RESOLVED
    if finding["outcome"] != "fixed":
        return "\n\n".join(filter(None, (f"{WITHDRAWN}\n{finding['reason']}", "🐾 **Withdrawn**, this was not a bug.", stuck)))
    fix, commit = finding["fix"], finding["fixed_by"]
    where = fix and ":".join(str(part) for part in (fix["path"], fix["line"]) if part)
    rows = "\n".join(fix["rows"]) if fix else ""
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", rows)), default=0))
    return "\n\n".join(filter(None, (
        f"{FIXED}\n{finding['reason']}",
        f"🐾 **Fixed{f' in {commit}' if commit else ''}.**",
        fix and fold(f"`{where.replace('`', '')}`", f"{fence}diff\n{redact(rows)}\n{fence}"),
        stuck,
    )))


def closed(findings, url):
    def result(finding):
        if finding["outcome"] != "fixed":
            return "withdrawn, not a bug"
        return f"fixed in {finding['fixed_by']}" if finding["fixed_by"] else "fixed"

    rows = [f"- [{title(f)}]({url}#discussion_r{f['comment']}): {result(f)}" for f in findings]
    return "\n".join(["**Closed since the last review**", "", *rows])


def chip(finding):
    name = finding.get("severity")
    return f'<img src="{CHIPS}{name}.svg" alt="{LABELS[name]}" height="20">' if name in LABELS else ""


def model_chip(model, edge):
    provider, _, name = model.partition(":")
    maker, _, short = name.rpartition("/")
    gateway = escape(f" via {provider}") if maker else ""
    maker = SAME_MAKER.get(maker or provider, maker or provider)
    if edge and DRAWN.fullmatch(f"{maker}/{short}"):
        return f'<img src="{edge}/chips/{maker}/{short}.svg" alt="{short}" height="20">{gateway}'
    return f"<kbd>{escape(short)}{gateway}</kbd>"


def plain(body):
    for extra in (CHIP_LINE, OLD_MODEL, OLD_LINE):
        body = extra.sub("", body or "")
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def posted(path, line, body):
    shown = "".join(m[0] for pattern in (CHIP_LINE, OLD_LINE) if (m := pattern.search(body or "")))
    has = {name: f"{CHIPS}{name}.svg" in shown or OLD_TAGS[name] in shown for name in LABELS}
    return dict(path=path, line=line, body=plain(body), severity=next((s for s in LABELS if has[s]), None))


def inline(finding, edge=None):
    title, _, rest = finding["body"].partition("\n\n")
    row = " ".join(filter(None, (chip(finding), finding.get("model") and model_chip(finding["model"], edge))))
    body = "\n\n".join(filter(None, (title, row, rest)))
    if finding["line"] is None:
        return dict(path=finding["path"], subject_type="file", body=body)
    return dict({k: finding[k] for k in FIELDS if k in finding}, body=body)


def count(number, noun):
    return f"{number} {noun}{'s' * (number != 1)}"


def headline(verdict, findings, reviewed, known):
    bugs = count(len(findings), "open bug")
    if verdict == "safe":
        return "All clear, safe to merge"
    if verdict == "block":
        return f"{bugs} to fix before merging"
    if verdict == "call":
        return f"{bugs}, your call"
    if not reviewed and not findings:
        return "Nothing to sniff here"
    return f"{bugs if findings else 'No bugs found' if known else 'No new bugs found'}, but some of this went unchecked"


def cell(text):
    return text.replace("|", "\\|")


def title(finding):
    return finding["body"].partition("\n")[0].strip("*")


def table(findings):
    rows = [f"| {chip(f)} | {cell(title(f))} "
            f"| `{cell(f['path'].replace('`', ''))}{'' if f['line'] is None else ':' + str(f['line'])}` |" for f in findings]
    return "\n".join(["| | Bug | Where |", "| --- | --- | --- |", *rows])


def recounted(shown, verdict, findings):
    body = re.sub(r"\| \| Bug \| Where \|\n(?:\|.*\n)+\n", "", shown, count=1)
    if not findings:
        body = body.replace(f"\n- {SETTLE}\n- {TREATS}", "")
    head = f"## 🐾 {headline(verdict, findings, reviewed=1, known=True)}"
    body = re.sub(r"^## 🐾 .*$", lambda _: head, body, count=1, flags=re.M)
    after = ABOUT[1] if ABOUT[1] in body else head
    return body.replace(after, f"{after}\n\n{table(findings)}", 1) if findings else body


def about(body):
    found = re.search(f"{re.escape(ABOUT[0])}\n(.*?)\n{re.escape(ABOUT[1])}", body or "", re.S)
    return found and found[1]


def asked(profiles):
    return f"The reviewer asked {', '.join(f'`{name}`' for name in dict.fromkeys(profiles))}" if profiles else None


def priced(total):
    return f"<!-- garmrr-cost:{total:.6f} -->about {format_cost(total)}"


def price(shown):
    """What the overview says the pull request has cost. It outlives the database."""
    return float(m[1]) if (m := COST.search(shown)) else 0


def repriced(shown, total):
    return COST.sub(lambda _: priced(total), shown, count=1)


def used(spent):
    cached = f" ({spent['cache_hit_rate']:.0%} cached)" if spent["cached_input_tokens"] else ""
    cost = "" if spent["cost"] is None else f", about {format_cost(spent['cost'])}"
    return f"This review used {spent['input_tokens']:,} input{cached} and {spent['output_tokens']:,} output tokens{cost}"


def notes(sha, since, reviewed, warnings, skipped, excluded, images, patches_only, patchy, known, helped=None, spent=None,
          total=0):
    covers = f"Covers `{sha[:7]}`: {count(reviewed, 'file')}" + (f" changed since `{since[:7]}`" if since else "")
    cost = [f"This pull request has cost {priced(total)} so far"] if total else []
    always = [covers, *cost, *([used(spent)] if spent else []), *([helped] if helped else []), *warnings]
    return [*always, *(text for applies, text in (
        (images, f"Did not open {count(images, 'image')}"),
        (skipped, f"Skipped {count(skipped, 'file')}"),
        (excluded, f"Left out {count(excluded, 'file')} that `.garmrr.json` excludes"),
        (patches_only, "Saw only the patches, not the rest of the code"),
        (patchy, "The earlier review was incomplete. Comment `/garmrr full` to check everything again"),
        (not known, "GitHub could not say which earlier findings are still open"),
    ) if applies)]


def started(sha, shown):
    earlier = shown.rpartition(STARTED[1])[2].strip()
    result = "The result below is from an earlier review." if earlier else "The result will replace this comment."
    notice = "\n".join([STARTED[0], f"🐾 **Garmr started reviewing `{sha[:7]}`.** {result}", STARTED[1]])
    return "\n\n".join(filter(None, [notice, earlier]))


def overview(marker, verdict, findings, review, details, model=None, reviewed=0, known=True, edge=None, done=None):
    details = [*details, *([SETTLE, TREATS] if findings else [])]
    return "\n\n".join(filter(None, [
        f"{marker}\n## 🐾 {headline(verdict, findings, reviewed, known)}",
        review and "\n".join([ABOUT[0], review, ABOUT[1]]),
        findings and table(findings),
        done,
        fold(" ".join(filter(None, ("About this review", model and model_chip(model, edge)))),
             "\n".join(f"- {n}" for n in details)),
    ]))
