// The chips of one finding: how bad it is, how it was proven, and who found it.
import {Chip} from "../ui/chip.mjs";
import {html} from "../vendor/preact.mjs";

export const Severity = ({finding: {severity, reproduced, tested, profile, model}}) => html`<span class="chips">
  ${severity && html`<${Chip} kind=${severity}>${severity}<//>`}
  ${reproduced && html`<${Chip} kind="proof">reproduced<//>`}
  ${tested && html`<${Chip} kind="proof">fix tested<//>`}
  ${profile && html`<${Chip}>${profile} profile<//>`}
  ${model && html`<${Chip}>${model}<//>`}</span>`;
