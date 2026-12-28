"""Sign garmrr in to Grok. Run it inside the container, as README.md shows."""

import time

from core_ai.oauth import store, xai

device = xai.request_device_code()
print(f"Open {device.verification_uri_complete}\nand check that the code is {device.user_code}. Waiting...")
wait, end = device.interval, time.monotonic() + device.expires_in
while time.monotonic() < end:
    time.sleep(wait)
    try:
        store.save_token("grok", xai.poll_device_token(device))
    except xai.AuthorizationPending:
        continue
    except xai.SlowDown:
        wait += 5
        continue
    print("Signed in.")
    break
else:
    raise SystemExit("The code ran out. Run this again.")
