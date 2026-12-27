// What someone sees before they sign in.
import {signIn} from "../data/api.mjs";
import {SET_UP} from "../data/route.mjs";
import {Button} from "../ui/button.mjs";
import {Dog} from "../ui/dog.mjs";
import {Alert} from "../ui/notice.mjs";
import {html} from "../vendor/preact.mjs";

export const Welcome = ({setup}) => html`<main class="welcome"><${Dog} size=${132}/>
  <h1>Which pull requests need you?</h1>
  <p>One queue for every repository garmrr guards: what changed, what garmrr found and whose turn it is. Approve, comment and merge from here, under your own GitHub name.</p>
  ${new URLSearchParams(location.search).has("sign-in") && html`<${Alert} role="alert">GitHub did not finish the sign-in. Try once more.<//>`}
  ${setup ? html`<${Alert}>Sign-in is not set up on this garmrr yet. <a href=${SET_UP}>Three settings are missing</a>.<//>` :
    html`<${Button} kind="main" href=${signIn()}>Sign in with GitHub<//>`}</main>`;
