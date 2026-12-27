// What stands between a pull request and its merge, and the merge.
import {busy} from "../facts/state.mjs";
import {Button} from "../ui/button.mjs";
import {Icon} from "../ui/icon.mjs";
import {count, cx} from "../ui/text.mjs";
import {html, useState} from "../vendor/preact.mjs";

const METHODS = {MERGE: "Merge", SQUASH: "Squash and merge", REBASE: "Rebase and merge"};

function Gate({gate: {name, detail, ok}}) {
  const [look, icon] = ok === true ? ["good", "check"] : ok === false ? ["bad", "cross"] : ["open", "ring"];
  return html`<li class=${cx("gate", look)}><${Icon} name=${icon}/><b>${name}</b><span>${detail}</span></li>`;
}

function Merge({pr, wrong, merge}) {
  const [sure, set] = useState(null), {method} = pr.merge, blocked = pr.newer ? "Look at the new commits first" : pr.merge.blocked;
  const unsettled = wrong.length ? `, with ${wrong.map(g => g.name.toLowerCase()).join(" and ")} unsettled` : "";
  const run = async () => {
    await merge(sure);
    set(null);
  };
  if (sure === pr.head && !blocked) return html`<div class="merge"><p>${METHODS[method]} #${pr.number} into <code>${pr.base}</code>${unsettled}?</p>
    <${Button} kind="quiet" onClick=${() => set(null)}>Cancel<//><${Button} kind="main" onClick=${run}>Yes, merge<//></div>`;
  return html`<div class="merge"><p>${blocked ?? `Merges into ${pr.base} under your name.`}</p>
    <${Button} kind=${!wrong.length && "main"} disabled=${Boolean(blocked)} onClick=${() => set(pr.head)}>${METHODS[method]}<//></div>`;
}

function headline(pr, wrong) {
  if (pr.draft) return "Still a draft";
  if (wrong.length) return `${count(wrong.length, "thing")} to settle before the merge`;
  return pr.merge.blocked || pr.newer ? "Not ready to merge" : "Nothing stands in the way";
}

export function Status({pr, act}) {
  const wrong = pr.gates.filter(g => g.ok === false);
  if (pr.state !== "OPEN") return html`<section class="status"><h2>${pr.state === "MERGED" ? "Merged" : "Closed"}</h2></section>`;
  return html`<section class="status"><div class="title"><h2>${headline(pr, wrong)}</h2>${!pr.draft && !busy(pr) && html`<${Button} onClick=${act.ask}>Ask garmrr again<//>`}</div>
    <ul>${pr.gates.map(g => html`<${Gate} key=${g.id} gate=${g}/>`)}</ul>${!pr.draft && html`<${Merge} pr=${pr} wrong=${wrong} merge=${act.merge}/>`}</section>`;
}
