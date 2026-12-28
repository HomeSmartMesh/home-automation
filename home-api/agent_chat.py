"""Passes the chat of the Home App on to agent-runner. The Home API has checked the device and its role before."""

import json
import re
from http.client import HTTPConnection, HTTPException
from pathlib import Path


class AgentChat:
    def __init__(self, port, key_file):
        self.port, self.key_file = port, Path(key_file).expanduser()

    def forward(self, method, route, body=None):
        """The status and the answer of agent-runner, which knows only one caller and not the devices."""
        if not re.fullmatch(r"[a-z0-9/]{1,80}", route):
            return 404, {"error": "Not found"}
        connection = HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            headers = {"Authorization": "Bearer " + self.key_file.read_text().strip()}
            if body is not None:
                body = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            connection.request(method, "/api/agents/v1/" + route, body, headers)
            reply = connection.getresponse()
            answer = json.loads(reply.read())
        except (OSError, HTTPException, ValueError):
            return 502, {"error": "The agent service on Silent is not running"}
        finally:
            connection.close()
        if reply.status == 401:  # For the app, 401 would mean that its own session has ended.
            return 502, {"error": "The agent service on Silent refused the Home API"}
        return reply.status, answer
