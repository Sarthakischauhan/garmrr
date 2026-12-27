// The Files tab: the tree, then every changed file with garmrr's findings, people's comments and your unsent ones.
import {Alert} from "../ui/notice.mjs";
import {count, cx} from "../ui/text.mjs";
import {html} from "../vendor/preact.mjs";
import {File} from "./file.mjs";
import {Thread} from "./thread.mjs";
import {Tree} from "./tree.mjs";

export function Files({pr, draft, act, tree}) {
  const paths = new Set(pr.diffs.map(f => f.path)), lost = draft.comments.filter(c => !paths.has(c.path));
  return html`<div class=${cx("files", !tree && "alone")}>${tree && html`<${Tree} files=${pr.diffs} threads=${pr.threads}/>`}<div>
    ${lost.length > 0 && html`<${Alert}>${count(lost.length, "unsent comment")} on files that are no longer part of this pull request. <button type="button" class="link" onClick=${() => draft.drop(...lost)}>Remove</button><//>`}
    ${pr.diffs.length < pr.files && html`<${Alert}>GitHub lists only the first ${pr.diffs.length} files here.<//>`}
    ${pr.diffs.map(f => html`<${File} key=${f.path} file=${f} threads=${pr.threads.filter(t => t.path === f.path)} draft=${draft} act=${act} writable=${pr.state === "OPEN"}/>`)}
    ${pr.threads.filter(t => !paths.has(t.path)).map(t => html`<${Thread} key=${t.id} thread=${t} act=${act}/>`)}</div></div>`;
}
