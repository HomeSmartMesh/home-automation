"""Verify that Zigbee2MQTT can answer its coordinator health check."""

import threading
from uuid import uuid4


class ZigbeeHealth:
    def __init__(self, base_topic, state):
        self.request_topic = f"{base_topic}/bridge/request/health_check"
        self.response_topic = f"{base_topic}/bridge/response/health_check"
        self.state = state
        self.condition = threading.Condition()
        self.transaction = None
        self.reply = None
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.monitor, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        with self.condition:
            self.stopped.set()
            self.condition.notify_all()
        self.thread.join(timeout=3)

    def observe(self, data, retained):
        if retained or not isinstance(data, dict):
            return
        with self.condition:
            if self.transaction is None or data.get("transaction") != self.transaction:
                return
            body = data.get("data")
            self.reply = (data.get("status") == "ok" and isinstance(body, dict)
                          and body.get("healthy") is True)
            self.condition.notify_all()

    def monitor(self):
        while not self.stopped.is_set():
            if not self.state.broker_connected():
                self.stopped.wait(1)
                continue
            with self.condition:
                self.transaction = str(uuid4())
                self.reply = None
                if self.state.publish(self.request_topic, {"transaction": self.transaction}):
                    self.condition.wait_for(lambda: self.reply is not None or self.stopped.is_set(), timeout=6)
                healthy = self.reply is True
                self.transaction = None
            if not self.stopped.is_set():
                self.state.report_zigbee_health(healthy)
            self.stopped.wait(30)
