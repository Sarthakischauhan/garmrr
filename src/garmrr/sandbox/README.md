# sandbox

Isolated machines that hold the code of a pull request. The server picks one and hands it to the agent.

| | |
| --- | --- |
| `fly.py` | One Fly Sprite per pull request. Nothing else creates or deletes one |
| `sprites.py` | The calls to Fly |
| `guest.py` | The program copied into a Sprite to clone the code. Standard library only |
| `docker.py` | A container on this machine |
| `shell.py` | The command that both run |

`fly.Sandbox` and `docker.Sandbox` have the same `open`, `text`, `bash` and `lost`.
