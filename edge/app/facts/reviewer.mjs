// A reviewer and where they stand.
import {Avatar} from "../ui/avatar.mjs";
import {Icon} from "../ui/icon.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

const STANDING = {
  approved: ["check", "approved"],
  changes: ["cross", "asked for changes"],
  commented: ["talk", "commented"],
  asked: ["ring", "has not reviewed yet"]};

export function Reviewer({who, named}) {
  const [icon, standing] = STANDING[who.state], said = standing + (who.current ? "" : ", on an older commit"), title = `${who.login} ${said}`;
  return html`<span class=${cx("reviewer", who.state, !who.current && "old")} title=${title}><${Avatar} who=${who}/><i><${Icon} name=${icon} size=${10}/></i>
    ${named ? html`<span>${who.login} <small>${said}</small></span>` : html`<span class="sr">${title}</span>`}</span>`;
}
