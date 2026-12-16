"""Readback and serialized MQTT commands for the Office retro dimmer."""

import threading
import time

from state import RequestError


class RetroLight:
    id = "retro-light"
    request_topic = "esp/dimmer/request"
    response_topic = "esp/dimmer/response"

    def __init__(self, room, publish):
        self.room = room
        self.publish = publish
        self.changed = threading.Condition()
        self.io = threading.Lock()
        self.connected = False
        self.levels = None
        self.sync = False
        self.observed = 0.0
        self.sequence = 0
        self.curve = None

    @staticmethod
    def values(curve):
        levels = []
        left, middle, right = curve["left"], curve["middle"], curve["right"]
        for index in range(8):
            x = index / 7
            if middle is None:
                shape = left + (right - left) * x
            elif x <= 0.5:
                shape = left + (middle - left) * (2 * x)
            else:
                shape = middle + (right - middle) * (2 * x - 1)
            level = max(0, shape * curve["master"] / 100 - 1)
            levels.append(1000 + round(2000 * level / 99))
        return levels

    @staticmethod
    def recovered(levels):
        left, right = levels[0], levels[-1]
        linear = all(abs(value - (left + (right - left) * index / 7)) <= 2
                     for index, value in enumerate(levels))
        # Estimate the center from the two line segments bordering it.
        middle = None if linear else ((levels[3] + levels[4]) / 2 * 7 - (left + right) / 2) / 6

        def percent(value):
            return min(100, max(1, round(1 + (value - 1000) * 99 / 2000)))

        samples = [percent(value) if value is not None else None for value in (left, middle, right)]
        master = max(value for value in samples if value is not None)
        left, middle, right = [round(100 * value / master) if value is not None else None for value in samples]
        return {"master": master, "left": left, "middle": middle, "right": right}

    def broker_status(self, connected):
        with self.changed:
            self.connected = connected
            if not connected:
                self.sync = False
            self.changed.notify_all()

    def observe(self, data, retained):
        if retained or not isinstance(data, dict):
            return
        levels = data.get("list")
        if (type(data.get("alive")) is not bool or not isinstance(levels, list)
                or len(levels) != 8 or any(type(value) is not int or not 0 <= value <= 9900 for value in levels)):
            return
        with self.changed:
            if levels != self.levels:
                self.curve = self.recovered(levels)
            self.levels = levels
            self.sync = data["alive"]
            self.observed = time.monotonic()
            self.sequence += 1
            self.changed.notify_all()

    def available(self):
        return self.connected and self.sync and time.monotonic() - self.observed <= 45

    def snapshot(self, writes):
        with self.changed:
            available = self.available()
            return {"id": self.id, "available": available, "writable": writes and available, "curve": self.curve}

    def refresh(self):
        if not self.io.acquire(blocking=False):
            return
        try:
            with self.changed:
                if not self.connected:
                    return
                before = self.sequence
                if self.publish(self.request_topic, {"get": "status"}):
                    self.changed.wait_for(lambda: not self.connected or self.sequence != before, timeout=2.5)
        finally:
            self.io.release()

    def submit(self, curve):
        if (not isinstance(curve, dict) or set(curve) != {"master", "left", "middle", "right"}
                or any(type(curve[key]) is not int or not 1 <= curve[key] <= 100 for key in ("master",))
                or any(type(curve[key]) is not int or not 0 <= curve[key] <= 100
                       for key in ("left", "right"))
                or (curve["middle"] is not None and
                    (type(curve["middle"]) is not int or not 0 <= curve["middle"] <= 100))):
            raise RequestError(400, "Invalid retro-light curve")
        if not self.io.acquire(timeout=3):
            raise RequestError(409, "Retro light is busy")
        try:
            with self.changed:
                if not self.available():
                    raise RequestError(409, "Retro light is unavailable")
                levels = self.values(curve)
                before = self.sequence
                status = "failed"
                if self.publish(self.request_topic, {"list": levels}):
                    def confirmed():
                        return self.sequence != before and self.sync and self.levels == levels

                    self.changed.wait_for(lambda: not self.connected or confirmed(), timeout=4)
                    status = "confirmed" if confirmed() else "unconfirmed"
                    if status == "confirmed":
                        self.curve = dict(curve)
                return {"results": [{"id": self.id, "status": status}]}
        finally:
            self.io.release()
