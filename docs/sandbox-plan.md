# Plan: a sandbox that needs no setup per repository

Status: a plan. Only the [first step](#steps) is built. Written on 27 December 2026.

garmrr should be able to run the code of any pull request the way a developer would: read the repository, install what it needs, run it. Whoever runs garmrr should not prepare an image for each repository.

## Why

The Symphony reviews #310 to #318 ran without the right Python in the sandbox. Symphony wants 3.11, the image had 3.12, and nothing could be downloaded.

- `uv run` failed each time the agent tried it, so Symphony's own test suite did not run.
- Where the agent found its own way to run the code, it reported real bugs (#311, #314, #315, #316).
- In #310 and #318 it gave up and judged by reading. Both findings were wrong, and one blocked the pull request.

## What others do

| | Image | Dependencies | Network |
| --- | --- | --- | --- |
| [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/environments) | One, with many languages | Extra packages listed per environment | Open by default, or limited with a switch for package registries |
| [Codex cloud](https://learn.chatgpt.com/docs/environments/cloud-environment) | One, `universal` | Found automatically or a setup script, cached up to 12 hours | On during setup, off by default for the agent |
| [Copilot agent](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/customize-the-agent-environment) | Ubuntu | The agent, or a setup file in the repository | Behind a firewall |

One general image, and the rest is installed when needed. None of these pages describes choosing an image per repository.

## Requirements

1. **One general image.** Python 3.10 to 3.13, Node, uv, git, ripgrep, make and a C compiler. Nothing that belongs to one repository. In particular no Symphony, because an installed release can hide the code under review.
2. **The agent installs dependencies itself** with the project's own tools, such as `uv sync` or `npm ci`. garmrr does not detect lockfiles or run setup steps for it.
3. **Package registries only.** The sandbox reaches the hosts in `sandbox.hosts` and nothing else: not the internet, the host, other containers or the local network.
4. **Downloads only.** `GET` and `HEAD`, as Fly does today. Allowing a host is not enough: `registry.npmjs.org` also accepts uploads, so a pull request could publish private code there with a token of its own.
5. **Installs are fast the second time**, and one pull request cannot change what another one installs.
6. **Room to work.** Today a Docker sandbox has 1 GB of memory, one CPU and 512 MB of disk, and only `/tmp` can be written. Start with 4 GB, two CPUs and 5 GB. An install may take longer than the 60 seconds one command has.
7. **What protects the host stays.** No keys, no mounts, no Docker socket, no extra privileges, not root, and the container is deleted after the review.
8. **Docker and Fly behave the same**, with the same settings in `runs.yaml`.
9. **If code cannot run, the review says so.**

## Design

```mermaid
flowchart LR
    G[garmrr] -->|commands| S[sandbox]
    S -->|its only way out| P[download proxy]
    P -->|GET and HEAD, listed hosts| R[PyPI, npm]
```

The sandbox joins an internal Docker network whose only other member is the proxy. The proxy is one small container beside garmrr. It allows the listed hosts, refuses everything but `GET` and `HEAD`, and keeps a copy of what it downloaded.

The cache is in the proxy, not in a folder that sandboxes share. Pull request code could write to a shared folder, and the next review would install what it left there.

To see the method inside HTTPS, the proxy needs its own certificate, which the image trusts. That is the part to try first, because uv, pip and npm each find certificates in their own way.

Fly already limits hosts and methods, so it needs the image's tools but no proxy.

## Steps

Each is one pull request into this branch or `main`, and useful alone.

| # | Change | Done when |
| --- | --- | --- |
| 1 | Docker works for a local server, and `sandbox.image` names the image. **Built, on this branch** | The local server reviews a pull request in Docker |
| 2 | The general image and the larger limits | `python3.11` and `node` run in it with no network |
| 3 | The download proxy, and `sandbox.hosts` for Docker | `uv sync` and `npm ci` work, and the checks below pass |
| 4 | The prompt: install what is missing, try another way, and say what could not run | The test set scores no worse. This uses paid model runs, so ask first |
| 5 | Remove the per-repository image from the local setup | Symphony's tests run in a review with no Symphony setup |

### Checks for step 3

- Tests of Symphony (Python 3.11) and of one Node project run from a clean sandbox with nothing prepared.
- From inside the sandbox these fail: an unlisted host, a `PUT` to a listed host, a direct connection that ignores the proxy, the Mac itself, garmrr and the database of another project.
- A file one sandbox writes is not visible to the next.

## Not included

- **Databases and other services.** Tests that need them still cannot run.
- **Private registries.** They need a key, and keys do not go into the sandbox.
- **Packages installed from a git repository.** They are not in a registry.
- **Leaks through a web address.** A `GET` can still carry a little text, so `sandbox.hosts` should list registries only.
- **A rule that every bug must be reproduced.** The agent should be able to explore and check. It does not have to write a test.

## To decide

- Whether installs should be allowed by default, or stay off until `sandbox.hosts` is set, as now.
- Whether a prepared Sprite per repository is still worth building once installs work and are cached.
