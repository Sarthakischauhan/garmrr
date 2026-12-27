// Reads garmrr's own comments back. packages/reviewer/src/garmrr/server/models/presentation.py writes them.
const VERDICTS = [[/^All clear/, "safe"], [/to fix before merging$/, "block"], [/your call$/, "call"]];
const ABOUT = /<!-- garmrr-about -->\n([^]*?)\n<!-- \/garmrr-about -->/;

export const botName = env => (env.BOT_LOGIN || "garmrr[bot]").replace(/\[bot\]$/, "");

// The overview is one comment that every review edits. A review that never finished has no verdict.
export function overview(comments, bot) {
  for (const {author, body, url} of comments.toReversed()) {
    const marker = author?.login === bot && /<!-- garmrr:([0-9a-f]+):\d+ -->/.exec(body);
    if (!marker) continue;
    const headline = /^## 🐾 (.+)$/m.exec(body)?.[1] ?? "Reviewed";
    return {sha: marker[1], headline, url, about: ABOUT.exec(body)?.[1] ?? null,
      verdict: VERDICTS.find(([said]) => said.test(headline))?.[1] ?? "unsure"};
  }
  return null;
}

export function finding(comment, bot) {
  const body = comment?.author?.login === bot && comment.body;
  const title = body && /^\*\*(.+)\*\*$/.exec(body.split("\n", 1)[0])?.[1];
  if (!title) return null;
  const chips = body.split("\n\n")[1] ?? "";
  return {title, severity: /alt="High"/.test(chips) ? "high" : /alt="Medium"/.test(chips) ? "medium" : null,
    reproduced: /alt="Reproduced"/.test(chips), tested: /alt="Fix tested"/.test(chips),
    profile: /(?:alt="|<kbd>)([\w-]+) profile["<]/.exec(chips)?.[1] ?? null,
    model: (/\/chips\/(?!profile\/)[^/"]+\/([^"]+)\.svg"/.exec(chips) ?? /<kbd>((?![^<]* profile<)[^<]+)<\/kbd>/.exec(chips))?.[1] ?? null};
}

export const readers = (bot, comments, status) => ({live: status, overview: overview(comments, bot),
  finding: thread => finding((thread.first ?? thread.comments).nodes[0], bot),
  conversation: thread => (thread.last ?? thread.comments).nodes.at(-1)?.author?.login});
