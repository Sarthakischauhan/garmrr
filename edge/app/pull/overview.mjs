// The Overview tab: what blocks the merge, what garmrr found, the description, the conversation, reviewers and checks.
import {CheckList} from "../facts/checks.mjs";
import {Reviewer} from "../facts/reviewer.mjs";
import {Byline} from "../ui/avatar.mjs";
import {Prose} from "../ui/prose.mjs";
import {ago} from "../ui/text.mjs";
import {Writer} from "../ui/writer.mjs";
import {html} from "../vendor/preact.mjs";
import {Found} from "./found.mjs";
import {Status} from "./status.mjs";

const REVIEWED = {APPROVED: "approved ", CHANGES_REQUESTED: "asked for changes ", DISMISSED: "had a review withdrawn ", COMMENTED: "commented "};

const Conversation = ({talk, comment}) => html`<section class="conversation"><h2>Conversation</h2>
  ${talk.map(c => html`<article key=${c.id}><${Byline} who=${c.author}>${REVIEWED[c.review]}${ago(c.at)}<//>${c.html && html`<${Prose} html=${c.html}/>`}</article>`)}
  <${Writer} label="Comment on this pull request" actions=${[{name: "Comment", act: comment}]}/></section>`;

const Beside = ({reviewers, checks}) => html`<aside class="beside">
  <h2>Reviewers</h2>${reviewers.length ? html`<ul>${reviewers.map(who => html`<li key=${who.login}><${Reviewer} who=${who} named/></li>`)}</ul>` : html`<p class="fine">Nobody was asked.</p>`}
  <h2>Checks</h2>${checks.length ? html`<${CheckList} checks=${checks}/>` : html`<p class="fine">None on this commit.</p>`}</aside>`;

export const Overview = ({pr, act, show}) => html`<div class="overview"><div>
    <${Status} pr=${pr} act=${act}/><${Found} pr=${pr} show=${show}/>
    <section><h2>Description</h2>${pr.body ? html`<${Prose} html=${pr.body}/>` : html`<p class="fine">No description.</p>`}</section>
    <${Conversation} talk=${pr.talk} comment=${act.comment}/></div>
  <${Beside} reviewers=${pr.reviewers} checks=${pr.checkList}/></div>`;
