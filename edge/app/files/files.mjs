// The Files tab: the tree, then every changed file with garmrr's findings, people's comments and your unsent ones.
import {Alert} from "../ui/notice.mjs";
import {cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";
import {File} from "./file.mjs";
import {Thread, Unsent} from "./thread.mjs";
import {Tree} from "./tree.mjs";

export function Files({pr, draft, act, tree}) {
  const paths = new Set(pr.diffs.map(f => f.path)), {head, newer} = pr;
  return html`<div class=${cx("files", !tree && "alone")}>${tree && html`<${Tree} files=${pr.diffs} threads=${pr.threads}/>`}<div>
    ${pr.diffs.length < pr.files && html`<${Alert}>GitHub lists only the first ${pr.diffs.length} files here.<//>`}
    ${pr.diffs.map(f => html`<${File} key=${head + f.path} ...${{head, newer, draft, act}} file=${f} threads=${pr.threads.filter(t => t.path === f.path)} writable=${pr.state === "OPEN"}/>`)}
    ${pr.threads.filter(t => !paths.has(t.path)).map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`)}
    ${draft.comments.filter(c => !paths.has(c.path)).map(c => html`<${Unsent} key=${c.id} comment=${c} drop=${draft.drop} older/>`)}</div></div>`;
}
