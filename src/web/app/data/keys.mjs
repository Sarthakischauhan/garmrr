// Keyboard shortcuts, one key ("j") or two in a row ("r a"). They rest while someone types or a dialog is open.
import {useEffect, useRef} from "../vendor/preact.mjs";

const TOGETHER = 1500, TYPING = "input:not([type=checkbox]), textarea, select, dialog, [role=dialog]";

export function useKeys(keys) {
  const current = useRef(), last = useRef({at: 0});
  current.current = keys;
  useEffect(() => {
    const down = e => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || e.target.closest?.(TYPING)) return;
      const both = Date.now() - last.current.at < TOGETHER && current.current[`${last.current.key} ${e.key}`];
      const act = both || current.current[e.key];
      last.current = {key: e.key, at: Date.now()};
      if (!act) return;
      e.preventDefault();
      act();
    };
    addEventListener("keydown", down);
    return () => removeEventListener("keydown", down);
  }, []);
}
