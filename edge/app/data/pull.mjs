// One pull request, and everything someone can do to it. An act says how it went and reads the pull request again.
import {useState} from "../vendor/preact.mjs";
import {call, useLive} from "./api.mjs";

export const EVENTS = {
  APPROVE: {name: "Approve", done: "Approved"},
  REQUEST_CHANGES: {name: "Request changes", done: "Changes requested"},
  COMMENT: {name: "Comment", done: "Comment sent"}};

export function usePull({repo, number}, {tell, changed}) {
  const root = `/api/pulls/${repo}/${number}`;
  const {data, error, refresh} = useLive(root);
  const [viewed, setViewed] = useState({});

  const send = async (action, body, done) => {
    try {
      await call(`${root}/${action}`, body);
      if (done) tell(done);
      refresh();
      changed();
      return true;
    } catch (problem) {
      tell(problem.message, true);
      return false;
    }
  };

  const act = {
    ask: () => send("comments", {body: "/garmrr"}, "Asked garmrr for another review"),
    comment: body => send("comments", {body}, "Comment sent"),
    merge: () => send("merge", {head: data.head, method: data.merge.method}, `Merged #${number}`),
    reply: (thread, body) => send("replies", {comment: thread.comments[0].id, body}, "Reply sent"),
    resolve: thread => send("threads", {id: thread.id, resolved: !thread.resolved}, thread.resolved ? "Open again" : "Resolved"),
    review: (event, {body, comments}) => send("reviews", {event, body, head: data.head, comments}, `${EVENTS[event].done} on #${number}`),
    say: comment => send("reviews", {event: "COMMENT", head: data.head, comments: [comment]}, "Comment sent"),
    view: async (file, seen) => {
      setViewed(old => ({...old, [file.path]: seen}));
      if (!await send("viewed", {id: data.id, path: file.path, viewed: seen})) setViewed(old => ({...old, [file.path]: !seen}));
    }};

  const pr = data && {...data, diffs: data.diffs.map(file => ({...file, viewed: viewed[file.path] ?? file.viewed}))};
  return {pr, error, refresh, act};
}
