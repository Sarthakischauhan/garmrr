// Text that GitHub already turned into safe HTML.
import {html} from "../vendor/preact.mjs";
import {cx} from "./text.mjs";

export const Prose = ({html: body, finding}) => html`<div class=${cx("prose", finding && "finding")} dangerouslySetInnerHTML=${{__html: body}}></div>`;
