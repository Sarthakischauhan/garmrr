# local

garmrr on one machine. `run.sh` switches how it runs:

| Command | Sandboxes | Posts to GitHub | Costs |
| --- | --- | --- | --- |
| `local/run.sh test` | None | No | Nothing |
| `local/run.sh try <PR link>` | This Docker | No | One review |
| `local/run.sh try <PR link> full` | Fly | No | One review and a Sprite |
| `local/run.sh local` | This Docker | If `PUBLISH=true` | Each review |
| `local/run.sh full` | Fly | If `PUBLISH=true` | Each review and its Sprite |

`signin`, `tunnel`, `status` and `stop` do the rest. Run it without arguments for the list.

## First time

1. Follow [setup](../docs/setup.md) up to step 3. You need the Fly token only for `full`.
2. To review with Grok in both modes, add `GARMRR_RUN_CONFIG=./local/runs.yaml` to `.env`. For another model, name your own file.
3. Run `local/run.sh local`, then `local/run.sh signin` and `local/run.sh tunnel`.

Switching restarts garmrr. A review that was running starts again in the new mode. The sign-in stays in the `data` volume and is separate from the one of Symphony on this machine, because only one of them can renew a sign-in.

## Files

| | |
| --- | --- |
| `run.sh` | The switch |
| `compose.yaml` | What `local` changes compared to the `compose.yaml` in the root |
| `runs.yaml` | The model and limits |
| `Dockerfile` | What a sandbox in this Docker starts from. It has no network, so add the tools that your tests need |
| `signin.py`, `tunnel.sh` | What `signin` and `tunnel` run |

In `local` mode garmrr can control all of this Docker through its socket. The sandboxes cannot. On Linux, set `DOCKER_GROUP` in `.env` to the group number of `/var/run/docker.sock`.
