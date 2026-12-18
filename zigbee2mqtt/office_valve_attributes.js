// Passive radiator valve telemetry. Retain the deployed extension name.
const ROOMS = new Map([
    ["living trv", "livingroom"],
    ["bedroom heat", "bedroom"],
    ["office heat", "office"],
    ["kitchen heat", "kitchen"],
    ["bathroom heat", "bathroom"],
]);
// Raw demand at fully open: a byte on the Eurotronic Spirit, a percentage on the Shelly BLU TRV.
const FULL_DEMAND = { SPZB0001: 255, "BLU TRV": 100 };
const TEMPERATURE_FIELDS = {
    localTemp: { topic: "local_temperature", min: -50, max: 100 },
    occupiedHeatingSetpoint: { topic: "occupied_heating_setpoint", min: 4, max: 30 },
    unoccupiedHeatingSetpoint: { topic: "unoccupied_heating_setpoint", min: 4, max: 30 },
    currentHeatingSetpoint: { topic: "current_heating_setpoint", min: 5, max: 30, legacyId: 0x4003 },
};

module.exports = class OfficeValveAttributes {
    constructor(zigbee, mqtt, state, publishEntityState, eventBus, enableDisableExtension, restartCallback, addExtension, settings, logger) {
        this.mqtt = mqtt;
        this.eventBus = eventBus;
        this.logger = logger;
        this.reportTimes = new Map();
    }

    start() {
        this.startedAtMs = Date.now();
        this.eventBus.onDeviceMessage(this, (event) => this.observe(event));
        this.heartbeat();
        this.timer = setInterval(() => this.heartbeat(), 60_000);
    }

    stop() {
        clearInterval(this.timer);
        this.eventBus.removeListeners(this);
    }

    heartbeat() {
        const observedAtMs = Date.now();
        for (const room of ROOMS.values()) {
            this.publish("observer", { observedAtMs, startedAtMs: this.startedAtMs },
                `valve-diagnostics/${room}/recovery`);
        }
    }

    observe({ device, type, cluster, endpoint, data }) {
        const room = ROOMS.get(device.name);
        const fullDemand = FULL_DEMAND[device.zh.modelID];
        if (!room || !fullDemand) return;
        const observedAtMs = Date.now();
        const base = `valve-diagnostics/${room}`;
        const recovery = { observedAtMs, startedAtMs: this.startedAtMs };
        this.publish("frame", recovery, `${base}/recovery`);
        if (cluster !== "hvacThermostat" || endpoint?.ID !== 1) return;
        if (type !== "attributeReport" && type !== "readResponse") return;

        if (type === "attributeReport" && Object.keys(data ?? {}).length) {
            this.publish("report", recovery, `${base}/recovery`);
        }
        const demand = data?.pIHeatingDemand;
        if (type === "attributeReport" && Number.isInteger(demand) && demand >= 0 && demand <= fullDemand) {
            const valuePct = Math.round(demand * 100 / fullDemand);
            this.publish("heating_demand", { valuePct, observedAtMs, kind: type },
                base);
        }
        for (const [attribute, { topic, min, max, legacyId }] of Object.entries(TEMPERATURE_FIELDS)) {
            const rawValue = data?.[attribute] ?? (legacyId === undefined ? undefined : data?.[legacyId]);
            if (!Number.isInteger(rawValue)) continue;
            const valueC = rawValue / 100;
            if (valueC < min || valueC > max) continue;
            const key = `${base}/${topic}`;
            if (type === "attributeReport") this.reportTimes.set(key, observedAtMs);
            this.publish(topic, {
                valueC, observedAtMs, kind: type,
                reportObservedAtMs: this.reportTimes.get(key) ?? null,
            }, base);
        }
    }

    publish(field, reading, baseTopic) {
        this.mqtt.publish(`${baseTopic}/${field}`, JSON.stringify(reading), { clientOptions: { retain: true } })
            .catch((error) => this.logger.warning(`Valve diagnostics: ${error.message}`));
    }
};
