"""How a review looks and sounds on GitHub. Every playful word lives here, findings stay plain."""

import re
from html import escape

from core_ai.models.pricing import format_cost

from garmrr.agent.models.markdown import fold, prose
from garmrr.agent.models.text import guard, redact

ABOUT = "<!-- garmrr-about -->", "<!-- /garmrr-about -->"
STARTED = "<!-- garmrr-started -->", "<!-- /garmrr-started -->"
CHIPS = "https://raw.githubusercontent.com/Sarthakischauhan/garmrr/main/assets/chips/"
LABELS = {"high": "High", "medium": "Medium", "reproduced": "Reproduced", "fix-tested": "Fix tested"}
CHIP_LINE = re.compile(rf'^<img src="{re.escape(CHIPS)}.*$\n?', re.M)
PROFILE_CHIP = re.compile(r'(?:alt="|<kbd>)([A-Za-z0-9_-]+) profile["<]')
OLD_TAGS = {"high": "**High**", "medium": "**Medium**", "reproduced": "🎾 Reproduced", "fix-tested": "🦴 Fix tested"}
OLD_LINE = re.compile(rf"^(?:(?:{'|'.join(map(re.escape, OLD_TAGS.values()))})(?: · |$))+$\n?", re.M)
OLD_MODEL = re.compile(r"\n*<sub>Sniffed out by .*</sub>\s*\Z")
SAME_MAKER = {"gemini": "google", "grok": "xai", "x-ai": "xai"}
DRAWN = re.compile(r"[a-z0-9-]{1,40}/[A-Za-z0-9._:-]{1,80}")
FIELDS = ("path", "line", "side", "start_line", "start_side")
FIXED, WITHDRAWN = "<!-- garmrr-fixed -->", "<!-- garmrr-withdrawn -->"
ANSWER, QUOTE, MOST_UNCONFIRMED = 4000, 500, 2
NO_ANSWER = "I finished this review without an answer to that. To try again, ask in a new comment that starts with `/garmrr`."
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


def reply(text):
    try:
        return prose(text, ANSWER)
    except ValueError:
        rows = (guard(row).replace("~~~", "\\~~~") for row in redact(text)[:ANSWER].strip().splitlines())
        return "\n".join(rows) or "I have no answer to this one."


def quoted(questions):
    return "\n>\n".join(f"> {guard(' '.join(redact(q).split())[:QUOTE])}" for q in questions)


def answered(comment, questions, answer):
    return f"<!-- garmrr-answer:{comment} -->\n{quoted(questions)}\n\n{answer or NO_ANSWER}"


def said(comments, questions, answer):
    marks = "\n".join(f"<!-- garmrr-answer:{comment} -->" for comment in comments)
    return "\n\n".join(filter(None, (marks, quoted(questions), reply(answer) if answer else GAVE_UP)))


def settled(sha, finding, resolved, url):
    stuck = None if resolved else NOT_RESOLVED
    if finding["outcome"] != "fixed":
        said = f"{WITHDRAWN}\n🐾 **Withdrawn.** There was no squirrel, this was not a bug."
        return "\n\n".join(filter(None, (said, finding["reason"], stuck)))
    fix, commit, repo = finding["fix"], finding["fixed_by"], url.rpartition("/pull/")[0]
    where = fix and ":".join(str(part) for part in (fix["path"], fix["line"]) if part)
    rows = "\n".join(fix["rows"]) if fix else ""
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", rows)), default=0))
    return "\n\n".join(filter(None, (
        f"{FIXED}\n🐾 **Fixed{f' in {commit}' if commit else ''}.** The scent is gone.",
        finding["reason"],
        fix and f"What changed in `{where.replace('`', '')}`:\n\n{fence}diff\n{redact(rows)}\n{fence}",
        f"[Everything changed since this finding]({repo}/compare/{finding['commit']}...{sha})",
        stuck,
    )))


def closed(findings, url):
    def result(finding):
        if finding["outcome"] != "fixed":
            return "Withdrawn, not a bug"
        return f"Fixed in {finding['fixed_by']}" if finding["fixed_by"] else "Fixed"

    rows = [f"| [{cell(title(f))}]({url}#discussion_r{f['comment']}) | {result(f)} | {cell(' '.join(f['reason'].split()))} |"
            for f in findings]
    return "\n".join(["**Closed since the last review**", "", "| Finding | Result | Why |", "| --- | --- | --- |", *rows])


def unconfirmed(findings):
    if not findings:
        return None
    rows = [f"- {f['title']} (`{f['path'].replace('`', '')}`)" for f in findings[:MOST_UNCONFIRMED]]
    more = len(findings) - len(rows)
    return "\n".join(["**Could not confirm**, so worth a look:", "", *rows, *([f"- And {more} more"] if more else [])])


