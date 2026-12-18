// Deliver commands to Shelly BLU TRVs promptly.
//
// The valve polls the coordinator every 20 s and the coordinator drops a queued frame after about
// 3 s, so a single write is usually lost. The converter keeps the command, but only resends it when
// the valve reports by itself, which can take many minutes. This extension keeps a frame waiting
// until the valve confirms the value, and repeats a read until the valve answers. Senders publish once.
const MODEL = "SBTR-001AEU";
const RECORDS = "shelly_trv_heating_setpoints_v4";
const KEYS = { system_mode: "systemMode", occupied_heating_setpoint: "occupiedHeatingSetpoint" };
const INTERVAL_MS = 3_000;
const GIVE_UP_MS = 120_000;

module.exports = class ShellyValveDelivery {
    constructor(zigbee, mqtt, state, publishEntityState, eventBus, enableDisableExtension, restartCallback, addExtension, settings, logger) {
        this.zigbee = zigbee;
        this.eventBus = eventBus;
        this.settings = settings;
        this.logger = logger;
        this.waiting = new Map();
        this.sending = false;
    }

    start() {
        this.eventBus.onMQTTMessage(this, (event) => this.command(event));
        this.eventBus.onDeviceMessage(this, (event) => this.answer(event));
    }

    stop() {
        this.waiting.clear();
        this.rest();
        this.eventBus.removeListeners(this);
    }

    command({ topic, message }) {
        const base = `${this.settings.get().mqtt.base_topic}/`;
        const read = topic.endsWith("/get");
        if (this.sending || !topic.startsWith(base) || !(read || topic.endsWith("/set"))) return;
        const name = topic.slice(base.length, -4);
        const device = this.zigbee.resolveEntity(name);
        if (device?.definition?.model !== MODEL) return;
        let body;
        try {
            body = JSON.parse(message);
        } catch {
            return;
        }
        for (const key of Object.keys(KEYS)) {
            const id = `${device.ieeeAddr}/${key}`;
            // A waiting command already ends with a read.
            if (body?.[key] === undefined || (read && this.waiting.has(id))) continue;
            // A newer command for the same setting replaces the one still waiting.
            this.waiting.set(id, { topic: base + name, name, key, read, value: body[key], since: Date.now() });
        }
        if (this.waiting.size && !this.timer) this.timer = setInterval(() => this.tick(), INTERVAL_MS);
    }

    answer({ device, type, cluster, data }) {
        if (cluster !== "hvacThermostat" || !["readResponse", "attributeReport"].includes(type)) return;
        for (const [key, attribute] of Object.entries(KEYS)) {
            const id = `${device.ieeeAddr}/${key}`;
            if (data[attribute] !== undefined && this.waiting.get(id)?.read) this.waiting.delete(id);
        }
    }

    tick() {
        const served = new Set();
        for (const [id, item] of this.waiting) {
            const record = this.zigbee.resolveEntity(item.name)?.zh.meta[RECORDS]?.[item.key];
            if (!item.read && (!record || record.status === "confirmed")) {
                this.waiting.delete(id);
            } else if (Date.now() - item.since >= GIVE_UP_MS) {
                this.logger.warning(`Shelly valve delivery: '${item.name}' did not ${item.read ? `answer a read of ${item.key}` : `confirm ${item.key}=${item.value}`}`);
                this.waiting.delete(id);
            } else if (!served.has(item.name)) {
                served.add(item.name);
                // A failed write goes out again. A sent one only needs reading back: setting the mode
                // the valve already has produces no report of its own.
                if (item.read) this.send(`${item.topic}/get`, { [item.key]: "" });
                else if (record.deliveryStatus === "failed") this.send(`${item.topic}/set`, { [item.key]: item.value });
                else if (record.deliveryStatus === "sent") this.send(`${item.topic}/get`, { [item.key]: "" });
            }
        }
        if (!this.waiting.size) this.rest();
    }

    rest() {
        if (this.timer) clearInterval(this.timer);
        this.timer = undefined;
    }

    send(topic, body) {
        // Internal only: the broker, the command history and other clients see each command once.
        this.sending = true;
        try {
            this.eventBus.emitMQTTMessage({ topic, message: JSON.stringify(body) });
        } finally {
            this.sending = false;
        }
    }
};
