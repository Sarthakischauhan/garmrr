// What the signed-in person does in the review queue, checked and sent to GitHub under their name.
import {GitHubError} from "./github.mjs";

const MOST_TEXT = 60_000;
const EVENTS = new Set(["APPROVE", "REQUEST_CHANGES", "COMMENT"]), METHODS = new Set(["MERGE", "SQUASH", "REBASE"]), SIDES = new Set(["LEFT", "RIGHT"]);
const refuse = (status, message) => { throw new GitHubError(status, message); };
const line = value => Number.isInteger(value) && value > 0;

function text(value, needed = true) {
  const said = typeof value === "string" ? value.trim() : "";
  if (said.length > MOST_TEXT) refuse(422, "That is too long for GitHub");
  return said || (needed ? refuse(422, "Write something first") : "");
}

const inline = c => {
  if (typeof c?.path !== "string" || !line(c.line) || !SIDES.has(c.side)) refuse(422, "A comment needs a line in the diff");
  const range = line(c.start) && c.start < c.line ? {start_line: c.start, start_side: c.side} : {};
  return {path: c.path, line: c.line, side: c.side, body: text(c.body), ...range};
};

export const actions = {
  async reviews(github, repo, number, {event, body, head, comments = []}) {
    if (!EVENTS.has(event) || !/^[0-9a-f]{40}$/.test(head) || !Array.isArray(comments) || comments.length > 100) refuse(400, "That is not a review");
    const said = text(body, event === "REQUEST_CHANGES" || (event === "COMMENT" && !comments.length));
    if (event === "APPROVE" && await github.head(repo, number) !== head) refuse(409, "New commits arrived while you were reading. Look at them before you approve");
    return github.review(repo, number, {commit_id: head, event, ...(said && {body: said}), comments: comments.map(inline)});
  },
  comments: (github, repo, number, {body}) => github.comment(repo, number, text(body)),
  replies: (github, repo, number, {comment, body}) => line(comment) ? github.reply(repo, number, comment, text(body)) : refuse(400, "Which comment?"),
  merge: (github, repo, number, {head, method}) => METHODS.has(method) && /^[0-9a-f]{40}$/.test(head) ?
    github.merge(repo, number, head, method.toLowerCase()) : refuse(400, "That is not a merge"),
  threads: (github, repo, number, {id, resolved}) => github.resolve(String(id), resolved === true),
  viewed: (github, repo, number, {id, path, viewed}) => github.view(String(id), String(path), viewed === true)
};
