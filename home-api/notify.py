#!/usr/bin/env python3
"""Notify the approved admin phones through Firebase Cloud Messaging. They get it without the VPN, and Google sees the text.

The one way from this server to the owner's phone, for the warnings and for the agents. It needs no running service, so
that a warning about the Home API itself gets through. See README.md.
"""

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
from devices import DATABASE, OPENSSL, Devices  # noqa: E402

ACCOUNT = Path("~/.config/home-automation-api/firebase-key.json").expanduser()
SIGN_IN = "https://oauth2.googleapis.com/token"
SEND = "https://fcm.googleapis.com/v1/projects/{}/messages:send"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


def seconds_left(clock, hours):
    """How long notifications may still arrive today, 0 outside the hours."""
    if not hours[0] <= clock.hour < hours[1]:
        return 0
    return (hours[1] - clock.hour) * 3600 - clock.minute * 60 - clock.second


def _part(data):
    return base64.urlsafe_b64encode(data if isinstance(data, bytes) else json.dumps(data).encode()).rstrip(b"=")


def _post(url, body, headers):
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=20) as reply:
        return json.load(reply)


def access(account):
    """A key for an hour, in exchange for a statement signed with the service account."""
    now = int(time.time())
    text = _part({"alg": "RS256", "typ": "JWT"}) + b"." + _part(
        {"iss": account["client_email"], "scope": SCOPE, "aud": SIGN_IN, "iat": now, "exp": now + 3600})
    with tempfile.NamedTemporaryFile("w") as key:  # Readable by this user only.
        key.write(account["private_key"])
        key.flush()
        signature = subprocess.run([OPENSSL, "dgst", "-sha256", "-sign", key.name], input=text,
                                   capture_output=True, check=True, timeout=10).stdout
    body = b"grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer&assertion=" + text + b"." + _part(signature)
    return _post(SIGN_IN, body, {"Content-Type": "application/x-www-form-urlencoded"})["access_token"]


def notify(devices, account_file, title, body, conversation=None, tag=None, seconds=86400, check=False):
    """Send to all approved admin phones now. True when at least one was reached.

    A phone that is offline gets it within `seconds` or never. The same tag replaces an older notification.
    """
    tokens = devices.push_tokens()
    if not tokens:
        return False
    account = json.loads(account_file.read_text())
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + access(account)}
    reached = False
    for token in tokens:
        message = {"token": token, "notification": {"title": title, "body": body},
                   "android": {"priority": "HIGH", "ttl": f"{seconds}s", "notification": {"channel_id": "answers"}}}
        if conversation:
            message["data"] = {"conversation": conversation}
        if tag or conversation:
            message["android"]["notification"]["tag"] = tag or conversation
        try:
            _post(SEND.format(account["project_id"]),
                  json.dumps({"message": message, **({"validate_only": True} if check else {})}).encode(), headers)
            reached = True
        except urllib.error.HTTPError as error:
            with error:
                if error.code == 404:  # The app is gone from this phone.
                    devices.forget_push(token)
                print(f"Notification refused with HTTP {error.code}", file=sys.stderr)
        except OSError as error:
            print(f"Notification not sent: {type(error).__name__}", file=sys.stderr)
    return reached


def main():
    parser = argparse.ArgumentParser(description="Notify the approved admin phones. Fails when none was reached, and outside "
                                                 "the hours in alerts/config.json.")
    parser.add_argument("title")
    parser.add_argument("text")
    parser.add_argument("--conversation", help="the chat with an agent that a tap opens")
    parser.add_argument("--tag", help="replaces an older notification with the same tag")
    parser.add_argument("--seconds", type=int, default=86400, help="a phone that is offline for longer never gets it")
    parser.add_argument("--check", action="store_true", help="only let Firebase check it, no phone gets anything")
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    config = json.loads((ROOT.parent / "alerts/config.json").read_text())
    left = seconds_left(datetime.now(), (config["from_hour"], config["to_hour"]))
    if not left and not args.check:
        raise SystemExit("No notification at this hour")
    try:
        reached = notify(Devices(args.database), ACCOUNT, args.title[:200], args.text[:600], args.conversation, args.tag,
                         min(args.seconds, left) or 60, args.check)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Notification not sent: {type(error).__name__}")
    return 0 if reached else "No phone was reached"


if __name__ == "__main__":
    raise SystemExit(main())
