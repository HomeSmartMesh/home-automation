// Publishes the nodes of the Matter Server on MQTT and sends commands back.
import {batteryCells, booleanEvent, buttonAction, convert, fieldMap, readFields, toCommands, unmappedClusters} from "./convert.mjs";
import {checkName} from "./registry.mjs";

const STALE_ACTION_MS = 10_000;
const SAVE_MS = 60_000;
const COMMISSION_TIMEOUT_MS = 5 * 60_000;

export class Bridge {
    /**
     * @param client the MatterClient, before startListening
     * @param publish (topic, text, {retain}) => void
     */
    constructor({client, publish, registry, base = "matter", log = console, now = Date.now}) {
        Object.assign(this, {client, registry, base, log, now});
        this.send = publish;
        this.devices = new Map();
        this.savedAt = now();
    }

    get topics() {
        return [`${this.base}/+/set`, `${this.base}/bridge/request/#`];
    }

    publish(topic, data, retain = false) {
        this.send(`${this.base}/${topic}`, data === null ? "" : JSON.stringify(data), {retain});
    }

    async start() {
        this.client.addEventListener("nodes_changed", (detail) => this.guard(() => this.changed(detail)));
        this.client.addNodeEventListener((event) => this.guard(() => this.event(event)));
        await this.client.startListening();
        for (const node of Object.values(this.client.nodes)) this.sync(node);
        this.publish("bridge/state", {state: "online"}, true);
        this.publishRegistry();
    }

    /** The Matter Server is gone. Nothing we know is current any more. */
    offline() {
        this.publish("bridge/state", {state: "offline"}, true);
        for (const device of this.devices.values()) this.availability(device, false);
        this.registry.save();
    }

    guard(action) {
        try {
            action();
        } catch (error) {
            this.log.error(`Bridge: ${error.stack}`);
        }
    }

    changed({reason, nodeId, attributeKey}) {
        const id = String(nodeId);
        if (reason === "node_removed") return this.removed(id);
        const node = this.client.nodes[id];
        if (!node) return;
        if (reason !== "attribute_updated") {
            const known = this.devices.has(id);
            this.sync(node);
            if (reason === "node_added" && !known) {
                const {name, id: device} = this.devices.get(id).entry;
                this.publish("bridge/event", {type: "device_joined", data: {friendly_name: name, id: device}});
            }
            this.publishRegistry();
            return;
        }
        const device = this.devices.get(id);
        if (!device) return;
        device.attributes = node.attributes;
        const name = fieldMap(node.attributes).get(attributeKey);
        if (!name) return;
        const value = convert(node.attributes, attributeKey);
        if (value === undefined) {
            // The device reports that it has no reading. An old value must not stay.
            delete device.fields[name];
            return this.state(device);
        }
        this.report(device, {[name]: value});
    }

    /** Compare a whole node with what was published. Used at start, after an interview and after a reconnect. */
    sync(node) {
        const id = String(node.node_id), fields = readFields(node.attributes);
        let device = this.devices.get(id);
        const fresh = !device, entry = device?.entry ?? this.registry.resolve(node.node_id, node.attributes, (item) => item in this.client.nodes);
        if (fresh) {
            // Cached by the server, so this is no observation. last_seen keeps the time of the last real report.
            entry.lastSeen ??= Date.parse(`${node.date_commissioned.slice(0, 23)}Z`) || this.now();
            // Compared with the last run, so a window opened while the bridge was down counts as a report.
            const before = entry.fields ?? fields;
            device = {entry, nodeId: node.node_id, attributes: node.attributes, fields: before, observed: {...before}, lastEvent: -1n};
            this.devices.set(id, device);
        }
        device.attributes = node.attributes;
        const news = Object.fromEntries(Object.entries(fields).filter(([name, value]) => device.fields[name] !== value));
        device.fields = entry.fields = fields;
        if (Object.keys(news).length) this.report(device, news);
        else if (fresh) this.state(device);
        this.availability(device, node.available);
    }

    removed(id) {
        const device = this.devices.get(id);
        if (!device) return;
        this.devices.delete(id);
        this.registry.release(device.entry);
        this.clear(device.entry.name);
        this.publish("bridge/event", {type: "device_leave", data: {friendly_name: device.entry.name, id: device.entry.id}});
        this.publishRegistry();
    }

    clear(name) {
        this.publish(name, null, true);
        this.publish(`${name}/availability`, null, true);
    }

    availability(device, available) {
        if (device.available === available) return;
        device.available = available;
        this.publish(`${device.entry.name}/availability`, {state: available ? "online" : "offline"}, true);
    }

    /** Fields the device just sent. */
    report(device, fields) {
        this.seen(device);
        Object.assign(device.fields, fields);
        // A contact is reported as an attribute and as an event. Only the first of the two is an observation.
        const news = Object.fromEntries(Object.entries(fields).filter(
            ([name, value]) => typeof value !== "boolean" || device.observed[name] !== value));
        this.observe(device, news, this.now(), "attributeReport");
        this.state(device);
    }