def chips(finding):
    names = [finding.get("severity"), finding.get("proven") and "reproduced", finding.get("tested") and "fix-tested"]
    return " ".join(f'<img src="{CHIPS}{n}.svg" alt="{LABELS[n]}" height="20">' for n in names if n in LABELS)


def model_chip(model, edge):
    provider, _, name = model.partition(":")
    maker, _, short = name.rpartition("/")
    gateway = escape(f" via {provider}") if maker else ""
    maker = SAME_MAKER.get(maker or provider, maker or provider)
    if edge and DRAWN.fullmatch(f"{maker}/{short}"):
        return f'<img src="{edge}/chips/{maker}/{short}.svg" alt="{short}" height="20">{gateway}'
    return f"<kbd>{escape(short)}{gateway}</kbd>"


def profile_chip(name, edge):
    if edge:
        return f'<img src="{edge}/chips/profile/{name}.svg" alt="{name} profile" height="20">'
    return f"<kbd>{name} profile</kbd>"


def plain(body):
    for extra in (CHIP_LINE, OLD_MODEL, OLD_LINE):
        body = extra.sub("", body or "")
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def posted(path, line, body):
    shown = "".join(m[0] for pattern in (CHIP_LINE, OLD_LINE) if (m := pattern.search(body or "")))
    has = {name: f"{CHIPS}{name}.svg" in shown or OLD_TAGS[name] in shown for name in LABELS}
    driver = PROFILE_CHIP.search(shown)
    return dict(path=path, line=line, body=plain(body), severity=next((s for s in ("high", "medium") if has[s]), None),
                proven=has["reproduced"], tested=has["fix-tested"], profile=driver and driver[1])


def inline(finding, edge=None):
    title, _, rest = finding["body"].partition("\n\n")
    row = " ".join(filter(None, (chips(finding), finding.get("profile") and profile_chip(finding["profile"], edge),
                                 finding.get("model") and model_chip(finding["model"], edge))))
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


def driver(finding):
    return f"<br><sub>{finding['profile']} profile</sub>" if finding.get("profile") else ""


def table(findings):
    rows = [f"| {chips({'severity': f['severity']})} | {cell(title(f))}{driver(f)} "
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


def asked(profiles, findings):
    drove = [f.get("profile") for f in findings]
    said = [f"`{name}`" + (f" (drove {count(drove.count(name), 'finding')})" if name in drove else "")
            for name in dict.fromkeys(profiles)]
    return f"The reviewer asked {', '.join(said)}" if said else None


def used(spent):
    cached = f" ({spent['cache_hit_rate']:.0%} cached)" if spent["cached_input_tokens"] else ""
    cost = "" if spent["cost"] is None else f", about {format_cost(spent['cost'])}"
    return f"Used {spent['input_tokens']:,} input{cached} and {spent['output_tokens']:,} output tokens{cost}"


def notes(sha, since, reviewed, warnings, skipped, excluded, images, patches_only, patchy, known, helped=None, spent=None):
    covers = f"Covers `{sha[:7]}`: {count(reviewed, 'file')}" + (f" changed since `{since[:7]}`" if since else "")
    return [covers, *([used(spent)] if spent else []), *([helped] if helped else []), *warnings, *(text for applies, text in (
        (images, f"Did not open {count(images, 'image')}"),
        (skipped, f"Skipped {count(skipped, 'file')}"),
        (excluded, f"Left out {count(excluded, 'file')} that `.garmrr.json` excludes"),
        (patches_only, "Saw only the patches, not the rest of the code"),
        (patchy, "The earlier review was incomplete. Comment `/garmrr full` to check everything again"),
        (not known, "GitHub could not say which earlier findings are still open"),
    ) if applies)]


def started(sha, shown, found=()):
    earlier = shown.rpartition(STARTED[1])[2].strip()
    result = "The result below is from an earlier review." if earlier else "The result will replace this comment."
    so_far = [f"\n{count(len(found), 'new bug')} so far:\n\n{table(found)}\n"] if found else []
    notice = "\n".join([STARTED[0], f"🐾 **Garmr started reviewing `{sha[:7]}`.** {result}", *so_far, STARTED[1]])
    return "\n\n".join(filter(None, [notice, earlier]))


def overview(marker, verdict, findings, review, details, model=None, reviewed=0, known=True, edge=None, done=None, doubts=None):
    details = [*details, *([SETTLE, TREATS] if findings else [])]
    return "\n\n".join(filter(None, [
        f"{marker}\n## 🐾 {headline(verdict, findings, reviewed, known)}",
        review and "\n".join([ABOUT[0], review, ABOUT[1]]),
        findings and table(findings),
        done,
        doubts,
        fold(" ".join(filter(None, ("About this review", model and model_chip(model, edge)))),
             "\n".join(f"- {n}" for n in details)),
    ]))
