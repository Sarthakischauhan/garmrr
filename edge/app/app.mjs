// The review queue in the browser: which page to show, the data behind it and the keys.
import {Dog} from "./dog.mjs";
import {Inbox} from "./inbox.mjs";
import {Icon, cx, path} from "./parts.mjs";
import {Pull} from "./pull.mjs";
import {html, render, useCallback, useEffect, useRef, useState} from "./vendor/preact.mjs";

const EVERY = 30_000;
const PULL = /^\/([\w.-]+\/[\w.-]+)\/pull\/(\d+)(\/files)?\/?$/;
const KEYS = [["j  k", "Next and previous pull request"], ["enter", "Open the selected pull request"], ["/", "Search"], ["g", "Back to the queue"], ["o", "Overview"], ["f", "Files"],
  ["r  a", "Approve"], ["r  n", "Request changes"], ["r  c", "Comment"], ["ctrl  enter", "Send what you wrote"], ["?", "This list"]];

export class ApiError extends Error {
  constructor(status, answer) {
    super(answer?.error ?? "The queue did not answer");
    this.status = status;
    this.setup = answer?.setup;
  }
}

async function call(url, body) {
  const res = await fetch(url, body && {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
    .catch(() => { throw new ApiError(0, {error: "You seem to be offline"}); });
  const answer = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, answer);
  return answer;
}

// Reads an address again every half minute while someone is looking, and at once when they come back.
function useLive(url) {
  const [state, set] = useState({url, data: null, error: null});
  const newest = useRef(0);
  const refresh = useCallback(async () => {
    const turn = ++newest.current;
    try {
      const data = await call(url);
      if (turn === newest.current) set({url, data, error: null});
    } catch (error) {
      if (turn === newest.current) set(old => ({url, data: old.url === url ? old.data : null, error}));
    }
  }, [url]);
  useEffect(() => {
    refresh();
    const look = () => document.visibilityState === "visible" && refresh();
    const timer = setInterval(look, EVERY);
    document.addEventListener("visibilitychange", look);
    return () => {
      newest.current++;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [refresh]);
  return {data: state.url === url ? state.data : null, error: state.url === url ? state.error : null, refresh};
}

function usePath() {
  const [at, set] = useState(location.pathname);
  useEffect(() => {
    const moved = () => set(location.pathname);
    addEventListener("popstate", moved);
    return () => removeEventListener("popstate", moved);
  }, []);
  const go = useCallback((to, replace) => {
    if (to === location.pathname) return;
    history[replace ? "replaceState" : "pushState"](null, "", to);
    set(location.pathname);
    if (!replace) scrollTo(0, 0);
  }, []);
  return [at, go];
}

function Theme() {
  const [theme, set] = useState(document.documentElement.dataset.theme);
  const flip = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("garmrr-theme", next);
    set(next);
  };
  return html`<button class="round" onClick=${flip} aria-label=${theme === "dark" ? "Use the light theme" : "Use the dark theme"}><${Icon} name=${theme === "dark" ? "sun" : "moon"}/></button>`;
}

const Welcome = ({setup}) => html`<main class="welcome"><${Dog} size=${132}/>
  <h1>Which pull requests need you?</h1>
  <p>One queue for every repository garmrr guards: what changed, what garmrr found and whose turn it is. Approve, comment and merge from here, under your own GitHub name.</p>
  ${new URLSearchParams(location.search).has("sign-in") && html`<p class="alert" role="alert">GitHub did not finish the sign-in. Try once more.</p>`}
  ${setup ? html`<p class="alert">Sign-in is not set up on this garmrr yet. <a href="https://github.com/Sarthakischauhan/garmrr/blob/main/docs/queue.md#set-up">Three settings are missing</a>.</p>` :
    html`<a class="button main" href=${"/auth/login?to=" + encodeURIComponent(location.pathname)}>Sign in with GitHub</a>`}</main>`;

const Help = ({close}) => html`<div class="veil" onClick=${close}><div class="help" role="dialog" aria-label="Keyboard shortcuts" onClick=${e => e.stopPropagation()}>
  <h2>Keys</h2><dl>${KEYS.map(([keys, does]) => html`<div><dt>${keys.split("  ").map(k => html`<kbd>${k}</kbd>`)}</dt><dd>${does}</dd></div>`)}</dl>
  <button class="button" onClick=${close}>Close</button></div></div>`;

function App() {
  const [at, go] = usePath();
  const [, repo, number, tab] = PULL.exec(at) ?? [];
  const queue = useLive("/api/queue");
  const [search, setSearch] = useState("");
  const [only, setOnly] = useState("");
  const [picked, pick] = useState(null);
  const [help, setHelp] = useState(false);
  const [toast, setToast] = useState(null);
  const pressed = useRef({});

  const tell = useCallback((text, bad) => setToast({text, bad}), []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), toast.bad ? 9000 : 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  const wanted = search.trim().toLowerCase();
  const shown = (queue.data?.sections ?? []).map(section => ({...section, pulls: section.pulls.filter(pr => (!only || pr.repo === only) &&
    `${pr.title} ${pr.repo} #${pr.number} ${pr.author.login} ${pr.branch}`.toLowerCase().includes(wanted))}));
  const order = shown.filter(s => s.id !== "merged").flatMap(s => s.pulls).map(path);

  const here = repo ? `/${repo}/pull/${number}` : picked;
  const step = by => {
    const index = order.indexOf(here);
    const next = order[index < 0 ? 0 : Math.min(order.length - 1, Math.max(0, index + by))];
    if (!next || next === here) return;
    if (repo) go(next + (tab ?? ""));
    else {
      pick(next);
      document.activeElement?.blur();
      document.querySelector(`[data-pull="${CSS.escape(next)}"]`)?.scrollIntoView({block: "nearest"});
    }
  };
  pressed.current = {
    j: () => step(1), k: () => step(-1), g: () => go("/"), "?": () => setHelp(true),
    "/": () => { if (repo) go("/"); setTimeout(() => document.getElementById("search")?.focus()); },
    Enter: () => !repo && picked && order.includes(picked) && go(picked)};

  useEffect(() => {
    const down = e => {
      if (e.key === "Escape") setHelp(false);
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || e.target.closest?.("input, textarea, select, [role=dialog]")) return;
      if (e.key === "Enter" && e.target.closest?.("a, button, summary")) return;
      const act = pressed.current[e.key];
      if (act) {
        e.preventDefault();
        act();
      }
    };
    const follow = e => {
      const link = e.target.closest?.("a[href]");
      if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.button || e.defaultPrevented) return;
      const to = new URL(link.href);
      if (to.origin === location.origin && !to.pathname.startsWith("/auth/")) {
        e.preventDefault();
        go(to.pathname);
      } else if (to.origin !== location.origin) Object.assign(link, {target: "_blank", rel: "noopener"});
    };
    addEventListener("keydown", down);
    addEventListener("click", follow);
    return () => {
      removeEventListener("keydown", down);
      removeEventListener("click", follow);
    };
  }, [go]);

  const waits = queue.data?.sections.find(s => s.id === "review").pulls.length;
  useEffect(() => { document.title = repo ? `#${number} ${repo}` : waits ? `(${waits}) garmrr` : "garmrr"; }, [repo, number, waits]);

  const leave = async () => {
    await fetch("/auth/logout", {method: "POST"});
    location.assign("/");
  };
  const out = queue.error?.status === 401 || queue.error?.setup;
  return html`<header class=${cx("top", repo && "inside")}><a class="logo" href="/"><${Dog} pose="tile" size=${28}/>garmrr</a>
      ${queue.data?.sample && html`<span class="sample">Sample data</span>`}
      ${!out && html`<label class="search"><${Icon} name="search"/><span class="sr">Search pull requests</span>
        <input id="search" type="search" placeholder="Search title, author, branch" value=${search} onInput=${e => { setSearch(e.target.value); if (repo) go("/"); }} onKeyDown=${e => e.key === "Escape" && e.target.blur()}/><kbd>/</kbd></label>`}
      <span class="tools">${!out && html`<button class="round wide" onClick=${() => setHelp(true)} aria-label="Keyboard shortcuts">?</button>`}<${Theme}/>
      ${queue.data && html`<button class="who" onClick=${leave} title="Sign out"><span>${queue.data.viewer.login}</span><small>Sign out</small></button>`}</span></header>
    ${out ? html`<${Welcome} setup=${queue.error.setup}/>` :
      repo ? html`<${Pull} key=${repo + number} repo=${repo} number=${number} tab=${tab ? "files" : "overview"} ...${{call, useLive, go, tell, pressed, shown, order}} changed=${queue.refresh}/>` :
      html`<${Inbox} ...${{queue, shown, only, setOnly, picked, wanted}}/>`}
    ${help && html`<${Help} close=${() => setHelp(false)}/>`}
    <div class="toasts" role="status">${toast && html`<div class=${cx("toast", toast.bad && "bad")}>${toast.text}</div>`}</div>`;
}

render(html`<${App}/>`, document.body);
