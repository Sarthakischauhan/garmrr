// The review queue in the browser: which page to show, and the keys that move between them.
import {useKeys} from "./data/keys.mjs";
import {useQueue} from "./data/queue.mjs";
import {path, useRoute} from "./data/route.mjs";
import {Inbox} from "./inbox/inbox.mjs";
import {Pull} from "./pull/pull.mjs";
import {Help} from "./shell/help.mjs";
import {Toast, useToast} from "./shell/toast.mjs";
import {Top} from "./shell/top.mjs";
import {Welcome} from "./shell/welcome.mjs";
import {html, render, useEffect, useRef, useState} from "./vendor/preact.mjs";

const within = (list, index) => list[Math.min(list.length - 1, Math.max(0, index))];

function App() {
  const {here, go} = useRoute();
  const queue = useQueue();
  const [toast, tell] = useToast();
  const [help, setHelp] = useState(false);
  const last = useRef(null);
  if (here) last.current = path(here);

  const step = by => {
    if (here) {
      const next = within(queue.order, queue.order.indexOf(path(here)) + by);
      return next && go(next + (here.tab === "files" ? "/files" : ""));
    }
    const rows = [...document.querySelectorAll(".row")], focused = rows.indexOf(document.activeElement);
    const from = focused < 0 ? rows.findIndex(row => row.getAttribute("href") === last.current) : focused;
    within(rows, from < 0 ? 0 : from + by)?.focus();
  };
  const find = text => {
    queue.setSearch(text);
    if (here) go("/");
  };
  useKeys({j: () => step(1), k: () => step(-1), g: () => go("/"), "?": () => setHelp(true),
    "/": () => {
      if (here) go("/");
      setTimeout(() => document.getElementById("search")?.focus());
    }});
  useEffect(() => {
    document.title = here ? `#${here.number} ${here.repo}` : queue.waiting ? `(${queue.waiting}) garmrr` : "garmrr";
  }, [here?.number, here?.repo, queue.waiting]);

  const setup = queue.error?.setup, signedOut = queue.error?.status === 401 || setup;
  return html`<${Top} data=${queue.data} inside=${Boolean(here)} signedOut=${signedOut} search=${queue.search} find=${find} help=${() => setHelp(true)}/>
    ${signedOut ? html`<${Welcome} setup=${setup}/>` : here ? html`<${Pull} key=${path(here)} ...${{here, go, tell, queue}}/>` : html`<${Inbox} queue=${queue}/>`}
    ${help && html`<${Help} close=${() => setHelp(false)}/>`}<${Toast} toast=${toast}/>`;
}

render(html`<${App}/>`, document.body);
