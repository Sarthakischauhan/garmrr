// A review that is not sent yet. It survives a closed tab, on this device only. Each comment keeps the commit it was written on.
import {useState} from "../vendor/preact.mjs";
import {store, stored} from "./stored.mjs";

const EMPTY = {comments: [], body: ""};

export function useDraft({repo, number}) {
  const key = `garmrr-draft:${repo.toLowerCase()}#${number}`;
  const [draft, set] = useState(() => ({...EMPTY, ...stored(key)}));
  const change = edit => set(old => {
    const next = {...old, ...edit(old)};
    store(key, next.comments.length || next.body ? next : null);
    return next;
  });
  return {...draft,
    write: body => change(() => ({body})),
    add: comment => change(({comments}) => ({comments: [...comments, {...comment, id: Date.now()}]})),
    drop: (...gone) => change(({comments}) => ({comments: comments.filter(c => !gone.some(g => g.id === c.id))})),
    clear: () => change(() => EMPTY)};
}
