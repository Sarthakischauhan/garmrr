// Talks to the queue's API, and keeps an answer fresh while someone is looking at it.
import {useCallback, useEffect, useRef, useState} from "../vendor/preact.mjs";

const EVERY = 30_000;

class ApiError extends Error {
  constructor(status, answer) {
    super(answer?.error ?? "The queue did not answer");
    this.status = status;
    this.setup = answer?.setup;
  }
}

export async function call(url, body) {
  const res = await fetch(url, body && {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
    .catch(() => { throw new ApiError(0, {error: "You seem to be offline"}); });
  const answer = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, answer);
  return answer;
}

export const signIn = () => "/auth/login?to=" + encodeURIComponent(location.pathname);

export async function signOut() {
  await fetch("/auth/logout", {method: "POST"});
  location.assign("/");
}

export function useLive(url) {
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
  const current = state.url === url;
  return {data: current ? state.data : null, error: current ? state.error : null, refresh};
}
