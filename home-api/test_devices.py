import base64
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import notify
from agent_chat import AgentChat
from devices import OPENSSL, PURPOSE, Devices, code, decode_key
from server import Handler

ROOT = Path(__file__).resolve().parent


def openssl(*args, given=None):
    return subprocess.run([OPENSSL, *args], input=given, capture_output=True, check=True).stdout


class Stand(BaseHTTPRequestHandler):
    """Stands in for agent-runner and for Firebase. Keeps what it was asked."""

    def log_message(self, *_):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append((self.command, self.path, self.headers.get("Authorization"), body))
        status = 404 if b"gone:" in body else self.server.status
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b'{"access_token": "access", "expires_in": 3600}')

    do_GET = do_POST = answer


class DevicesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.stand = self.serve(Stand, calls=[], status=200)
        (self.home / "app.key").write_text("runner-key\n")
        self.devices = Devices(self.home / "state.db")
        self.server = self.serve(Handler, origin=None, write_token=None, devices=self.devices, state=SimpleNamespace(),
                                 agent_chat=AgentChat(self.stand.server_port, self.home / "app.key"))

    def serve(self, handler, **values):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        vars(server).update(values)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        return server

    def request(self, path, body=None, key=None, kind="application/json"):
        if not path.startswith("/"):
            path = "/api/agents/v1/" + path
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": kind, **({"Authorization": f"Bearer {key}"} if key else {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def phone(self, name):
        private = str(self.home / name)
        openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", private)
        return private, base64.b64encode(openssl("pkey", "-in", private, "-pubout", "-outform", "DER")).decode()

    def hello(self, key, path="devices/hello"):
        return self.request(path, {"key": key, "model": "Phone <1>"})

    def login(self, nonce, private, purpose=PURPOSE):
        signature = base64.b64encode(openssl("dgst", "-sha256", "-sign", private, given=f"{purpose}\n{nonce}".encode())).decode()
        return self.request("devices/login", {"nonce": nonce, "signature": signature})

    def owner(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "devices.py"), *args, "--database", str(self.home / "state.db")],
                              capture_output=True, text=True)

    def signed_in(self, name, role="admin"):
        private, key = self.phone(name)
        self.hello(key)
        self.devices.approve(code(decode_key(key)), name, role)
        return self.login(self.hello(key)[1]["nonce"], private)[1]["session"]

    def test_a_phone_signs_in_with_its_own_key(self):
        private, key = self.phone("mine")
        other, stranger = self.phone("other")
        self.assertEqual(self.hello(key), (200, {"approved": False}))
        self.assertEqual(self.hello(stranger, "/api/home/v1/devices/hello")[1], {"approved": False})
        self.assertEqual(self.hello("AAAA")[0], 400)
        self.assertEqual(self.login("made-up", private)[0], 401)
        shown = code(decode_key(key))
        self.assertIn(shown, self.owner("list").stdout)
        self.assertNotEqual(self.owner("approve", "AAAA-AAAA-AAAA").returncode, 0)
        self.assertEqual(self.owner("approve", shown.lower(), "--name", "mine").stdout, "mine (Phone 1) is approved as admin\n")
        self.assertIn("already in use", self.owner("approve", code(decode_key(stranger)), "--name", "mine").stderr)
        self.assertEqual(self.hello(stranger)[1], {"approved": False})
        self.assertEqual(self.login(self.hello(key)[1]["nonce"], other)[0], 401)
        self.assertEqual(self.login(self.hello(key)[1]["nonce"], private, "something else")[0], 401)
        nonce = self.hello(key)[1]["nonce"]
        status, session = self.login(nonce, private)
        self.assertEqual(status, 200)
        self.assertEqual(self.login(nonce, private)[0], 401)
        self.assertEqual(self.request("conversations", key=session["session"])[0], 200)
        self.assertEqual(self.request("status", key="x" + session["session"])[0], 401)
        self.assertEqual(self.owner("remove", "mine").returncode, 0)
        self.assertEqual(self.request("status", key=session["session"])[0], 401)

    def test_waiting_phones_go_after_a_while(self):
        for number in range(25):
            self.devices.hello(self.phone(f"p{number}")[1] if number < 2 else
                               base64.b64encode(decode_key(self.phone("x")[1])).decode(), "x")
        self.assertEqual(len(self.devices.pending()), 20)
        with mock.patch("devices.time.time", return_value=4_000_000_000):
            self.assertEqual(self.devices.pending(), [])

    def test_the_chat_needs_an_admin_and_passes_through(self):
        self.assertEqual(self.request("status")[0], 401)
        self.assertEqual(self.request("messages", {"text": "x"}, "wrong")[0], 401)
        self.assertEqual(self.request("messages", {"text": "x"}, self.signed_in("tablet", "user"))[0], 403)
        self.assertEqual(self.stand.calls, [])
        key = self.signed_in("mine")
        self.assertEqual(self.request("messages", {"text": "x" * 5000}, key)[0], 200)
        method, path, sent, body = self.stand.calls[-1]
        self.assertEqual((method, path, sent, json.loads(body)), ("POST", "/api/agents/v1/messages", "Bearer runner-key", {"text": "x" * 5000}))
        self.request("conversations/0123456789ab", key=key)
        self.assertEqual(self.stand.calls[-1][:2], ("GET", "/api/agents/v1/conversations/0123456789ab"))
        self.assertEqual(self.request("messages", {"text": "x"}, key, "text/plain")[0], 415)
        self.assertEqual(self.request("messages", ["x"], key)[0], 400)
        asked = len(self.stand.calls)
        self.assertEqual(self.request("devices/other", {}, key)[0], 404)
        self.assertEqual(self.request("status?x=../..", key=key)[0], 200)
        self.assertEqual(self.request("a/../../x", key=key)[0], 404)
        self.assertEqual(len(self.stand.calls), asked + 1)
        for status, shown in ((401, 502), (409, 409)):
            self.stand.status = status
            self.assertEqual(self.request("status", key=key)[0], shown)
        self.server.agent_chat = AgentChat(1, self.home / "app.key")
        self.assertEqual(self.request("status", key=key), (502, {"error": "The agent service on Silent is not running"}))

    def test_notifications_reach_admins_and_forget_lost_phones(self):
        base = f"http://127.0.0.1:{self.stand.server_port}"
        private = openssl("genrsa", "2048").decode()
        account = self.home / "account.json"
        account.write_text(json.dumps({"project_id": "p", "client_email": "a@b", "private_key": private}))
        mine, lost, guest = self.signed_in("mine"), self.signed_in("lost"), self.signed_in("guest", "user")
        self.assertEqual(self.request("devices/push", {"token": "no spaces"}, mine)[0], 400)
        for session, token in ((mine, "good:"), (lost, "gone:"), (guest, "guest:")):
            self.assertEqual(self.request("devices/push", {"token": token + "x" * 30}, session)[0], 200)
        with mock.patch.object(notify, "SIGN_IN", base + "/token"), mock.patch.object(notify, "SEND", base + "/{}/send"):
            self.assertTrue(notify.notify(self.devices, account, "Is it warm?", "Yes", "chat1"))
            self.assertEqual([call[1] for call in self.stand.calls], ["/token", "/p/send", "/p/send"])
            sent = next(json.loads(call[3]) for call in self.stand.calls if b"good:" in call[3])
            self.assertEqual(sent["message"]["notification"], {"title": "Is it warm?", "body": "Yes"})
            self.assertEqual((sent["message"]["data"], sent["message"]["android"]["notification"]["tag"]),
                             ({"conversation": "chat1"}, "chat1"))
            self.assertNotIn("validate_only", sent)
            self.assertEqual(self.devices.push_tokens(), ["good:" + "x" * 30])
            notify.notify(self.devices, account, "a", "b", check=True)
            self.assertTrue(json.loads(self.stand.calls[-1][3])["validate_only"])
        self.devices.remove("mine")
        self.assertFalse(notify.notify(self.devices, account, "a", "b"))

    def test_nothing_is_sent_outside_the_hours(self):
        for hour, minute, left in ((8, 59, 0), (9, 0, 43200), (20, 59, 60), (21, 0, 0), (0, 0, 0)):
            self.assertEqual(notify.seconds_left(datetime(2026, 12, 28, hour, minute), (9, 21)), left)


if __name__ == "__main__":
    unittest.main()
