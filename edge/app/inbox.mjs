// The queue itself: every open pull request, under the person who has to move next.
import {Dog} from "./dog.mjs";
import {Avatar, Checks, Garmrr, Icon, Reviewer, Size, ago, busy, count, cx, doing, path} from "./parts.mjs";
import {html, useState} from "./vendor/preact.mjs";

const Row = ({pr, picked}) => html`<a class=${cx("row", picked && "picked")} href=${path(pr)} data-pull=${path(pr)} aria-current=${picked ? "true" : null}>
  <${Avatar} who=${pr.author} size=${26}/>
  <span class="what"><b>${pr.title}</b><small>${pr.repo.split("/")[1]} #${pr.number}<i>·</i>${pr.author.login}${pr.why && html`<i>·</i><em>${pr.why}</em>`}</small></span>
  <${Garmrr} pr=${pr}/><${Checks} checks=${pr.checks}/>
  <span class="people">${pr.reviewers.slice(0, 4).map(who => html`<${Reviewer} key=${who.login} who=${who}/>`)}</span>
  <${Size} of=${pr}/><time dateTime=${pr.updated}>${ago(pr.updated)}</time></a>`;

function Section({section, picked, wanted}) {
  const [open, set] = useState(section.id !== "merged" && section.id !== "drafts");
  const {pulls} = section, shown = pulls.length > 0 && (open || wanted);
  return html`<section id=${section.id} class=${cx("section", !pulls.length && "empty")}>
    <h2><button onClick=${() => set(!open)} aria-expanded=${Boolean(shown)} disabled=${!pulls.length}><${Icon} name="down"/>${section.title}<small>${pulls.length || "Nothing here"}</small></button></h2>
    ${shown && html`<div class="rows">${pulls.map(pr => html`<${Row} key=${path(pr)} pr=${pr} picked=${picked === path(pr)}/>`)}</div>`}</section>`;
}

function Watch({pulls}) {
  const now = pulls.filter(busy);
  return html`<aside class="watch"><${Dog} size=${56} pose=${now.length ? "awake" : "asleep"}/>
    <div><h2>${now.length ? `garmrr is on ${count(now.length, "pull request")}` : "garmrr is resting"}</h2>
    ${now.length ? html`<ul>${now.map(pr => html`<li><a href=${path(pr)}>${pr.repo.split("/")[1]} #${pr.number}</a><span>${doing(pr)}</span></li>`)}</ul>` : html`<p>It wakes on the next push.</p>`}</div></aside>`;
}

export function Inbox({queue: {data, error, refresh}, shown, only, setOnly, picked, wanted}) {
  if (!data) return html`<main class="inbox"><div class="wait" role="status">${error ? html`<p>${error.message}</p><button class="button" onClick=${refresh}>Try again</button>` : html`<${Dog} size=${64}/><p>Fetching your pull requests</p>`}</div></main>`;
  const total = shown.reduce((n, s) => n + s.pulls.length, 0);
  return html`<main class="inbox"><nav class="side" aria-label="Sections">
      <label class="pick"><span class="sr">Repository</span><select value=${only} onChange=${e => setOnly(e.target.value)}><option value="">All repositories</option>
        ${data.repositories.map(name => html`<option value=${name}>${name}</option>`)}</select><${Icon} name="down"/></label>
      <ul>${shown.map(s => html`<li><a href=${"#" + s.id} class=${cx(!s.pulls.length && "none")} onClick=${e => { e.preventDefault(); document.getElementById(s.id).scrollIntoView({behavior: "smooth"}); }}>${s.title}<small>${s.pulls.length}</small></a></li>`)}</ul>
      <${Watch} pulls=${shown.flatMap(s => s.pulls)}/></nav>
    <div class="sections"><h1 class="sr">Review queue</h1>
      ${error && html`<p class="alert" role="alert">${error.message}. This is what the queue looked like before.</p>`}
      ${data.checksHidden && html`<p class="alert">GitHub does not let garmrr read checks yet. <a href="https://github.com/Sarthakischauhan/garmrr/blob/main/docs/queue.md#set-up">Allow it in the app settings</a>.</p>`}
      ${(data.left.length > 0 || data.more.length > 0) && html`<p class="alert">Not everything fits. ${data.left.length > 0 && `Left out ${data.left.length} repositories without recent pushes. `}${data.more.length > 0 && `Only the newest 40 pull requests of ${data.more.join(", ")} are here.`}</p>`}
      ${wanted && !total ? html`<div class="wait"><${Dog} size=${64}/><p>No pull request matches that.</p></div>` : shown.map(s => html`<${Section} key=${s.id} section=${s} picked=${picked} wanted=${wanted}/>`)}
    </div></main>`;
}
