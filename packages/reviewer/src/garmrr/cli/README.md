# cli

The `garmrr` command. `__init__.py` holds the subcommands and their options.

| | |
| --- | --- |
| `local.py` | Reviews the changes in this checkout |
| `pull_request.py` | Reviews a pull request from this machine, or sends an event to a running Worker |
| `checks.py` | `doctor` checks the settings, `sandbox-check` tries a real Fly Sprite |

[How garmrr works](../../../../../docs/architecture.md#command-line) lists every command.
