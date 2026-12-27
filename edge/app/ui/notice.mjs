// What stands in for content: the dog while something loads or when nothing is there, a failure to try again, and a line of warning.
import {html} from "../vendor/preact.mjs";
import {Button} from "./button.mjs";
import {Dog} from "./dog.mjs";

export const Quiet = ({children}) => html`<div class="quiet-page" role="status"><${Dog} size=${64}/><p>${children}</p></div>`;

export const Failed = ({error, retry}) => html`<div class="quiet-page" role="alert"><p>${error.message}</p><${Button} onClick=${retry}>Try again<//></div>`;

export const Alert = ({role, children}) => html`<p class="alert" role=${role}>${children}</p>`;
