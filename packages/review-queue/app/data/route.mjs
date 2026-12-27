// The address of each page. A pull request has the path it has on GitHub.
import {useCallback, useEffect, useState} from "../vendor/preact.mjs";

const PULL = /^\/([\w.-]+\/[\w.-]+)\/pull\/(\d+)(\/files)?\/?$/;

export const SET_UP = "https://github.com/Sarthakischauhan/garmrr/blob/main/docs/queue.md#set-up";
export const path = ({repo, number}, tab) => `/${repo}/pull/${number}${tab === "files" ? "/files" : ""}`;

export function read(at) {
  const [, repo, number, files] = PULL.exec(at) ?? [];
  return repo ? {repo, number: Number(number), tab: files ? "files" : "overview"} : null;
}

export function useRoute() {
  const [at, set] = useState(location.pathname);
  const go = useCallback((to, replace) => {
    if (to === location.pathname) return;
    history[replace ? "replaceState" : "pushState"](null, "", to);
    set(location.pathname);
    if (!replace) scrollTo(0, 0);
  }, []);
  useEffect(() => {
    const moved = () => set(location.pathname);
    const follow = e => {
      const link = e.target.closest?.("a[href]");
      if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.button || e.defaultPrevented) return;
      const to = new URL(link.href);
      if (to.origin !== location.origin) Object.assign(link, {target: "_blank", rel: "noopener"});
      else if (!to.pathname.startsWith("/auth/")) {
        e.preventDefault();
        go(to.pathname);
      }
    };
    addEventListener("popstate", moved);
    addEventListener("click", follow);
    return () => {
      removeEventListener("popstate", moved);
      removeEventListener("click", follow);
    };
  }, [go]);
  return {here: read(at), go};
}
