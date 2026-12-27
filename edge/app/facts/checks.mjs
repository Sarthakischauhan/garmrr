// The checks of a commit, as one line or one by one.
import {Icon} from "../ui/icon.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const PASSED = ["SUCCESS", "NEUTRAL", "SKIPPED"], RUNNING = ["QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED", "EXPECTED"];
const iconOf = state => PASSED.includes(state) ? "check" : RUNNING.includes(state) ? "ring" : "cross";

export function Checks({checks}) {
  if (!checks) return html`<span class="checks none" title="No checks"><${Icon} name="dash"/></span>`;
  const {failed, running, passed} = checks;
  const [icon, said] = failed ? ["cross", `${failed} failed`] : running ? ["ring", `${running} running`] : ["check", `${passed} passed`];
  return html`<span class=${cx("checks", icon)} title=${`Checks: ${said}`}><${Icon} name=${icon}/><span>${said}</span></span>`;
}

export const CheckList = ({checks}) => html`<ul class="check-list">${checks.map(({name, state, url}) => html`<li class=${iconOf(state)}>
  <${Icon} name=${iconOf(state)} size=${14}/>${url ? html`<a href=${url}>${name}</a>` : name}</li>`)}</ul>`;
