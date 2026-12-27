// Lines added and removed.
import {html} from "../vendor/preact.mjs";

export const Size = ({of}) => html`<span class="size"><b>+${of.additions}</b> <s>−${of.deletions}</s></span>`;
