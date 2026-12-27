// The list of keyboard shortcuts.
import {Button} from "../ui/button.mjs";
import {html, useLayoutEffect, useRef} from "../vendor/preact.mjs";

const KEYS = [
  ["j k", "Next and previous pull request"], ["enter", "Open the selected pull request"], ["/", "Search"], ["g", "Back to the queue"],
  ["o", "Overview"], ["f", "Files"], ["r a", "Approve"], ["r n", "Request changes"], ["r c", "Comment"], ["ctrl enter", "Send what you wrote"], ["?", "This list"]];

export function Help({close}) {
  const box = useRef();
  useLayoutEffect(() => { box.current.showModal(); }, []);
  return html`<dialog class="help" ref=${box} aria-label="Keyboard shortcuts" onClose=${close} onClick=${e => e.target === box.current && box.current.close()}><div>
    <h2>Keys</h2>
    <dl>${KEYS.map(([keys, does]) => html`<div><dt>${keys.split(" ").map(key => html`<kbd>${key}</kbd>`)}</dt><dd>${does}</dd></div>`)}</dl>
    <${Button} onClick=${() => box.current.close()}>Close<//></div></dialog>`;
}
