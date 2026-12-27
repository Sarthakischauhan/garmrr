// Every button. With an href it is a link that looks like one.
import {html} from "../vendor/preact.mjs";
import {Icon} from "./icon.mjs";
import {cx} from "./text.mjs";

export const Button = ({kind, class: more, ...rest}) => rest.href ? html`<a ...${rest} class=${cx("button", kind, more)}/>` :
  html`<button type="button" ...${rest} class=${cx("button", kind, more)}/>`;

export const Round = ({label, class: more, ...rest}) => html`<button type="button" ...${rest} class=${cx("round", more)} aria-label=${label} title=${label}/>`;

export const Fold = ({open, end, children, class: more, ...rest}) => html`<button type="button" ...${rest} class=${cx("fold", more)} aria-expanded=${Boolean(open)}>
  ${!end && html`<${Icon} name="down"/>`}${children}${end && html`<${Icon} name="down"/>`}</button>`;
