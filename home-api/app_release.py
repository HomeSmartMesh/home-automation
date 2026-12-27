"""The newest Home App that its build on Silent offers, sent with every state."""

import json
import re
from pathlib import Path


def app_release(path):
    """Returns the content of version.json, or None when it is missing or doesn't fit."""
    try:
        item = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        release = {
            "versionCode": item["versionCode"], "versionName": item["versionName"], "file": item["file"],
            "size": item["size"], "sha256": item["sha256"],
        }
        fits = (type(release["versionCode"]) is int and type(release["size"]) is int and release["size"] > 0
                and isinstance(release["versionName"], str)
                and re.fullmatch(r"HomeApp-[0-9]+\.apk", release["file"])
                and re.fullmatch(r"[0-9a-f]{64}", release["sha256"]))
        return release if fits else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
