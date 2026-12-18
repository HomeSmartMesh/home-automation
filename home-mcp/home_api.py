"""Client for the few Home API routes that Home MCP uses."""

import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

BUSY_SECONDS = 10


class HomeApiError(Exception):
    """The request had no effect."""


class NoAnswer(Exception):
    """A command was sent, but its outcome is unknown."""


class HomeApi:
    def __init__(self, url, read_timeout=5, command_timeout=60, busy_seconds=BUSY_SECONDS):
        self.base = url.rstrip("/") + "/api/home/v1"
        self.read_timeout = read_timeout
        self.command_timeout = command_timeout
        self.busy_seconds = busy_seconds
        self.opener = build_opener(ProxyHandler({}))

    def state(self):
        try:
            with self.opener.open(self.base + "/state", timeout=self.read_timeout) as response:
                return json.load(response)
        except (OSError, ValueError):
            raise HomeApiError("The Home API is not answering, so the state of the home is unknown.") from None

    def command(self, route, body):
        """Send one command and return {id: status}. Only a busy Home API is asked again."""
        deadline = time.monotonic() + self.busy_seconds
        while True:
            try:
                request = Request(self.base + route, method="POST", data=json.dumps(body).encode(),
                                  headers={"Content-Type": "application/json"})
                with self.opener.open(request, timeout=self.command_timeout) as response:
                    return {item["id"]: item["status"] for item in json.load(response)["results"]}
            except HTTPError as error:
                try:
                    reason = json.load(error)["error"]
                except (OSError, ValueError, KeyError, TypeError):
                    reason = f"HTTP {error.code}"
                if error.code == 409 and "in progress" in reason and time.monotonic() < deadline:
                    time.sleep(0.5)
                    continue
                if error.code >= 500:
                    raise NoAnswer from None
                raise HomeApiError(f"The Home API refused this: {reason}.") from None
            except URLError as error:
                if isinstance(error.reason, ConnectionRefusedError):
                    raise HomeApiError("The Home API is not running. Nothing was sent.") from None
                raise NoAnswer from None
            except (OSError, ValueError, KeyError, TypeError):
                raise NoAnswer from None
