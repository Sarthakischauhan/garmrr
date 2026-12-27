// The queue beside an open pull request.
import {path} from "../data/route.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const Item = ({pr, on}) => html`<a href=${path(pr)} class=${cx(on && "on")} aria-current=${on ? "page" : null}><b>${pr.title}</b><small>${pr.repo.split("/")[1]} #${pr.number}</small></a>`;

export const Rail = ({sections, here}) => html`<nav class="rail" aria-label="Queue">${sections.filter(s => s.pulls.length && s.id !== "merged").map(s => html`<div>
  <h2>${s.title}<small>${s.pulls.length}</small></h2>${s.pulls.map(pr => html`<${Item} key=${path(pr)} pr=${pr} on=${path(pr) === path(here)}/>`)}</div>`)}</nav>`;
