// The page of one pull request: its two tabs, your review and the keys for both.
import {useDraft} from "../data/draft.mjs";
import {useKeys} from "../data/keys.mjs";
import {usePull} from "../data/pull.mjs";
import {path} from "../data/route.mjs";
import {anchor} from "../files/thread.mjs";
import {Files} from "../files/files.mjs";
import {Button} from "../ui/button.mjs";
import {Icon} from "../ui/icon.mjs";
import {Alert, Failed, Quiet} from "../ui/notice.mjs";
import {html, useEffect, useState} from "../vendor/preact.mjs";
import {Header} from "./header.mjs";
import {Overview} from "./overview.mjs";
import {Rail} from "./rail.mjs";
import {Review} from "./review.mjs";

const Tab = ({on, open, children}) => html`<button type="button" role="tab" aria-selected=${on} onClick=${open}>${children}</button>`;

const Newer = ({show}) => html`<div class="newer" role="status"><p><b>New commits arrived.</b> You still see the version you opened.</p><${Button} kind="main" onClick=${show}>Show them<//></div>`;

function useFinding(tab, pr) {
  const [target, set] = useState(null);
  useEffect(() => {
    const thread = target && tab === "files" && document.getElementById(anchor(target));
    if (!thread) return;
    thread.scrollIntoView({block: "center"});
    thread.focus({preventScroll: true});
    set(null);
  }, [target, tab, pr]);
  return set;
}

export function Pull({here, go, tell, queue}) {
  const {pr, error, refresh, act} = usePull(here, {tell, changed: queue.refresh});
  const draft = useDraft(here), kept = draft.comments.length;
  const [reviewing, setReviewing] = useState(false);
  const [event, setEvent] = useState("APPROVE");
  const [tree, setTree] = useState(true);
  const find = useFinding(here.tab, pr), files = here.tab === "files";

  const show = tab => go(path(here, tab), true);
  const start = kind => {
    if (pr?.state !== "OPEN") return;
    setEvent(pr.mine ? "COMMENT" : kind);
    setReviewing(true);
  };
  useKeys({o: () => show("overview"), f: () => files ? setTree(!tree) : show("files"),
    "r a": () => start("APPROVE"), "r n": () => start("REQUEST_CHANGES"), "r c": () => start("COMMENT")});

  if (!pr) return html`<main>${error ? html`<${Failed} error=${error} retry=${refresh}/>` : html`<${Quiet}>Fetching #${here.number}<//>`}</main>`;
  const next = queue.order[queue.order.indexOf(path(here)) + 1];
  return html`<div class="pull"><${Rail} sections=${queue.sections} here=${here}/><main><${Header} pr=${pr}/>
    ${error && html`<${Alert} role="alert">${error.message}. This is what it looked like before.<//>`}
    <div class="bar"><div class="tabs" role="tablist"><${Tab} on=${!files} open=${() => show("overview")}>Overview<//><${Tab} on=${files} open=${() => show("files")}>Files<small>${pr.files}</small><//></div>
      <div class="acts">${next && html`<${Button} kind="quiet" class="wide" href=${next + (files ? "/files" : "")}>Next<${Icon} name="next"/><//>`}
        ${pr.state === "OPEN" && html`<${Button} kind="main" aria-expanded=${reviewing} onClick=${() => reviewing ? setReviewing(false) : start(kept ? "COMMENT" : "APPROVE")}>Review${kept > 0 && html`<small>${kept}</small>`}<//>`}</div>
      ${reviewing && html`<${Review} ...${{pr, draft, event, setEvent, act}} close=${() => setReviewing(false)}/>`}</div>
    ${files ? html`<${Files} ...${{pr, draft, act, tree}}/>` : html`<${Overview} pr=${pr} act=${act} show=${thread => { find(thread.id); show("files"); }}/>`}
    ${pr.newer && html`<${Newer} show=${() => { act.catchUp(); show("files"); scrollTo(0, 0); }}/>`}</main></div>`;
}
