// Passive pilot for the Living Room Eurotronic Spirit on Zigbee2MQTT 1.37.1.
const ROOM_TOPIC = "valve-diagnostics/livingroom";

module.exports = class LivingValveTelemetry {
    constructor(zigbee, mqtt, state, publishEntityState, eventBus, enableDisableExtension, restartCallback, addExtension, settings, logger) {
        this.mqtt = mqtt;
        this.eventBus = eventBus;
        this.logger = logger;
    }

    start() {
        this.startedAt = Date.now();
        this.lastReportAt = null;
        this.reportCount = 0;
        this.maxReportGapMs = null;
        this.eventBus.onDeviceMessage(this, (event) => this.observe(event));
        this.heartbeat();
        this.timer = setInterval(() => this.heartbeat(), 60_000);
    }

    stop() {
        clearInterval(this.timer);
        this.eventBus.removeListeners(this);
    }

    heartbeat() {
        this.publish("observer", { observedAt: Date.now() });
    }

    observe({ device, type, cluster, endpoint, data }) {
        if (device.name !== "living heat" || device.zh.modelID !== "SPZB0001") return;
        const observedAt = Date.now();
        this.publish("frame", { observedAt });
        if (type !== "attributeReport" || cluster !== "hvacThermostat" || endpoint.ID !== 1) return;
        const attributes = Object.keys(data ?? {});
        if (!attributes.length) return;
        if (this.lastReportAt !== null && observedAt >= this.lastReportAt) {
            this.maxReportGapMs = Math.max(this.maxReportGapMs ?? 0, observedAt - this.lastReportAt);
        }
        this.lastReportAt = observedAt;
        this.reportCount += 1;
        this.publish("report", {
            observedAt, attributes, count: this.reportCount, maxGapMs: this.maxReportGapMs,
        });
    }

    publish(kind, evidence) {
        const message = { startedAt: this.startedAt, ...evidence };
        this.mqtt.publish(`${ROOM_TOPIC}/${kind}`, JSON.stringify(message), { clientOptions: { retain: true } })
            .catch((error) => this.logger.warning(`Living valve telemetry: ${error.message}`));
    }
};
