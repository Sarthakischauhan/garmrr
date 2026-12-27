# adapters

Everything outside this process. An adapter knows how to talk to one system and decides nothing.

| | |
| --- | --- |
| `github/` | `pull_request.py` does all reads and writes on a pull request. `auth.py` is the only one that reads the app key. `content.py` reads files at a commit, `snapshot.py` and `archive.py` download the code |
| `coordinator.py` | The Cloudflare Worker: the lease and log of a pull request, and its webhook |

Only adapters read their own credentials.
