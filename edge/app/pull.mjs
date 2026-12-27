// One pull request: what stands in the way of the merge, what garmrr found, the diff, and your review.
import {Dog} from "./dog.mjs";
import {File, Thread, Tree, Writer} from "./files.mjs";
import {Avatar, Chip, Icon, Reviewer, Said, Size, ago, busy, count, cx, path} from "./parts.mjs";
import {html, useEffect, useRef, useState} from "./vendor/preact.mjs";

const EVENTS = {APPROVE: ["Approve", "Approved"], REQUEST_CHANGES: ["Request changes", "Changes requested"], COMMENT: ["Comment", "Comment sent"]};
const MERGE = {MERGE: "Merge", SQUASH: "Squash and merge", REBASE: "Rebase and merge"};
const REVIEWED = {APPROVED: "approved", CHANGES_REQUESTED: "asked for changes", DISMISSED: "had a review withdrawn", COMMENTED: "commented"};

// Unsent comments survive a closed tab, on this device only.
function useDraft(key) {
  const [draft, set] = useState(() => { try { return JSON.parse(localStorage.getItem(key)) ?? {}; } catch { return {}; } });
  const change = next => set(old => {
    const now = {...old, ...next};
    if (now.comments?.length || now.body) localStorage.setItem(key, JSON.stringify(now));
    else localStorage.removeItem(key);
    return now;
  });
  return [{comments: draft.comments ?? [], body: draft.body ?? ""}, change];
}

const Gate = ({gate}) => html`<li class=${cx("gate", gate.ok === true ? "good" : gate.ok === false ? "bad" : "open")}><${Icon} name=${gate.ok === true ? "check" : gate.ok === false ? "cross" : "ring"}/><b>${gate.name}</b><span>${gate.detail}</span></li>`;

function Status({pr, merge, ask}) {
  const [sure, set] = useState(false);
  const wrong = pr.gates.filter(g => g.ok === false);
  if (pr.state !== "OPEN") return html`<section class="status"><h2>${pr.state === "MERGED" ? "Merged" : "Closed"}</h2></section>`;
  const title = pr.draft ? "Still a draft" : wrong.length ? `${count(wrong.length, "thing")} to settle before the merge` : pr.merge.blocked ? "Not ready to merge" : "Nothing stands in the way";
  return html`<section class="status"><div class="title"><h2>${title}</h2>
      ${!pr.draft && !busy(pr) && html`<button class="button" onClick=${ask}>Ask garmrr again</button>`}</div>
    <ul>${pr.gates.map(g => html`<${Gate} key=${g.id} gate=${g}/>`)}</ul>
    ${!pr.draft && html`<div class="merge">${sure ? html`<p>${MERGE[pr.merge.method]} #${pr.number} into <code>${pr.base}</code>${wrong.length ? `, with ${wrong.map(g => g.name.toLowerCase()).join(" and ")} unsettled` : ""}?</p>
        <button class="button quiet" onClick=${() => set(false)}>Cancel</button><button class="button main" onClick=${async () => { await merge(); set(false); }}>Yes, merge</button>` :
      html`<p>${pr.merge.blocked ?? `Merges into ${pr.base} under your name.`}</p><button class=${cx("button", !wrong.length && "main")} disabled=${Boolean(pr.merge.blocked)} onClick=${() => set(true)}>${MERGE[pr.merge.method]}</button>`}</div>`}</section>`;
}

const Finding = ({thread, show}) => html`<li><button onClick=${() => show(thread)}>${thread.finding.severity && html`<${Chip} kind=${thread.finding.severity}>${thread.finding.severity}<//>`}
  <b>${thread.finding.title}</b><code>${thread.path.split("/").at(-1)}${thread.line ? ":" + thread.line : ""}</code></button></li>`;

function Overview({pr, act, show, ask, merge, comment}) {
  const found = pr.threads.filter(t => t.finding), open = found.filter(t => !t.resolved), closed = found.length - open.length;
  return html`<div class="overview"><div class="main-column">
      <${Status} pr=${pr} merge=${merge} ask=${ask}/>
      ${(pr.about || open.length > 0) && html`<section class="garmrr-said"><h2><${Dog} pose="tile" size=${22}/>What garmrr found${pr.overview && html`<a href=${pr.overview}>Full review<${Icon} name="out" size=${13}/></a>`}</h2>
        ${pr.garmrr.state === "outdated" && html`<p class="alert">This is about an older commit.</p>`}
        ${pr.about && html`<p class="about">${pr.about.split(/`([^`]+)`/).map((part, i) => i % 2 ? html`<code>${part}</code>` : part)}</p>`}
        ${open.length > 0 && html`<ul class="findings">${open.map(t => html`<${Finding} key=${t.id} thread=${t} show=${show}/>`)}</ul>`}
        ${closed > 0 && html`<p class="fine">${count(closed, "finding")} already closed.</p>`}</section>`}
      <section><h2>Description</h2>${pr.body ? html`<${Said} html=${pr.body}/>` : html`<p class="fine">No description.</p>`}</section>
      <section class="conversation"><h2>Conversation</h2>${pr.talk.map(c => html`<article key=${c.id} class="comment"><div class="by"><${Avatar} who=${c.author}/><b>${c.author.login}</b>
          <small>${c.review ? REVIEWED[c.review] + " " : ""}${ago(c.at)}</small></div>${c.html && html`<${Said} html=${c.html}/>`}</article>`)}
        <${Writer} label="Comment on this pull request" actions=${[["Comment", comment]]}/></section></div>
    <aside class="facts"><h2>Reviewers</h2>${pr.reviewers.length ? html`<ul>${pr.reviewers.map(who => html`<li><${Reviewer} who=${who} named/></li>`)}</ul>` : html`<p class="fine">Nobody was asked.</p>`}
      <h2>Checks</h2>${pr.checkList.length ? html`<ul class="check-list">${pr.checkList.map(c => { const state = /^(SUCCESS|NEUTRAL|SKIPPED)$/.test(c.state) ? "check" : /^(QUEUED|IN_PROGRESS|PENDING|WAITING|REQUESTED|EXPECTED)$/.test(c.state) ? "ring" : "cross";
        return html`<li class=${state}><${Icon} name=${state} size=${14}/>${c.url ? html`<a href=${c.url}>${c.name}</a>` : c.name}</li>`; })}</ul>` : html`<p class="fine">None on this commit.</p>`}</aside></div>`;
}

