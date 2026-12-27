// One line of the diff, with the button that starts a comment on it.
import {Icon} from "../ui/icon.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";
import {colored} from "./colors.mjs";

const SIGNS = {added: "+", removed: "−"};

export const Hunk = ({row}) => html`<tr class="hunk"><td class="n"></td><td class="n"></td><td></td><td>${row.text || `Line ${row.line}`}</td></tr>`;

export const Line = ({row, path, pick, chosen}) => html`<tr class=${cx(row.kind, chosen && "chosen")}>
  <td class="n">${row.before ?? ""}</td><td class="n">${row.after ?? ""}</td>
  <td class="add"><button type="button" onClick=${e => pick(row, e.shiftKey)} aria-label=${`Comment on line ${row.line}`}><${Icon} name="plus" size=${12}/></button></td>
  <td class="code"><span class="sign" aria-hidden="true">${SIGNS[row.kind]}</span><span>${colored(row.text, path).map(([kind, text]) => kind ? html`<span class=${kind}>${text}</span>` : text)}</span></td></tr>`;
