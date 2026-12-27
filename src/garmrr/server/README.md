# server

garmrr as a GitHub App.

| | |
| --- | --- |
| `app.py` | Starts the server: settings check, routes, health and Sprite cleanup |
| `start.sh` | How the container starts it: fixes the owner of the volumes, then drops root |
| `settings.py` | Whether it posts, where code may run, how many reviews run at once and where the Worker is |
| `api/` | The one route, `/jobs` |
| `services/` | What garmrr does: decide on a review, run it, post it, answer replies |
| `adapters/` | GitHub and the Cloudflare Worker |
| `repositories/` | Everything stored in SQLite |
| `models/` | Commands, the verdict and all wording |
