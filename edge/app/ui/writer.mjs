// The box to write in, alone or with its buttons. Ctrl or Cmd with Enter sends, and Escape leaves an empty box.
import {html, useLayoutEffect, useRef, useState} from "../vendor/preact.mjs";
import {Button} from "./button.mjs";

export function Field({label, hint = label, value, change, send, leave, focus, rows = 3}) {
  const field = useRef();
  useLayoutEffect(() => { if (focus) field.current.focus(); }, []);
  const keys = e => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      send();
    } else if (e.key === "Escape" && !value.trim()) leave?.();
  };
  return html`<textarea ref=${field} aria-label=${label} placeholder=${hint} rows=${rows} value=${value} onInput=${e => change(e.target.value)} onKeyDown=${keys}></textarea>`;
}

export function Writer({label, actions, cancel}) {
  const [text, set] = useState("");
  const [sending, setSending] = useState(false);
  const run = async act => {
    if (sending || !text.trim()) return;
    setSending(true);
    if (await act(text) !== false) set("");
    setSending(false);
  };
  return html`<div class="writer"><${Field} label=${label} value=${text} change=${set} send=${() => run(actions[0].act)} leave=${cancel} focus=${Boolean(cancel)}/>
    <div class="acts">${cancel && html`<${Button} kind="quiet" onClick=${cancel}>Cancel<//>`}
      ${actions.map(({name, act}, i) => html`<${Button} kind=${!i && "main"} disabled=${sending || !text.trim()} onClick=${() => run(act)}>${name}<//>`).reverse()}</div></div>`;
}
