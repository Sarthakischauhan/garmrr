// The pull requests that wait for the same move.
import {path} from "../data/route.mjs";
import {Fold} from "../ui/button.mjs";
import {cx} from "../ui/text.mjs";
import {html, useState} from "../vendor/preact.mjs";
import {Row} from "./row.mjs";

const FOLDED = ["drafts", "merged"];

export function Section({section: {id, title, pulls}, searching}) {
  const [open, set] = useState(!FOLDED.includes(id));
  const shown = pulls.length > 0 && (open || searching);
  return html`<section id=${id} class=${cx("section", !pulls.length && "empty")}>
    <h2><${Fold} open=${shown} disabled=${!pulls.length} onClick=${() => set(!open)}>${title}<small>${pulls.length || "Nothing here"}</small><//></h2>
    ${shown && pulls.map(pr => html`<${Row} key=${path(pr)} pr=${pr}/>`)}</section>`;
}
