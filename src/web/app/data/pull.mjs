// One pull request, and everything someone can do to it. The diff stays at the commit they opened until they ask for a newer one,
// so a review or a merge never covers code that they have not seen. All the rest keeps up with GitHub.
import {useRef, useState} from "../vendor/preact.mjs";
import {call, useLive} from "./api.mjs";

export const EVENTS = {
  APPROVE: {name: "Approve", done: "Approved"},
  REQUEST_CHANGES: {name: "Request changes", done: "Changes requested"},
  COMMENT: {name: "Comment", done: "Comment sent"}};

const CODE = ["head", "diffs", "files", "additions", "deletions"], PLACE = ["line", "was", "start", "side", "outdated"];
const pick = (from, names) => Object.fromEntries(names.map(name => [name, from[name]]));

function seenFrom(opened, now) {
  if (opened.head === now.head) return now;
  const placed = new Map(opened.threads.map(t => [t.id, pick(t, PLACE)]));
  return {...now, ...pick(opened, CODE), newer: true, threads: now.threads.map(t => placed.has(t.id) ? {...t, ...placed.get(t.id)} : {...t, line: null, late: true})};
}

function useOpened({repo, number}) {
  const {data, error, refresh} = useLive(`/api/pulls/${repo}/${number}`);
  const opened = useRef(null), [viewed, setViewed] = useState({});
  if (data && (!opened.current || opened.current.head === data.head)) opened.current = data;
  const seen = data && seenFrom(opened.current, data);
  const pr = seen && {...seen, diffs: seen.diffs.map(file => ({...file, viewed: viewed[file.path] ?? file.viewed}))};
  const mark = (path, seen) => setViewed(old => ({...old, [path]: seen}));
  const catchUp = () => {
    opened.current = data;
    setViewed({});
  };
  return {pr, error, refresh, mark, catchUp};
}

export function usePull(here, {tell, changed}) {
  const {pr, error, refresh, mark, catchUp} = useOpened(here);

  const send = async (action, body, done) => {
    try {
      await call(`/api/pulls/${here.repo}/${here.number}/${action}`, body);
      if (done) tell(done);
      changed();
      return true;
    } catch (problem) {
      tell(problem.message, true);
      return false;
    } finally {
      refresh();
    }
  };

  const act = {
    catchUp,
    ask: () => send("comments", {body: "/garmrr"}, "Asked garmrr for another review"),
    comment: body => send("comments", {body}, "Comment sent"),
    merge: head => send("merge", {head, method: pr.merge.method}, `Merged #${here.number}`),
    reply: (thread, body) => send("replies", {comment: thread.comments[0].id, body}, "Reply sent"),
    resolve: thread => send("threads", {id: thread.id, resolved: !thread.resolved}, thread.resolved ? "Open again" : "Resolved"),
    say: comment => send("reviews", {event: "COMMENT", head: comment.head, comments: [comment]}, "Comment sent"),
    review: async (event, {body, comments, drop}) => {
      const {head} = pr, done = `${EVENTS[event].done} on #${here.number}`;
      const older = Map.groupBy(comments.filter(c => c.head !== head), c => c.head), rest = comments.filter(c => c.head === head);
      const all = event !== "COMMENT" || body.trim() || rest.length ? [...older, null] : [...older];
      for (const [i, part] of all.entries()) {
        const last = i === all.length - 1 && done;
        if (!await send("reviews", part ? {event: "COMMENT", head: part[0], comments: part[1]} : {event, body, head, comments: rest}, last)) return false;
        drop(...part?.[1] ?? rest);
      }
      return true;
    },
    view: async (file, seen) => {
      mark(file.path, seen);
      if (!await send("viewed", {id: pr.id, path: file.path, viewed: seen})) mark(file.path, !seen);
    }};
  return {pr, error, refresh, act};
}