function Review({pr, draft, change, event, setEvent, submit, close}) {
  const box = useRef();
  const [sending, set] = useState(false);
  useEffect(() => box.current.querySelector("textarea").focus(), []);
  const needs = event === "REQUEST_CHANGES" || (event === "COMMENT" && !draft.comments.length), ready = !needs || draft.body.trim();
  const open = pr.findings.high + pr.findings.medium + pr.findings.other;
  const go = async () => {
    if (!ready || sending) return;
    set(true);
    await submit();
    set(false);
  };
  return html`<form class="review" ref=${box} role="dialog" aria-label="Your review" onSubmit=${e => { e.preventDefault(); go(); }} onKeyDown=${e => { if (e.key === "Escape") close(); if ((e.metaKey || e.ctrlKey) && e.key === "Enter") go(); }}>
    <h2>Your review</h2><fieldset>${Object.entries(EVENTS).map(([id, [name]]) => html`<label class=${cx(event === id && "on")}><input type="radio" name="event" checked=${event === id} disabled=${pr.mine && id !== "COMMENT"} onChange=${() => setEvent(id)}/>${name}</label>`)}</fieldset>
    ${pr.mine && html`<p class="fine">GitHub lets nobody approve their own pull request.</p>`}
    <textarea rows="4" aria-label="Summary" placeholder=${needs ? "What should change? (needed)" : "Summary (optional)"} value=${draft.body} onInput=${e => change({body: e.target.value})}></textarea>
    ${draft.comments.length > 0 && html`<p class="fine">Sends ${count(draft.comments.length, "line comment")} with it.</p>`}
    ${event === "APPROVE" && open > 0 && html`<p class="alert">${count(open, "finding")} from garmrr ${open === 1 ? "is" : "are"} still open.</p>`}
    <div class="acts"><button type="button" class="button quiet" onClick=${close}>Cancel</button><button class="button main" disabled=${!ready || sending}>${sending ? "Sending" : EVENTS[event][0]}</button></div></form>`;
}

const Rail = ({shown, here}) => html`<nav class="rail" aria-label="Queue">${shown.filter(s => s.pulls.length && s.id !== "merged").map(s => html`<div><h2>${s.title}<small>${s.pulls.length}</small></h2>
  ${s.pulls.map(pr => html`<a href=${path(pr)} class=${cx(path(pr) === here && "on")} aria-current=${path(pr) === here ? "page" : null}><b>${pr.title}</b><small>${pr.repo.split("/")[1]} #${pr.number}</small></a>`)}</div>`)}</nav>`;

