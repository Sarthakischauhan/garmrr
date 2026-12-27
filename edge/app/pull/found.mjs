// garmrr's own words about a pull request, and a way to each open finding.
import {Chip} from "../ui/chip.mjs";
import {Dog} from "../ui/dog.mjs";
import {Icon} from "../ui/icon.mjs";
import {Alert} from "../ui/notice.mjs";
import {count} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const About = ({text}) => html`<p class="about">${text.split(/`([^`]+)`/).map((part, i) => i % 2 ? html`<code>${part}</code>` : part)}</p>`;

const Finding = ({thread, show}) => html`<li><button type="button" onClick=${() => show(thread)}>${thread.finding.severity && html`<${Chip} kind=${thread.finding.severity}>${thread.finding.severity}<//>`}
  <b>${thread.finding.title}</b><code>${thread.path.split("/").at(-1)}${thread.line ? ":" + thread.line : ""}</code></button></li>`;

export function Found({pr, show}) {
  const all = pr.threads.filter(t => t.finding), open = all.filter(t => !t.resolved), closed = all.length - open.length;
  if (!pr.about && !open.length) return null;
  return html`<section class="found"><h2><${Dog} pose="tile" size=${22}/>What garmrr found${pr.overview && html`<a href=${pr.overview}>Full review<${Icon} name="out" size=${13}/></a>`}</h2>
    ${pr.garmrr.state === "outdated" && html`<${Alert}>This is about an older commit.<//>`}
    ${pr.about && html`<${About} text=${pr.about}/>`}
    ${open.length > 0 && html`<ul class="findings">${open.map(t => html`<${Finding} key=${t.id} thread=${t} show=${show}/>`)}</ul>`}
    ${closed > 0 && html`<p class="fine">${count(closed, "finding")} already closed.</p>`}</section>`;
}
