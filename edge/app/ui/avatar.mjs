// A person's picture, or their initials, and the line above what they wrote.
import {html} from "../vendor/preact.mjs";

export const Avatar = ({who, size = 22}) => who.avatar ?
  html`<img class="avatar" src=${who.avatar} width=${size} height=${size} alt="" loading="lazy"/>` :
  html`<span class="avatar" style=${{width: size + "px", height: size + "px", fontSize: size * .42 + "px"}} aria-hidden="true">${who.login.slice(0, 2)}</span>`;

export const Byline = ({who, children}) => html`<div class="byline"><${Avatar} who=${who} size=${20}/><b>${who.login}</b><small>${children}</small></div>`;
