// What garmrr is doing with a pull request, in words and with its open findings.
import {Chip} from "../ui/chip.mjs";
import {Icon} from "../ui/icon.mjs";
import {ago, cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const DOING = {reviewing: "Reviewing", stalled: "Stalled", queued: "Queued", behind: "On an older commit", failed: "Gave up", outdated: "New commits", none: "Not reviewed",
  safe: "All clear", unsure: "Partly checked", block: "Reviewed", call: "Reviewed"};
const BUSY = ["reviewing", "stalled", "queued", "behind"], WORTH_SAYING = [...BUSY, "failed", "outdated"];

export const busy = pr => BUSY.includes(pr.garmrr.state);
export const doing = pr => DOING[pr.garmrr.state] + (busy(pr) ? " " + ago(pr.garmrr.since) : "");
export const unsettled = pr => pr.findings.high + pr.findings.medium + pr.findings.other;

export function State({pr}) {
  const {high, medium, other} = pr.findings, {state} = pr.garmrr;
  return html`<span class="state">
    ${high > 0 && html`<${Chip} kind="high">${high} high<//>`}
    ${medium > 0 && html`<${Chip} kind="medium">${medium} medium<//>`}
    ${other > 0 && html`<${Chip}>${other} open<//>`}
    ${(!unsettled(pr) || WORTH_SAYING.includes(state)) && html`<span class=${cx("doing", state)}>${state === "safe" && html`<${Icon} name="check" size=${14}/>`}${doing(pr)}</span>`}</span>`;
}
