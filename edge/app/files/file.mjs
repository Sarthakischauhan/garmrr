// One changed file: its diff, with conversations and the box to comment between the lines.
import {Size} from "../facts/size.mjs";
import {Fold} from "../ui/button.mjs";
import {cx} from "../ui/text.mjs";
import {Writer} from "../ui/writer.mjs";
import {html, useMemo, useState} from "../vendor/preact.mjs";
import {Hunk, Line} from "./line.mjs";
import {rows} from "./patch.mjs";
import {Thread, Unsent} from "./thread.mjs";

const LONG = 600;

export const anchor = path => "file-" + path;
const spot = ({side, line}) => side + line;
const from = ({start, line}) => start ?? line;

function useRange() {
  const [range, set] = useState(null);
  const pick = (row, further) => set(old => {
    const same = old?.side === row.side;
    if (further && same && row.line > from(old)) return {...row, start: from(old)};
    return same && old.line === row.line ? null : row;
  });
  const covers = row => range?.side === row.side && row.line >= from(range) && row.line <= range.line;
  return {range, pick, covers, clear: () => set(null)};
}

function Diff({file, head, threads, drafts, draft, act}) {
  const {range, pick, covers, clear} = useRange();
  const [all, showAll] = useState(false);
  const lines = useMemo(() => rows(file.patch), [file.patch]);
  const shown = all ? lines : lines.slice(0, LONG), inside = new Set(shown.map(spot));
  const placed = threads.filter(t => t.line && !t.outdated && inside.has(spot(t))), loose = threads.filter(t => !placed.includes(t));
  const comment = body => ({head, path: file.path, line: range.line, side: range.side, start: range.start, body});
  const later = text => {
    draft.add(comment(text));
    clear();
  };
  const now = async text => {
    const sent = await act.say(comment(text));
    if (sent) clear();
    return sent;
  };
  const between = row => [
    ...placed.filter(t => spot(t) === spot(row)).map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`),
    ...drafts.filter(c => spot(c) === spot(row)).map(c => html`<${Unsent} key=${c.id} comment=${c} drop=${draft.drop}/>`),
    ...range && spot(range) === spot(row) ? [html`<${Writer} key="writer" label=${range.start ? `Comment on lines ${range.start} to ${range.line}` : `Comment on line ${range.line}`} cancel=${clear}
      actions=${[{name: "Add to review", act: later}, {name: "Comment now", act: now}]}/>`] : []];
  return html`${loose.map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`)}
    <table class="diff"><colgroup><col class="n"/><col class="n"/><col class="add"/><col/></colgroup><tbody>${shown.map((row, i) => row.kind === "hunk" ? html`<${Hunk} key=${i} row=${row}/>` :
      html`<${Line} key=${i} row=${row} path=${file.path} pick=${pick} chosen=${covers(row)}/>${between(row).map((inner, n) => html`<tr key=${`${i}-${n}`} class="between"><td colspan="4">${inner}</td></tr>`)}`)}</tbody></table>
    ${lines.length > shown.length && html`<button type="button" class="more" onClick=${() => showAll(true)}>Show ${lines.length - shown.length} more lines</button>`}`;
}

const Bare = ({file, threads, act}) => html`${threads.map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`)}
  <p class="note">${file.status === "renamed" ? "Moved without changes." : "GitHub shows no diff for this file."}</p>`;

export function File({file, head, newer, threads, draft, act, writable}) {
  const [open, set] = useState(!file.viewed);
  const own = draft.comments.filter(c => c.path === file.path), drafts = own.filter(c => c.head === head), older = own.filter(c => c.head !== head);
  const view = () => {
    set(file.viewed);
    act.view(file, !file.viewed);
  };
  return html`<section class=${cx("file", !writable && "locked")} id=${anchor(file.path)}><header>
      <h3><${Fold} open=${open} onClick=${() => set(!open)}><span>${file.was && html`<i>${file.was} to </i>`}${file.path}</span><//></h3>${file.status !== "modified" && html`<small>${file.status}</small>`}<${Size} of=${file}/>
      <label class="viewed"><input type="checkbox" checked=${file.viewed} disabled=${newer} onChange=${view}/>Viewed</label></header>
    ${open && html`<div class="body">${older.map(c => html`<${Unsent} key=${c.id} comment=${c} drop=${draft.drop} older/>`)}
      <${file.patch ? Diff : Bare} ...${{file, head, threads, drafts, draft, act}}/></div>`}</section>`;
}