export function Pull({repo, number, tab, call, useLive, go, tell, pressed, changed, shown, order}) {
  const root = `/api/pulls/${repo}/${number}`, here = `/${repo}/pull/${number}`;
  const {data: pr, error, refresh} = useLive(root);
  const [draft, change] = useDraft(`garmrr-draft:${repo.toLowerCase()}#${number}`);
  const [reviewing, setReviewing] = useState(false);
  const [event, setEvent] = useState("APPROVE");
  const [target, setTarget] = useState(null);
  const [passed, setPassed] = useState({});
  const [tree, setTree] = useState(true);

  const act = async (action, body, done) => {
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
  const start = kind => {
    setEvent(pr?.mine ? "COMMENT" : kind);
    setReviewing(true);
  };
  const tabs = files => go(here + (files ? "/files" : ""), true);
  const last = useRef(0);
  const after = kind => () => Date.now() - last.current < 1500 && pr?.state === "OPEN" && start(kind);
  Object.assign(pressed.current, {r: () => { last.current = Date.now(); }, a: after("APPROVE"), n: after("REQUEST_CHANGES"), c: after("COMMENT"), o: () => tabs(false),
    f: () => tab === "files" ? setTree(!tree) : tabs(true)});

  useEffect(() => {
    const thread = target && tab === "files" && document.getElementById("thread-" + target);
    if (!thread) return;
    thread.scrollIntoView({block: "center"});
    thread.focus({preventScroll: true});
    setTarget(null);
  }, [target, tab, pr]);

  if (!pr) return html`<main class="wait" role="status">${error ? html`<p>${error.message}</p><button class="button" onClick=${refresh}>Try again</button>` : html`<${Dog} size=${64}/><p>Fetching #${number}</p>`}</main>`;

  const files = pr.diffs.map(f => ({...f, viewed: passed[f.path] ?? f.viewed}));
  const threads = {
    reply: (thread, body) => act("replies", {comment: thread.comments[0].id, body}, "Reply sent"),
    resolve: thread => act("threads", {id: thread.id, resolved: !thread.resolved}, thread.resolved ? "Open again" : "Resolved"),
    add: comment => change({comments: [...draft.comments, {...comment, id: Date.now()}]}),
    drop: comment => change({comments: draft.comments.filter(c => c.id !== comment.id)}),
    say: comment => act("reviews", {event: "COMMENT", head: pr.head, comments: [comment]}, "Comment sent"),
    view: async (file, viewed) => {
      setPassed(old => ({...old, [file.path]: viewed}));
      if (!await act("viewed", {id: pr.id, path: file.path, viewed})) setPassed(old => ({...old, [file.path]: !viewed}));
    }};
  const submit = async () => {
    if (!await act("reviews", {event, body: draft.body, head: pr.head, comments: draft.comments}, `${EVENTS[event][1]} on #${number}`)) return;
    change({comments: [], body: ""});
    setReviewing(false);
  };
  const next = order[order.indexOf(here) + 1];
  const lost = draft.comments.filter(c => !files.some(f => f.path === c.path));
  return html`<div class="pull"><${Rail} shown=${shown} here=${here}/><main>
    <header class="pr"><a class="back" href="/"><${Icon} name="back"/>Queue</a>
      <h1>${pr.title} <span>#${number}</span></h1>
      <p><${Avatar} who=${pr.author} size=${20}/><b>${pr.author.login}</b><span>${repo}</span><span><code>${pr.branch}</code> into <code>${pr.base}</code></span><${Size} of=${pr}/><a href=${pr.url}>GitHub<${Icon} name="out" size=${13}/></a></p></header>
    ${error && html`<p class="alert" role="alert">${error.message}. This is what it looked like before.</p>`}
    <div class="bar"><div class="tabs" role="tablist"><button role="tab" aria-selected=${tab !== "files"} onClick=${() => tabs(false)}>Overview</button><button role="tab" aria-selected=${tab === "files"} onClick=${() => tabs(true)}>Files<small>${pr.files}</small></button></div>
      <div class="acts">${next && html`<a class="button quiet wide" href=${next + (tab === "files" ? "/files" : "")}>Next<${Icon} name="next"/></a>`}
      ${pr.state === "OPEN" && html`<button class="button main" onClick=${() => reviewing ? setReviewing(false) : start(draft.comments.length ? "COMMENT" : "APPROVE")} aria-expanded=${reviewing}>Review${draft.comments.length > 0 && html`<small>${draft.comments.length}</small>`}</button>`}</div>
      ${reviewing && html`<${Review} ...${{pr, draft, change, event, setEvent, submit}} close=${() => setReviewing(false)}/>`}</div>
    ${tab === "files" ? html`<div class=${cx("diffs", !tree && "alone")}>${tree && html`<${Tree} files=${files} threads=${pr.threads}/>`}<div>
        ${lost.length > 0 && html`<p class="alert">${count(lost.length, "unsent comment")} on files that are no longer part of this pull request. <button class="link" onClick=${() => change({comments: draft.comments.filter(c => !lost.includes(c))})}>Remove</button></p>`}
        ${files.length < pr.files && html`<p class="alert">GitHub lists only the first ${files.length} files here.</p>`}
        ${files.map(f => html`<${File} key=${f.path} file=${f} threads=${pr.threads.filter(t => t.path === f.path)} drafts=${draft.comments.filter(c => c.path === f.path)} act=${threads} writable=${pr.state === "OPEN"}/>`)}
        ${pr.threads.filter(t => !files.some(f => f.path === t.path)).map(t => html`<${Thread} key=${t.id} thread=${t} act=${threads}/>`)}</div></div>` :
      html`<${Overview} pr=${pr} act=${threads} show=${thread => { setTarget(thread.id); tabs(true); }} ask=${() => act("comments", {body: "/garmrr"}, "Asked garmrr for another review")}
        merge=${() => act("merge", {head: pr.head, method: pr.merge.method}, `Merged #${number}`)} comment=${body => act("comments", {body}, "Comment sent")}/>`}</main></div>`;
}
