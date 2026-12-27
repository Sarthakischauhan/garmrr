// The changed files with garmrr's findings, people's comments and your unsent ones between the lines.
import {colored, rows} from "./diff.mjs";
import {Avatar, Icon, Said, Severity, Size, ago, cx} from "./parts.mjs";
import {html, useEffect, useMemo, useRef, useState} from "./vendor/preact.mjs";

const LONG = 600;
const send = (e, act) => (e.metaKey || e.ctrlKey) && e.key === "Enter" && (e.preventDefault(), act());

export function Writer({label, start = "", actions, cancel, keep}) {
  const [text, set] = useState(start);
  const [sending, setSending] = useState(false);
  const field = useRef();
  useEffect(() => { if (cancel) field.current.focus(); }, []);
  const run = async act => {
    if (sending || !text.trim()) return;
    setSending(true);
    if (await act(text) !== false) set("");
    setSending(false);
  };
  return html`<div class="writer"><textarea ref=${field} aria-label=${label} placeholder=${label} rows="3" value=${text} onInput=${e => { set(e.target.value); keep?.(e.target.value); }}
      onKeyDown=${e => { send(e, () => run(actions[0][1])); if (e.key === "Escape" && cancel && !text.trim()) cancel(); }}></textarea>
    <div class="acts">${cancel && html`<button class="button quiet" onClick=${cancel}>Cancel</button>`}
      ${actions.toReversed().map(([name, act], i) => html`<button class=${cx("button", i === actions.length - 1 && "main")} disabled=${sending || !text.trim()} onClick=${() => run(act)}>${name}</button>`)}</div></div>`;
}

export function Thread({thread, act}) {
  const [open, set] = useState(!thread.resolved);
  const [writing, write] = useState(false);
  useEffect(() => set(!thread.resolved), [thread.resolved]);
  const [first] = thread.comments, {finding} = thread;
  const place = thread.line ? null : thread.outdated ? `On an older version${thread.was ? `, line ${thread.was}` : ""}` : "On the whole file";
  return html`<article class=${cx("thread", finding && "found", thread.resolved && "done")} id=${"thread-" + thread.id} tabindex="-1">
    <button class="head" onClick=${() => set(!open)} aria-expanded=${open}>${first && html`<${Avatar} who=${first.author}/>`}
      <b>${finding?.title ?? first?.author.login}${!open && !finding && html`<span>${first?.text}</span>`}</b><small>${thread.resolved ? "Resolved" : place ?? ""}</small><${Icon} name="down"/></button>
    ${open && html`<div class="talk">${thread.comments.map((c, i) => html`<div class="comment" key=${c.id}>
        ${i === 0 && finding ? html`<${Severity} finding=${finding}/>` : html`<div class="by"><${Avatar} who=${c.author} size=${20}/><b>${c.author.login}</b><small>${ago(c.at)}</small></div>`}
        <div class=${cx(i === 0 && finding && "plain")}><${Said} html=${c.html}/></div></div>`)}
      ${writing ? html`<${Writer} label="Reply" cancel=${() => write(false)} actions=${[["Reply", async text => { const sent = await act.reply(thread, text); if (sent) write(false); return sent; }]]}/>` :
        html`<div class="acts">${thread.canResolve && html`<button class="button quiet" onClick=${() => act.resolve(thread)}>${thread.resolved ? "Open again" : "Resolve"}</button>`}
          ${thread.canReply && html`<button class="button" onClick=${() => write(true)}>Reply</button>`}</div>`}</div>`}</article>`;
}

const Draft = ({draft, act}) => html`<article class="thread draft"><div class="talk"><div class="by"><b>You</b><small>Not sent yet${draft.start ? `, lines ${draft.start} to ${draft.line}` : ""}</small>
  <button class="button quiet" onClick=${() => act.drop(draft)}>Remove</button></div><p>${draft.body}</p></div></article>`;

const Line = ({row, path, pick, chosen}) => html`<tr class=${cx(row.kind, chosen && "chosen")}>
  <td class="n">${row.before ?? ""}</td><td class="n">${row.after ?? ""}</td>
  <td class="add"><button onClick=${e => pick(row, e.shiftKey)} aria-label=${`Comment on line ${row.line}`}><${Icon} name="plus" size=${12}/></button></td>
  <td class="code"><span class="sign" aria-hidden="true">${row.kind === "added" ? "+" : row.kind === "removed" ? "−" : ""}</span><span>${colored(row.text, path).map(([kind, text]) => kind ? html`<span class=${kind}>${text}</span>` : text)}</span></td></tr>`;

