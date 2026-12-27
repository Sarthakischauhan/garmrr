// The bar above every page.
import {signOut} from "../data/api.mjs";
import {store} from "../data/stored.mjs";
import {Round} from "../ui/button.mjs";
import {Dog} from "../ui/dog.mjs";
import {Icon} from "../ui/icon.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";

function flip() {
  const {dataset} = document.documentElement;
  dataset.theme = dataset.theme === "light" ? "dark" : "light";
  store("garmrr-theme", dataset.theme);
}

const Search = ({value, change}) => html`<label class="search"><${Icon} name="search"/><span class="sr">Search pull requests</span>
  <input id="search" type="search" placeholder="Search title, author, branch" value=${value} onInput=${e => change(e.target.value)}
    onKeyDown=${e => e.key === "Escape" && e.target.blur()}/><kbd>/</kbd></label>`;

export const Top = ({data, inside, signedOut, search, find, help}) => html`<header class=${cx("top", inside && "inside")}>
  <a class="logo" href="/"><${Dog} pose="tile" size=${28}/>garmrr</a>
  ${data?.sample && html`<span class="sample">Sample data</span>`}
  ${!signedOut && html`<${Search} value=${search} change=${find}/>`}
  <span class="tools">${!signedOut && html`<${Round} class="wide" label="Keyboard shortcuts" onClick=${help}>?<//>`}
    <${Round} class="theme" label="Switch between light and dark" onClick=${flip}><${Icon} name="sun"/><${Icon} name="moon"/><//>
    ${data && html`<button type="button" class="who" onClick=${signOut} title="Sign out"><span>${data.viewer.login}</span><small>Sign out</small></button>`}</span></header>`;
