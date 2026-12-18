"""One bounded, user-initiated Zigbee join window for Home App's Health screen."""

import time
from threading import Lock
from uuid import uuid4

# Zigbee2MQTT and the routers close the window themselves after this time, so it ends
# even if this service or the phone goes away.
JOIN_SECONDS = 180
RESPONSE_TIMEOUT = 15
# An interview can finish after the window has closed.
INTERVIEW_GRACE = 180
ENDED = {"finished", "closed", "expired", "failed", "timed_out"}


class ZigbeeJoin:
    """Opens joining through one router and records what the bridge reports.

    Nothing is saved. After a restart the retained bridge info still says whether joining is open.
    """

    def __init__(self, base_topic, publish, wall=time.time, clock=time.monotonic):
        self.request_topic = f"{base_topic}/bridge/request/permit_join" if base_topic else None
        self.response_topic = f"{base_topic}/bridge/response/permit_join" if base_topic else None
        self.event_topic = f"{base_topic}/bridge/event" if base_topic else None
        self.info_topic = f"{base_topic}/bridge/info" if base_topic else None
        self.publish = publish
        self.wall = wall
        self.clock = clock
        self.lock = Lock()
        self.open = None
        self.ends_at = None
        self.session = None

    def refresh(self):
        # Called with the lock held.
        item = self.session
        if not item:
            return None
        if item["status"] in ("opening", "closing") and self.clock() >= item["deadline"]:
            self.end("timed_out", "Zigbee2MQTT did not answer")
        elif item["status"] == "open" and self.wall() >= item["endsAt"]:
            self.end("expired")
        return item["status"]

    def end(self, status, error=None):
        # Called with the lock held.
        self.session.update(status=status, error=error, finishedAt=int(self.wall()))

    def start(self, router, expected, registry, names):
        """Open joining through one router. A repeated request never extends the window."""
        with self.lock:
            status = self.refresh()
            if status in ("opening", "open", "closing"):
                same = (router, expected) == (self.session["routerId"], self.session["expectedId"])
                return "running" if same and status != "closing" else "busy"
            if self.open:
                return "busy"
            if registry is None or not self.request_topic:
                return "unavailable"
            device = registry.get(router)
            if not device or device.get("disabled") or device.get("type") not in ("Router", "Coordinator"):
                return "unknown_router"
            if expected is not None and expected not in names:
                return "unknown_device"
            coordinator = device["type"] == "Coordinator"
            now = int(self.wall())
            transaction = str(uuid4())
            self.session = {
                "transaction": transaction, "status": "opening", "deadline": self.clock() + RESPONSE_TIMEOUT,
                "routerId": router, "routerName": device.get("friendly_name") or router,
                "expectedId": expected, "expectedName": names.get(expected),
                "startedAt": now, "endsAt": now + JOIN_SECONDS, "finishedAt": None, "error": None, "devices": {},
            }
            # Zigbee2MQTT resolves the coordinator by this name whatever it is called.
            target = "Coordinator" if coordinator else router
            if not self.publish(self.request_topic, {"time": JOIN_SECONDS, "device": target,
                                                     "transaction": transaction}):
                self.end("failed", "Could not publish the request")
                return "failed"
            return "running"

    def stop(self):
        """Close joining, including a window that was opened elsewhere."""
        with self.lock:
            self.refresh()
            if not self.request_topic:
                return "unavailable"
            return "closing" if self.close() else "failed"

    def close(self):
        # Called with the lock held.
        transaction = str(uuid4())
        sent = self.publish(self.request_topic, {"time": 0, "transaction": transaction})
        item = self.session
        if sent and item and item["status"] not in ENDED:
            item.update(status="closing", transaction=transaction, deadline=self.clock() + RESPONSE_TIMEOUT)
        return sent

    def observe_response(self, message):
        if not isinstance(message, dict):
            return
        with self.lock:
            status = self.refresh()
            if status not in ("opening", "closing") or message.get("transaction") != self.session["transaction"]:
                return
            if message.get("status") != "ok":
                self.end("failed", str(message.get("error") or "Zigbee2MQTT refused the request"))
            elif status == "opening":
                self.session["status"] = "open"
            else:
                self.end("finished" if self.settled() else "closed")

    def observe_info(self, message):
        if not isinstance(message, dict) or type(message.get("permit_join")) is not bool:
            return
        with self.lock:
            self.open = message["permit_join"]
            end = message.get("permit_join_end")
            self.ends_at = int(end / 1000) if self.open and type(end) in (int, float) else None
            if not self.open and self.refresh() == "open":
                # Closed from elsewhere. At the end of the window this is the normal expiry.
                early = self.session["endsAt"] - self.wall() > 5
                self.end("closed" if early else "expired")

    def settled(self):
        # Called with the lock held.
        row = self.session["devices"].get(self.session["expectedId"])
        return bool(row) and row["phase"] in ("interviewed", "interview_failed")

    def observe_event(self, message):
        data = message.get("data") if isinstance(message, dict) else None
        ieee = data.get("ieee_address") if isinstance(data, dict) else None
        if not isinstance(ieee, str):
            return
        with self.lock:
            status = self.refresh()
            item = self.session
            if status is None or status in ("opening", "failed"):
                return
            kind = message.get("type")
            known = ieee in item["devices"]
            if item["finishedAt"] is not None and (
                    not known or self.wall() - item["finishedAt"] > INTERVIEW_GRACE):
                return
            if kind == "device_joined":
                phase = "joined"
            elif kind == "device_announce" and not known and ieee == item["expectedId"]:
                # A rejoin with the saved network key announces without a join event. Other
                # devices announce at any time, so only the expected one counts.
                phase = "joined"
            elif kind == "device_interview" and (known or ieee == item["expectedId"]):
                phase = {"started": "interviewing", "successful": "interviewed",
                         "failed": "interview_failed"}.get(data.get("status"))
            elif kind == "device_leave" and known:
                phase = "left"
            else:
                phase = None
            if phase is None:
                return
            item["devices"][ieee] = {"id": ieee, "name": data.get("friendly_name") or ieee, "phase": phase,
                                     "at": int(self.wall())}
            if status == "open" and self.settled():
                self.close()

    def disconnect(self):
        with self.lock:
            self.open = self.ends_at = None

    def snapshot(self):
        with self.lock:
            self.refresh()
            session, waiting = None, bool(self.open)
            if self.session:
                finished = self.session["finishedAt"]
                waiting = waiting or finished is None or (
                    self.wall() - finished <= INTERVIEW_GRACE
                    and any(row["phase"] in ("joined", "interviewing") for row in self.session["devices"].values()))
                session = {key: value for key, value in self.session.items()
                           if key not in ("transaction", "deadline")}
                session["devices"] = [
                    {**row, "expected": None if session["expectedId"] is None else row["id"] == session["expectedId"]}
                    for row in sorted(session["devices"].values(), key=lambda row: row["at"])]
            return {"open": self.open, "endsAt": self.ends_at, "seconds": JOIN_SECONDS,
                    # True while something can still change, so clients know how long to poll quickly.
                    "waiting": waiting, "session": session}
