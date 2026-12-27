// Small pieces that the queue and the pull request page share.
import {html} from "./vendor/preact.mjs";

export const cx = (...names) => names.filter(Boolean).join(" ");
export const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;
export const path = pr => `/${pr.repo}/pull/${pr.number}`;

export function ago(at) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(at)) / 60000));
  if (minutes < 1) return "now";
  if (minutes < 60) return minutes + "m";
  if (minutes < 1440) return Math.floor(minutes / 60) + "h";
  return Math.floor(minutes / 1440) + "d";
}

const ICONS = {
  check: "M3 8.5l3.2 3.2L13 5", cross: "M4 4l8 8M12 4l-8 8", ring: "M8 3a5 5 0 1 0 0 10A5 5 0 0 0 8 3z", dash: "M4 8h8",
  down: "M4 6l4 4 4-4", back: "M9.5 3.5L5 8l4.5 4.5", next: "M6.5 3.5L11 8l-4.5 4.5", plus: "M8 3v10M3 8h10", search: "M7 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM10 10l3.5 3.5",
  out: "M9 3h4v4M13 3L7.5 8.5M11 9.5V13H3V5h3.5", talk: "M3 4h10v7H8l-3 2.5V11H3z", files: "M4 2.5h5l3 3v8H4zM9 2.5v3h3",
  sun: "M8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M12.6 3.4l-1.1 1.1M4.5 11.5l-1.1 1.1",
  moon: "M13 9.5A5.5 5.5 0 0 1 6.5 3a5.5 5.5 0 1 0 6.5 6.5z"};
export const Icon = ({name, size = 16}) => html`<svg class="icon" width=${size} height=${size} viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${ICONS[name]}/></svg>`;

export const Avatar = ({who, size = 22}) => who.avatar ?
  html`<img class="avatar" src=${who.avatar} width=${size} height=${size} alt="" loading="lazy"/>` :
  html`<span class="avatar" style=${{width: size + "px", height: size + "px", fontSize: size * .42 + "px"}} aria-hidden="true">${who.login.slice(0, 2)}</span>`;

const STANDING = {approved: ["check", "approved"], changes: ["cross", "asked for changes"], commented: ["talk", "commented"], asked: ["ring", "has not reviewed yet"]};
export const Reviewer = ({who, named}) => {
  const [icon, said] = STANDING[who.state];
  const title = `${who.login} ${said}${who.current ? "" : ", on an older commit"}`;
  return html`<span class=${cx("reviewer", who.state, !who.current && "old")} title=${title}><${Avatar} who=${who}/><i><${Icon} name=${icon} size=${10}/></i>
    ${named ? html`<span>${who.login}</span><small>${said}${who.current ? "" : ", on an older commit"}</small>` : html`<span class="sr">${title}</span>`}</span>`;
};

export const Chip = ({kind, children}) => html`<span class=${cx("chip", kind)}>${children}</span>`;
export const Severity = ({finding}) => html`<span class="chips">${finding.severity && html`<${Chip} kind=${finding.severity}>${finding.severity}<//>`}
  ${finding.reproduced && html`<${Chip} kind="proof">reproduced<//>`}${finding.tested && html`<${Chip} kind="proof">fix tested<//>`}
  ${finding.profile && html`<${Chip}>${finding.profile} profile<//>`}${finding.model && html`<${Chip}>${finding.model}<//>`}</span>`;

const DOING = {reviewing: "Reviewing", stalled: "Stalled", queued: "Queued", behind: "On an older commit", failed: "Gave up", outdated: "New commits", none: "Not reviewed",
  safe: "All clear", unsure: "Partly checked", block: "Reviewed", call: "Reviewed"};
export const busy = pr => ["reviewing", "stalled", "queued", "behind"].includes(pr.garmrr.state);
export const doing = pr => DOING[pr.garmrr.state] + (busy(pr) ? " " + ago(pr.garmrr.since) : "");

export function Garmrr({pr}) {
  const {high, medium, other} = pr.findings, open = high + medium + other;
  return html`<span class="garmrr">
    ${high > 0 && html`<${Chip} kind="high">${high} high<//>`}${medium > 0 && html`<${Chip} kind="medium">${medium} medium<//>`}${other > 0 && html`<${Chip}>${other} open<//>`}
    ${(!open || busy(pr) || ["failed", "outdated"].includes(pr.garmrr.state)) && html`<span class=${cx("doing", pr.garmrr.state)}>${pr.garmrr.state === "safe" && html`<${Icon} name="check" size=${14}/>`}${doing(pr)}</span>`}</span>`;
}

export const Checks = ({checks}) => {
  if (!checks) return html`<span class="checks none" title="No checks"><${Icon} name="dash"/></span>`;
  const [icon, said] = checks.failed ? ["cross", `${checks.failed} failed`] : checks.running ? ["ring", `${checks.running} running`] : ["check", `${checks.passed} passed`];
  return html`<span class=${cx("checks", icon)} title=${`Checks: ${said}`}><${Icon} name=${icon}/><span>${said}</span></span>`;
};

export const Size = ({of}) => html`<span class="size"><b>+${of.additions}</b> <s>−${of.deletions}</s></span>`;
export const Said = ({html: body}) => html`<div class="said" dangerouslySetInnerHTML=${{__html: body}}></div>`;
