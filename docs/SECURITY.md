# Security

## Report a problem

Open an issue that says you found a security problem, **without any details**, and ask for a private way to share them.

## What garmrr can reach

| Part | Has access to | Does not have |
| --- | --- | --- |
| garmrr process | The GitHub App key, the model key, pull requests and code of every installed repository | |
| Review agent | The code under review and its tools. The MCP tools you listed, if its profile names their server | GitHub, or any key |
| Sandbox, where pull request code runs | A copy of the code. Once the clone is done, no network, or downloads from the hosts you listed under `sandbox.hosts` | Any key. The clone token is read-only, covers one repository and is revoked before that code runs |
| Cloudflare Worker | The webhook secret and the secret it shares with garmrr. With the [review queue](queue.md), also the app's client secret and, during a request, the GitHub token of the person who is signed in | The GitHub App key and the model key |

- **Contents: Read and write** also lets the app push code. garmrr never does. GitHub requires it to resolve a review conversation. Protect your main branch, because a leaked app key could be used to push.
- Everything in a pull request is treated as untrusted: its text, its code and what that code prints.
- The review queue keeps that token only in an encrypted cookie that scripts cannot read, for up to eight hours. With it the queue can do what the app and the person may both do. Anyone with a GitHub account can sign in, and sees only what GitHub already shows them. Writes are refused unless they come from the queue's own page.
- Webhooks and jobs are refused without a valid signature.
- An approval comes from a model that reads the pull request, so it is not a security review. Keep a human approval on sensitive branches.

## Where your code goes

- **Model provider:** titles, descriptions, patches, rules, guidance files and the code the agent reads. This also happens in dry runs. Check its data policy before you install garmrr.
- **Fly Sprites**, if turned on: a clone of the repository, deleted after the review.
- **Langfuse**, if turned on: IDs, timings and token counts. With `LANGFUSE_CAPTURE_CONTENT=true` also prompts, code and findings, with recognizable credentials masked.
- **Package registries**, if you list any under `sandbox.hosts`: the names of what is installed, and whatever else pull request code puts in a URL. Fly refuses uploads to them.
- **MCP servers**, if you set any up: whatever the agent asks them. A pull request can try to influence that, so use only servers that may see your code.
- **Your own disk:** review history, the code itself when you review without Fly Sprites, and the agent's full sessions in `SESSION_DIR`, which hold code and command output. garmrr never deletes a session, so remove the file of a pull request when you no longer want it.
