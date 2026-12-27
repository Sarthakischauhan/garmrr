// The panel that sends your review, with the comments you kept for it.
import {EVENTS} from "../data/pull.mjs";
import {unsettled} from "../facts/state.mjs";
import {Button} from "../ui/button.mjs";
import {Alert} from "../ui/notice.mjs";
import {count, cx} from "../ui/text.mjs";
import {Field} from "../ui/writer.mjs";
import {html, useState} from "../vendor/preact.mjs";

export function Review({pr, draft, event, setEvent, act, close}) {
  const [sending, set] = useState(false);
  const open = unsettled(pr), kept = draft.comments.length;
  const needed = event === "REQUEST_CHANGES" || (event === "COMMENT" && !kept), unread = pr.newer && event === "APPROVE", ready = !unread && (!needed || draft.body.trim() !== "");
  const send = async () => {
    if (!ready || sending) return;
    set(true);
    if (!await act.review(event, draft)) return set(false);
    draft.clear();
    close();
  };
  return html`<div class="review" role="dialog" aria-label="Your review" onKeyDown=${e => e.key === "Escape" && close()}><h2>Your review</h2>
    <fieldset>${Object.entries(EVENTS).map(([id, {name}]) => html`<label class=${cx(event === id && "on")}>
      <input type="radio" name="event" checked=${event === id} disabled=${pr.mine && id !== "COMMENT"} onChange=${() => setEvent(id)}/>${name}</label>`)}</fieldset>
    ${pr.mine && html`<p class="fine">GitHub lets nobody approve their own pull request.</p>`}
    <${Field} label="Summary" hint=${needed ? "What should change? (needed)" : "Summary (optional)"} rows=${4} value=${draft.body} change=${draft.write} send=${send} focus/>
    ${kept > 0 && html`<p class="fine">Sends ${count(kept, "line comment")} with it.</p>`}
    ${unread && html`<${Alert}>New commits arrived. Look at them before you approve.<//>`}
    ${event === "APPROVE" && open > 0 && html`<${Alert}>${count(open, "finding")} from garmrr ${open === 1 ? "is" : "are"} still open.<//>`}
    <div class="acts"><${Button} kind="quiet" onClick=${close}>Cancel<//><${Button} kind="main" disabled=${!ready || sending} onClick=${send}>${sending ? "Sending" : EVENTS[event].name}<//></div></div>`;
}
