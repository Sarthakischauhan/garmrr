// The queue itself: every open pull request, under the person who has to move next.
import {SET_UP} from "../data/route.mjs";
import {Alert, Failed, Quiet} from "../ui/notice.mjs";
import {html} from "../vendor/preact.mjs";
import {Sidebar} from "./sidebar.mjs";
import {Section} from "./section.mjs";

const Limits = ({left, more}) => (left.length > 0 || more.length > 0) && html`<${Alert}>Not everything fits.
  ${left.length > 0 && ` Left out ${left.length} repositories without recent pushes.`}
  ${more.length > 0 && ` Only the newest 40 pull requests of ${more.join(", ")} are here.`}<//>`;

export function Inbox({queue: {data, error, refresh, search, repo, setRepo, sections}}) {
  if (!data) return html`<main>${error ? html`<${Failed} error=${error} retry=${refresh}/>` : html`<${Quiet}>Fetching your pull requests<//>`}</main>`;
  const searching = search.trim() !== "", found = sections.some(s => s.pulls.length);
  return html`<main class="inbox"><${Sidebar} ...${{sections, repo, setRepo}} all=${data.sections} repositories=${data.repositories}/>
    <div class="sections"><h1 class="sr">Review queue</h1>
      ${error && html`<${Alert} role="alert">${error.message}. This is what the queue looked like before.<//>`}
      ${data.checksHidden && html`<${Alert}>GitHub does not let garmrr read checks yet. <a href=${SET_UP}>Allow it in the app settings</a>.<//>`}
      <${Limits} left=${data.left} more=${data.more}/>
      ${searching && !found ? html`<${Quiet}>No pull request matches that.<//>` : sections.map(s => html`<${Section} key=${s.id} section=${s} searching=${searching}/>`)}</div></main>`;
}
