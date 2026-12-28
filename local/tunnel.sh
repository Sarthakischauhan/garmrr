#!/bin/sh
# Give garmrr a new temporary tunnel, point the GitHub App at it and list the events it missed.
# Usage: local/run.sh tunnel, then, to send some again: local/run.sh tunnel resend ID...
set -e
cd "$(dirname "$0")/.."
if [ "$1" != resend ]; then
  docker compose up -d --no-build --no-deps --force-recreate tunnel >/dev/null 2>&1
  for _ in $(seq 1 15); do
    sleep 3
    url=$(docker compose logs tunnel 2>&1 | grep -oE 'https://[a-z0-9.-]+\.trycloudflare\.com' | grep -v '//api\.' | tail -1) || true
    [ -n "$url" ] || continue
    code=$(curl -s -m 8 --doh-url https://1.1.1.1/dns-query -o /dev/null -w '%{http_code}' "$url/webhook") || true
    [ "$code" = 405 ] && break
  done
  [ "$code" = 405 ] || { echo "The tunnel does not answer: $url $code"; exit 1; }
fi
docker compose exec -T -e URL="$url" garmrr python - "$@" <<'PY'
import os, sys, time, httpx, jwt
now = int(time.time())
key = open(os.environ["APP_PRIVATE_KEY_PATH"]).read()
token = jwt.encode({"iat": now - 60, "exp": now + 500, "iss": os.environ["APP_ID"]}, key, "RS256")
api = httpx.Client(base_url="https://api.github.com", headers={"Authorization": "Bearer " + token}, timeout=30)
if sys.argv[1:2] == ["resend"]:
    for id in sys.argv[2:]:
        print(id, api.post(f"/app/hook/deliveries/{id}/attempts").status_code)
    sys.exit()
api.patch("/app/hook/config", json={"url": os.environ["URL"] + "/webhook"}).raise_for_status()
print("GitHub now sends to", os.environ["URL"])
wanted = {("pull_request", "opened"), ("pull_request", "synchronize"), ("pull_request", "ready_for_review"), ("issue_comment", "created")}
for d in api.get("/app/hook/deliveries", params={"per_page": 100}).raise_for_status().json():
    if d["status_code"] < 400:
        break  # Everything before this one arrived.
    if (d["event"], d["action"]) in wanted:
        sent = api.get(f"/app/hook/deliveries/{d['id']}").json()["request"]["payload"]
        on = sent.get("pull_request") or sent["issue"]
        said = (sent.get("comment") or {}).get("body", "")[:60].replace("\n", " ")
        print("missed", d["id"], d["delivered_at"][:19], d["event"], d["action"], f"{sent['repository']['name']}#{on['number']}", said)
PY
