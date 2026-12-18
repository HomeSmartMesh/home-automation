// Deliver commands to Shelly BLU TRVs promptly.
//
// The valve polls the coordinator every 20 s and the coordinator drops a queued frame after about
// 3 s, so a single write is usually lost. The converter keeps the command, but only resends it when
// the valve reports by itself, which can take many minutes. This extension keeps a frame waiting
// until the valve confirms the value, and repeats a read until the valve answers. Senders publish once.
// Repeated reads go straight to the valve: one that misses its poll is expected, and Zigbee2MQTT would
// show each as an error. Only a valve that stays silent until the deadline is worth a warning.
//
// Once the valve confirms a new mode, its display blinks, so that someone who opened or closed a window
// sees that heating paused or resumed. The display is otherwise dark.
const MODEL = "SBTR-001AEU";
const RECORDS = "shelly_trv_heating_setpoints_v4";
const KEYS = { system_mode: "systemMode", occupied_heating_setpoint: "occupiedHeatingSetpoint" };
const INTERVAL_MS = 3_000;
const GIVE_UP_MS = 120_000;
const BLINK_SECONDS = 5;
// A blink that comes much later than the change it confirms would only confuse.
const BLINK_GIVE_UP_MS = 30_000;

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
            if (key === "system_mode" && !read) this.waiting.delete(`${device.ieeeAddr}/blink`);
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
            if (item.blink) {
                this.blink(id, item);
                continue;
            }
            const record = this.zigbee.resolveEntity(item.name)?.zh.meta[RECORDS]?.[item.key];
            if (!item.read && (!record || record.status === "confirmed")) {
                this.waiting.delete(id);
                if (record && item.key === "system_mode") {
                    // Added while iterating, so the first attempt goes out now, while the valve is still awake.
                    this.waiting.set(id.replace("/system_mode", "/blink"), { blink: true, name: item.name, since: Date.now() });
                }
            } else if (Date.now() - item.since >= GIVE_UP_MS) {
                this.logger.warning(`Shelly valve delivery: '${item.name}' did not ${item.read ? `answer a read of ${item.key}` : `confirm ${item.key}=${item.value}`}`);
                this.waiting.delete(id);
            } else if (!served.has(item.name)) {
                served.add(item.name);
                // A failed write goes out again. A sent one only needs reading back: setting the mode
                // the valve already has produces no report of its own.
                if (item.read) this.read(item);
                else if (record.deliveryStatus === "failed") this.send(`${item.topic}/set`, { [item.key]: item.value });
                else if (record.deliveryStatus === "sent") this.read(item);
            }
        }
        if (!this.waiting.size) this.rest();
    }

    read(item) {
        // The same read as the converter's. The answer arrives as a normal message from the valve.
        this.zigbee.resolveEntity(item.name)?.zh.getEndpoint(1)
            ?.read("hvacThermostat", [KEYS[item.key]], { timeout: INTERVAL_MS, sendPolicy: "immediate" })
            // The valve was asleep. The next tick tries again.
            .catch(() => {});
    }

    blink(id, item) {
        if (item.busy) return;
        if (Date.now() - item.since >= BLINK_GIVE_UP_MS) {
            this.waiting.delete(id);
            return;
        }
        const endpoint = this.zigbee.resolveEntity(item.name)?.zh.getEndpoint(1);
        if (!endpoint) return;
        item.busy = true;
        endpoint.command("genIdentify", "identify", { identifytime: BLINK_SECONDS }).then(
            () => {
                if (this.waiting.get(id) === item) this.waiting.delete(id);
            },
            // The valve was asleep. The next tick tries again.
            () => { item.busy = false; },
        );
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
