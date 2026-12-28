"""Point the GitHub App at the running tunnel and list the events it missed, or send some of those again by their ID."""

import sys
import time

import httpx

from garmrr.server.adapters.github.auth import app_token

WANTED = {("pull_request", "opened"), ("pull_request", "synchronize"), ("pull_request", "ready_for_review"),
          ("issue_comment", "created")}


def address():
    host = None
    for _ in range(60):
        try:
            host = httpx.get("http://tunnel:2000/quicktunnel").json()["hostname"]
            found = httpx.get("https://cloudflare-dns.com/dns-query", params={"name": host, "type": "A"},
                              headers={"Accept": "application/dns-json"}).json()
            exists = any(answer["type"] == 1 for answer in found.get("Answer", ()))
            if exists and httpx.get("http://tunnel:2000/ready").is_success:
                return "https://" + host
        except (httpx.TransportError, ValueError, KeyError):
            pass
        time.sleep(1)
    raise SystemExit(f"Cloudflare gave the address {host}, but it does not work yet. GitHub was not changed. "
                     "A new address can take many minutes, so leave the tunnel running and try again"
                     if host else "The tunnel did not start. See: docker compose logs tunnel")


again = sys.argv[1:]
url = None if again else address()
print(url or "Sending again", flush=True)
api = httpx.Client(base_url="https://api.github.com", headers={"Authorization": "Bearer " + app_token()}, timeout=30)
for delivery in again:
    print(delivery, api.post(f"/app/hook/deliveries/{delivery}/attempts").status_code)
if url:
    api.patch("/app/hook/config", json={"url": url + "/webhook"}).raise_for_status()
    print("GitHub now sends to this address")
    for event in api.get("/app/hook/deliveries", params={"per_page": 100}).raise_for_status().json():
        if event["status_code"] < 400:
            break
        if (event["event"], event["action"]) in WANTED:
            sent = api.get(f"/app/hook/deliveries/{event['id']}").json()["request"]["payload"]
            number = (sent.get("pull_request") or sent["issue"])["number"]
            print("missed", event["id"], event["delivered_at"][:19], event["event"], event["action"],
                  f"{sent['repository']['name']}#{number}")
