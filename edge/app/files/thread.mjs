// A conversation on a line, which may start with a finding, and a comment that is not sent yet.
import {Severity} from "../facts/severity.mjs";
import {Avatar, Byline} from "../ui/avatar.mjs";
import {Button, Fold} from "../ui/button.mjs";
import {Prose} from "../ui/prose.mjs";
import {ago, cx} from "../ui/text.mjs";
import {Writer} from "../ui/writer.mjs";
import {html, useEffect, useState} from "../vendor/preact.mjs";

export const anchor = id => "thread-" + id;

function place({line, was, outdated, late}) {
  if (late) return "Added after you opened this";
  if (line) return "";
  if (!outdated) return "On the whole file";
  return "On an older version" + (was ? `, line ${was}` : "");
}

const Comment = ({comment, finding}) => html`<div class="comment">
  ${finding ? html`<${Severity} finding=${finding}/>` : html`<${Byline} who=${comment.author}>${ago(comment.at)}<//>`}
  <${Prose} html=${comment.html} finding=${Boolean(finding)}/></div>`;

export function Thread({thread, act}) {
  const {id, comments, finding, resolved, canReply, canResolve} = thread, [first] = comments;
  const [open, set] = useState(!resolved);
  const [replying, setReplying] = useState(false);
  useEffect(() => set(!resolved), [resolved]);
  const reply = async text => {
    const sent = await act.reply(thread, text);
    if (sent) setReplying(false);
    return sent;
  };
  return html`<article class=${cx("thread", resolved && "done")} id=${anchor(id)} tabindex="-1">
    <${Fold} open=${open} end onClick=${() => set(!open)}>${first && html`<${Avatar} who=${first.author}/>`}
      <b>${finding?.title ?? first?.author.login}${!open && !finding && html`<span>${first?.text}</span>`}</b><small>${resolved ? "Resolved" : place(thread)}</small><//>
    ${open && html`<div class="talk">${comments.map((c, i) => html`<${Comment} key=${c.id} comment=${c} finding=${!i && finding}/>`)}
      ${replying ? html`<${Writer} label="Reply" cancel=${() => setReplying(false)} actions=${[{name: "Reply", act: reply}]}/>` :
        html`<div class="acts">${canResolve && html`<${Button} kind="quiet" onClick=${() => act.resolve(thread)}>${resolved ? "Open again" : "Resolve"}<//>`}
          ${canReply && html`<${Button} onClick=${() => setReplying(true)}>Reply<//>`}</div>`}</div>`}</article>`;
}

const lines = ({start, line}) => start ? `lines ${start} to ${line}` : `line ${line}`;

export const Unsent = ({comment, drop, older}) => html`<article class="thread unsent"><div class="talk">
  <div class="byline"><b>You</b><small>Not sent yet${older ? `, for ${lines(comment)} of ${comment.path} on an older commit` : comment.start ? `, ${lines(comment)}` : ""}</small><${Button} kind="quiet" onClick=${() => drop(comment)}>Remove<//></div>
  <p>${comment.body}</p></div></article>`;
