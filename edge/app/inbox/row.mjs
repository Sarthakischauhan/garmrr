// One pull request in the queue, and why it is there.
import {path} from "../data/route.mjs";
import {Checks} from "../facts/checks.mjs";
import {Reviewer} from "../facts/reviewer.mjs";
import {Size} from "../facts/size.mjs";
import {State} from "../facts/state.mjs";
import {Avatar} from "../ui/avatar.mjs";
import {ago} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const MOST_FACES = 4;

export const Row = ({pr}) => html`<a class="row" href=${path(pr)}><${Avatar} who=${pr.author} size=${26}/>
  <span class="what"><b>${pr.title}</b><small>${pr.repo.split("/")[1]} #${pr.number}<i>·</i>${pr.author.login}${pr.why && html`<i>·</i><em>${pr.why}</em>`}</small></span>
  <${State} pr=${pr}/><${Checks} checks=${pr.checks}/>
  <span class="people">${pr.reviewers.slice(0, MOST_FACES).map(who => html`<${Reviewer} key=${who.login} who=${who}/>`)}</span>
  <${Size} of=${pr}/><time dateTime=${pr.updated}>${ago(pr.updated)}</time></a>`;
