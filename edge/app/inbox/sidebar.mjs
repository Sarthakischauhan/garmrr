// Beside the queue: which repository, a way to each section, and what garmrr is doing.
import {path} from "../data/route.mjs";
import {busy, doing} from "../facts/state.mjs";
import {Dog} from "../ui/dog.mjs";
import {Icon} from "../ui/icon.mjs";
import {count, cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const Repository = ({names, value, change}) => html`<label class="pick"><span class="sr">Repository</span>
  <select value=${value} onChange=${e => change(e.target.value)}><option value="">All repositories</option>${names.map(name => html`<option value=${name}>${name}</option>`)}</select>
  <${Icon} name="down"/></label>`;

function Watch({pulls}) {
  const now = pulls.filter(busy);
  return html`<aside class="watch"><${Dog} size=${56} pose=${now.length ? "awake" : "asleep"}/><div>
    <h2>${now.length ? `garmrr is on ${count(now.length, "pull request")}` : "garmrr is resting"}</h2>
    ${now.length ? html`<ul>${now.map(pr => html`<li><a href=${path(pr)}>${pr.repo.split("/")[1]} #${pr.number}</a><span>${doing(pr)}</span></li>`)}</ul>` :
      html`<p>It wakes on the next push.</p>`}</div></aside>`;
}

export function Sidebar({sections, all, repositories, repo, setRepo}) {
  const jump = id => e => {
    e.preventDefault();
    document.getElementById(id).scrollIntoView({behavior: "smooth"});
  };
  return html`<nav class="sidebar" aria-label="Sections"><${Repository} names=${repositories} value=${repo} change=${setRepo}/>
    <ul>${sections.map(({id, title, pulls}) => html`<li><a href=${"#" + id} class=${cx(!pulls.length && "none")} onClick=${jump(id)}>${title}<small>${pulls.length}</small></a></li>`)}</ul>
    <${Watch} pulls=${all.flatMap(s => s.pulls)}/></nav>`;
}
