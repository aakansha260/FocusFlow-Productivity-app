#!/usr/bin/env python3
import json
import os
import platform
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


AGENT_VERSION = "0.1.0"
HEARTBEAT_INTERVAL_SECONDS = 30


def extract_token(raw_value):
    parsed = urllib.parse.urlparse(raw_value.strip())
    if parsed.scheme and parsed.netloc:
        query = urllib.parse.parse_qs(parsed.query)
        return query.get("token", [""])[0], f"{parsed.scheme}://{parsed.netloc}"
    return raw_value.strip(), "http://127.0.0.1:5000"


def post_json(url, payload):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def run_agent(raw_invite_value):
    token, base_url = extract_token(raw_invite_value)
    if not token:
        print("Missing invite token.")
        raise SystemExit(1)

    registration = post_json(
        f"{base_url}/api/device-invite/complete",
        {
            "token": token,
            "hostname": socket.gethostname(),
            "platform": platform.platform(),
            "agentVersion": AGENT_VERSION,
        },
    )

    device = registration["device"]
    agent_key = registration["agentKey"]
    print(f"Registered device: {device['name']} (id={device['id']})")
    print("Sending heartbeat every 30 seconds. Press Ctrl+C to stop.")

    try:
        while True:
            heartbeat = post_json(
                f"{base_url}/api/agent/heartbeat",
                {"deviceId": device["id"], "agentKey": agent_key},
            )
            print(heartbeat["message"])
            time.sleep(HEARTBEAT_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\nAgent stopped.")
    except urllib.error.HTTPError as exc:
        print(f"Heartbeat failed: {exc.read().decode('utf-8', errors='ignore')}")
        raise SystemExit(1)


def get_invite_value():
    if len(sys.argv) == 2:
        return sys.argv[1]
    if os.environ.get("FOCUSFLOW_INVITE_LINK"):
        return os.environ["FOCUSFLOW_INVITE_LINK"]
    print('Usage: focusflow-agent "<invite-link-or-token>"')
    raise SystemExit(1)


def main():
    run_agent(get_invite_value())


if __name__ == "__main__":
    main()