export function File({file, threads, drafts, act, writable}) {
  const [open, set] = useState(!file.viewed);
  const [all, showAll] = useState(false);
  const [at, pick] = useState(null);
  const lines = useMemo(() => rows(file.patch ?? ""), [file.patch]);
  const shown = all ? lines : lines.slice(0, LONG);
  const inside = new Set(shown.map(r => r.side + r.line));
  const placed = thread => thread.line && !thread.outdated && inside.has(thread.side + thread.line);
  const loose = threads.filter(t => !placed(t));
  const on = (list, row) => row.side ? list.filter(x => x.side === row.side && x.line === row.line) : [];
  const choose = (row, further) => pick(old => further && old && old.side === row.side && row.line > (old.start ?? old.line) ? {...row, start: old.start ?? old.line} :
    old?.line === row.line && old.side === row.side ? null : row);
  const view = () => {
    set(file.viewed);
    act.view(file, !file.viewed);
  };
  return html`<section class=${cx("file", !writable && "locked")} id=${"file-" + file.path}><header><button class="fold" onClick=${() => set(!open)} aria-expanded=${open} aria-label=${"Show " + file.path}><${Icon} name="down"/></button>
      <h3>${file.was && html`<span>${file.was} to </span>`}${file.path}</h3>${file.status !== "modified" && html`<small>${file.status}</small>`}<${Size} of=${file}/>
      <label class="viewed"><input type="checkbox" checked=${file.viewed} onChange=${view}/>Viewed</label></header>
    ${open && html`<div class="body">${loose.map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`)}
      ${!file.patch ? html`<p class="note">${file.status === "renamed" ? "Moved without changes." : "GitHub shows no diff for this file."}</p>` : html`<table><colgroup><col class="n"/><col class="n"/><col class="add"/><col/></colgroup><tbody>
        ${shown.map((row, i) => row.kind === "hunk" ? html`<tr key=${i} class="hunk"><td class="n"></td><td class="n"></td><td></td><td>${row.text || `Line ${row.line}`}</td></tr>` : html`
          <${Line} key=${i} row=${row} path=${file.path} pick=${choose} chosen=${at?.side === row.side && row.line <= at.line && row.line >= (at.start ?? at.line)}/>
          ${[...on(threads.filter(placed), row).map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`), ...on(drafts, row).map(d => html`<${Draft} key=${d.id} draft=${d} act=${act}/>`),
            at?.side === row.side && at.line === row.line && html`<${Writer} key="writer" label=${at.start ? `Comment on lines ${at.start} to ${at.line}` : `Comment on line ${at.line}`} cancel=${() => pick(null)} actions=${[
              ["Add to review", text => { act.add({path: file.path, line: at.line, side: at.side, start: at.start, body: text}); pick(null); }],
              ["Comment now", async text => { const sent = await act.say({path: file.path, line: at.line, side: at.side, start: at.start, body: text}); if (sent) pick(null); return sent; }]]}/>`]
            .filter(Boolean).map((inner, n) => html`<tr key=${`${i}-${n}`} class="between"><td colspan="4">${inner}</td></tr>`)}`)}</tbody></table>
        ${lines.length > shown.length && html`<button class="more" onClick=${() => showAll(true)}>Show ${lines.length - shown.length} more lines</button>`}`}</div>`}</section>`;
}

export function Tree({files, threads}) {
  const folders = Map.groupBy(files, f => f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "");
  const open = file => threads.filter(t => t.path === file.path && !t.resolved).length;
  return html`<nav class="tree" aria-label="Changed files">${[...folders].map(([folder, inside]) => html`<div>${folder && html`<h4 title=${folder}>${folder}</h4>`}
    ${inside.map(f => html`<button class=${cx(f.viewed && "seen")} title=${f.path} onClick=${() => document.getElementById("file-" + f.path).scrollIntoView()}>
      <span>${f.path.slice(folder && folder.length + 1)}</span>${open(f) > 0 && html`<b>${open(f)}</b>`}${f.viewed && html`<${Icon} name="check" size=${12}/>`}</button>`)}</div>`)}</nav>`;
}
