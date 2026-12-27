// A pixel label, the way garmrr's own comments show severity and model.
import {html} from "../vendor/preact.mjs";
import {cx} from "./text.mjs";

export const Chip = ({kind, children}) => html`<span class=${cx("chip", kind)}>${children}</span>`;
