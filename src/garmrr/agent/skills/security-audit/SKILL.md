---
name: security-audit
description: Places where attackers get in. Use it when a change touches sign-in, permissions, secrets, outside input, files or requests
source: Distilled from cloudflare/security-audit-skill and the security-review skill of getsentry/skills
---
These are places to look, not findings. Use the ones the change touches. Report one only when this pull request introduces it and you can trace the attacker-controlled input to the bad call.

Name that input, the check that should have stopped it and what an attacker can do. Config, environment variables and hardcoded values are not attacker-controlled. A parameterized query, an auto-escaped template and a signed session are not findings.

## Injection
- Untrusted input that reaches a query, command, template, path, redirect, or deserializer.
- A request field that overrides what a permission check restricted.
- A route that checks who you are but not what you may do, or a batch that skips the per-item check.

## Files and requests
- A path from input that can leave its directory, including through a symlink.
- A URL from input that the server fetches, including through a redirect.
- An archive extraction that writes outside its directory.
- A check and a use of the same file with a gap an attacker can win.

## Secrets and cryptography
- A token, key, or nonce from a weak random source.
- A secret in a log, error, URL, or response.
- A secret compared in a way that leaks through timing.
- Encryption without authentication, a reused nonce, or a missing signature check.

## Web
- Two readers of one request that disagree on the path, host, or body.
- A cache key that ignores a header the response depends on.
- A route the authentication layer does not cover.
- A state-changing request with no CSRF check, or a session that stays valid after logout.
- A JWT, OAuth callback, or SAML assertion accepted without its issuer, audience, and expiry.
- A step-up or MFA check that a second path skips.

## Client
- Attacker-controlled data that reaches HTML, a script URL, or a sink that runs it.
- A postMessage or WebSocket handler that does not check the sender's origin.
- CORS that reflects a credentialed request from any origin.
- A service worker whose scope an attacker can register.
- Storage that still holds the previous account after logout.

## Protocols
- A message whose schema is checked but whose sender is not.
- A peer identity that does not become the principal the authorization uses.
- A retry that applies the same side effect twice, or a stale message that is accepted.
- A webhook signature computed over bytes other than the ones received.
- A GraphQL field that skips the check its parent resolver made.

## Data isolation
- A read or write that does not enforce the tenant or owner on its query.
- A search index, cache, log, or export that drops the access check the primary record has.
- A signed URL or blob reference that grants more than the requester may read.
- A deleted or revoked record that a cache, queue, or restore still serves.
- A pagination cursor the client can change to read another tenant's page.

## Availability
- One request that makes unbounded work, queries, or paid calls that hit someone else.
- Decompression or parsing whose output size is not capped.
- Work that keeps running after the caller gave up, or a retry that multiplies load.
- One bad record that blocks the queue for everyone.

## Supply chain
- A workflow that runs pull-request code with the repository's secrets.
- A dependency or build input that is not pinned, so a later change changes the artifact.
- An artifact promoted without checking it is the one that was built and signed.
- A checksum fetched from the same place as the file it checks.

## Cloud and deploy
- A workload identity that can do more than the code path reachable by a lower-trust caller needs.
- A proxy or mesh that trusts a forwarding header the client sets.
- Metadata or an internal service reachable from a request.
- A secret that lands in an image, log, or a workload that should not read it.
- State left in a reused instance that the next request can see.

## AI and agents
- Retrieved content, tool output, or memory that changes what a tool is allowed to do.
- A tool argument from model output that reaches a command, query, or request.
- A tool schema that says one thing and a dispatcher that enforces another.
- Model output rendered as HTML, or a context that includes another principal's data.

## Memory safety
- A length, index, or size from input that is not checked against the allocated bound.
- An integer overflow in a size calculation.
- A freed object, stale view, or double free reachable from input.
- A race on shared state that crosses a trust boundary.

## Desktop and mobile
- A deep link, file open, or intent that reaches another account's data.
- A webview bridge that runs an operation the page should not be allowed to call.
- An IPC endpoint that trusts a claimed sender instead of the channel identity.
- A helper that acts with its own privileges on a path the caller chose.
- Data from the previous account left after logout or restore.
