// One short message at a time about what just happened. A failure stays longer.
import {cx} from "../ui/text.mjs";
import {html, useCallback, useEffect, useState} from "../vendor/preact.mjs";

export function useToast() {
  const [toast, set] = useState(null);
  const tell = useCallback((text, bad) => set({text, bad}), []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => set(null), toast.bad ? 9000 : 4000);
    return () => clearTimeout(timer);
  }, [toast]);
  return [toast, tell];
}

export const Toast = ({toast}) => html`<div class="toasts" role="status">${toast && html`<div class=${cx("toast", toast.bad && "bad")}>${toast.text}</div>`}</div>`;