    event(event) {
        const device = this.devices.get(String(event.node_id));
        if (!device) return;
        const number = BigInt(event.event_number);
        if (number <= device.lastEvent) return;
        device.lastEvent = number;
        // Type 1 is the time of day. Otherwise the device counts from its own start, and only the arrival is known.
        const sent = Number(event.timestamp);
        const stamp = Number(event.timestamp_type) === 1 && sent <= this.now() + 2000 ? sent : this.now();

        // Late events can arrive after the current value, so they never change the state.
        const flags = booleanEvent(device.attributes, event);
        if (flags) {
            this.seen(device);
            const [[name, value]] = Object.entries(flags);
            if (device.observed[name] !== value) this.observe(device, flags, stamp, "event");
            return;
        }
        const action = buttonAction(device.attributes, event);
        if (!action) return;
        this.seen(device);
        this.observe(device, action, stamp, "event");
        if (this.now() - stamp > STALE_ACTION_MS) {
            this.log.warn(`Bridge: late ${action.action} of ${device.entry.name} is not published as a command`);
            return;
        }
        this.publish(device.entry.name, {...this.payload(device), ...action});
    }

    seen(device) {
        device.entry.lastSeen = this.now();
        if (this.now() - this.savedAt >= SAVE_MS) {
            this.savedAt = this.now();
            this.registry.save();
        }
    }

    payload(device) {
        return {...device.fields, last_seen: new Date(device.entry.lastSeen).toISOString()};
    }

    state(device) {
        this.publish(device.entry.name, this.payload(device), true);
    }

    observe(device, fields, observedAtMs, source) {
        if (!Object.keys(fields).length) return;
        Object.assign(device.observed, fields);
        this.publish("telemetry/observation", {
            id: device.entry.id, name: device.entry.name, model: device.attributes["0/40/3"], observedAtMs, fields, source,
        });
    }

    publishRegistry() {
        this.publish("bridge/devices", [...this.devices.values()].map(({entry, nodeId, attributes, available, fields}) => ({
            id: entry.id, friendly_name: entry.name, node_id: String(nodeId), available,
            vendor: attributes["0/40/1"] ?? null, model: attributes["0/40/3"] ?? null,
            serial_number: entry.serial, software_version: attributes["0/40/10"] ?? null,
            fields: Object.keys(fields), battery: batteryCells(attributes), unmapped_clusters: unmappedClusters(attributes),
        })), true);
    }

    async message(topic, text, retained) {
        // A retained command would run again at every start.
        if (retained) return;
        const parts = topic.slice(this.base.length + 1).split("/");
        if (parts.length === 2 && parts[1] === "set") return this.set(parts[0], text);
        if (parts[0] === "bridge" && parts[1] === "request") return this.request(parts.slice(2).join("/"), text);
    }

    async set(name, text) {
        const device = this.find(name);
        try {
            if (!device) throw new Error("Unknown device");
            for (const item of toCommands(device.attributes, JSON.parse(text))) {
                if (item.kind === "command") {
                    await this.client.deviceCommand(device.nodeId, item.endpoint, item.cluster, item.command);
                } else {
                    await this.client.writeAttribute(device.nodeId, item.path, item.value);
                }
            }
        } catch (error) {
            this.log.error(`Bridge: ${name}/set failed: ${error.message}`);
            this.publish("bridge/event", {type: "set_failed", data: {friendly_name: name, error: error.message}});
        }
    }

    find(name) {
        const entry = this.registry.byName(name);
        return entry && this.devices.get(entry.node);
    }

    async request(command, text) {
        let request = {}, answer;
        try {
            request = text ? JSON.parse(text) : {};
            if (!request || typeof request !== "object") throw new Error("Expected a JSON object");
            answer = {status: "ok", data: await this.execute(command, request)};
        } catch (error) {
            answer = {status: "error", error: error.message, data: {}};
        }
        if (request?.transaction !== undefined) answer.transaction = request.transaction;
        this.publish(`bridge/response/${command}`, answer);
    }

    async execute(command, request) {
        const device = () => {
            const found = this.find(request.id);
            if (!found) throw new Error("Unknown device");
            return found;
        };
        switch (command) {
            case "health_check":
                return {healthy: true};
            case "device/commission": {
                if (typeof request.code !== "string" || !request.code.trim()) throw new Error("The pairing code is missing");
                if (request.name !== undefined) checkName(request.name);
                const node = await this.client.commissionWithCode(request.code.trim(),
                    request.network_only ?? !this.client.serverInfo.bluetooth_enabled, {timeout: COMMISSION_TIMEOUT_MS});
                if (!this.devices.has(String(node.node_id))) this.sync(node);
                const {entry} = this.devices.get(String(node.node_id));
                if (request.name !== undefined && request.name !== entry.name) this.rename(entry, request.name);
                this.publishRegistry();
                return {id: entry.id, friendly_name: entry.name};
            }
            case "device/rename": {
                const {entry} = device(), from = entry.name;
                this.rename(entry, request.to);
                return {from, to: entry.name};
            }
            case "device/remove": {
                const {entry, nodeId} = device();
                await this.client.removeNode(nodeId);
                return {id: entry.id};
            }
            case "device/interview": {
                const {entry, nodeId} = device();
                await this.client.interviewNode(nodeId);
                return {id: entry.id};
            }
            default:
                throw new Error("Unknown request");
        }
    }

    rename(entry, name) {
        const old = entry.name;
        this.registry.rename(entry, name);
        this.clear(old);
        const device = this.devices.get(entry.node);
        const available = device.available;
        device.available = undefined;
        this.state(device);
        this.availability(device, available);
        this.publishRegistry();
    }
}
