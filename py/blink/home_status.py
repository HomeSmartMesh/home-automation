"""Read the Blink systems of one home, without changing anything.

Usage: python home_status.py <home> [--sign-in]

Only the account overview is requested: no picture, no clip, no arming.
--sign-in allows a new sign-in, which can send a code to the account owner.
Without it, only a saved session is used. See README.md.
"""
import argparse
import asyncio
import json
import logging
import os
import sys
import uuid
from pathlib import Path

from aiohttp import ClientSession
from blinkpy import api
from blinkpy.auth import Auth, BlinkTwoFARequiredError, LoginError
from blinkpy.blinkpy import Blink

ROOT = Path.home() / ".config" / "blink"


def save_private(path, data):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(data, file, indent=2)
    os.replace(tmp, path)


def show(homescreen):
    networks = homescreen.get("networks") or []
    print(f"{len(networks)} system(s)")
    for net in networks:
        def mine(kind):
            return [d for d in homescreen.get(kind) or []
                    if str(d.get("network_id")) == str(net["id"])]
        print(f"{net.get('name')}: {'armed' if net.get('armed') else 'disarmed'}")
        for sync in mine("sync_modules"):
            print(f"  sync module: {sync.get('status')}")
        for kind in ("cameras", "owls", "doorbells"):
            for cam in mine(kind):
                print(f"  {cam.get('name')}: {cam.get('status')}, battery {cam.get('battery')}")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("home")
    parser.add_argument("--sign-in", action="store_true")
    args = parser.parse_args()
    folder = ROOT / args.home
    session_file = folder / "session.json"      # written here, renewed on each run
    source = session_file if session_file.exists() else folder / "credentials.json"
    if not source.exists():
        sys.exit(f"No sign-in for {args.home}: {source} is missing")
    data = json.loads(source.read_text())
    if not data.get("hardware_id"):
        data["hardware_id"] = str(uuid.uuid4()).upper()

    async with ClientSession() as session:
        blink = Blink(session=session)
        blink.auth = auth = Auth(data, no_prompt=True, session=session)
        token = None
        if auth.refresh_token:
            token = await api.oauth_refresh_token(auth, auth.refresh_token, auth.hardware_id)
        if token:
            await auth._process_token_data(token)
        elif not args.sign_in:
            sys.exit("No valid session. Run again with --sign-in.")
        else:
            auth.refresh_token = None
            try:
                await auth.startup()
            except BlinkTwoFARequiredError:
                if not sys.stdin.isatty():
                    sys.exit("Password accepted, Blink wants a code. Run --sign-in in a terminal.")
                code = input("Code from Blink: ").strip()
                if not await auth.complete_2fa_login(code):
                    sys.exit("Blink refused the code. Don't retry right away.")
            except LoginError:
                sys.exit("Blink refused the sign-in. Don't retry right away.")
        save_private(session_file, auth.login_attributes)
        blink.setup_urls()
        await blink.get_homescreen()
        show(blink.homescreen)


logging.basicConfig(level=logging.ERROR)
asyncio.run(main())
