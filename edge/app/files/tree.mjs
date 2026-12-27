// The changed files by folder, with how many conversations are open in each.
import {Icon} from "../ui/icon.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";
import {anchor} from "./file.mjs";

const folderOf = path => path.slice(0, Math.max(0, path.lastIndexOf("/")));

const Leaf = ({file, open}) => html`<button type="button" class=${cx(file.viewed && "seen")} title=${file.path} onClick=${() => document.getElementById(anchor(file.path)).scrollIntoView()}>
  <span>${file.path.split("/").at(-1)}</span>${open > 0 && html`<b>${open}</b>`}${file.viewed && html`<${Icon} name="check" size=${12}/>`}</button>`;

export function Tree({files, threads}) {
  const folders = Map.groupBy(files, f => folderOf(f.path)), open = file => threads.filter(t => t.path === file.path && !t.resolved).length;
  return html`<nav class="tree" aria-label="Changed files">${[...folders].map(([folder, inside]) => html`<div>${folder && html`<h4 title=${folder}>${folder}</h4>`}
    ${inside.map(f => html`<${Leaf} key=${f.path} file=${f} open=${open(f)}/>`)}</div>`)}</nav>`;
}
