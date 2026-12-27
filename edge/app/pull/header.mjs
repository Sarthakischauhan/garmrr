// The title of a pull request, who wrote it and where it goes.
import {Size} from "../facts/size.mjs";
import {Avatar} from "../ui/avatar.mjs";
import {Icon} from "../ui/icon.mjs";
import {html} from "../vendor/preact.mjs";

export const Header = ({pr}) => html`<header class="heading"><a class="back" href="/"><${Icon} name="back"/>Queue</a>
  <h1>${pr.title} <span>#${pr.number}</span></h1>
  <p><${Avatar} who=${pr.author} size=${20}/><b>${pr.author.login}</b><span>${pr.repo}</span><span><code>${pr.branch}</code> into <code>${pr.base}</code></span>
    <${Size} of=${pr}/><a href=${pr.url}>GitHub<${Icon} name="out" size=${13}/></a></p></header>`;
