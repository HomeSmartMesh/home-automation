// Friendly names and stable ids. The Matter node id changes when a device is commissioned again, the name does not.
// The name lives on the device, as its Matter label. The copy here is for a device that lost its label or cannot store one.
import {mkdirSync, readFileSync, renameSync, writeFileSync} from "node:fs";
import {dirname} from "node:path";

const RESERVED = new Set(["bridge", "telemetry"]);
// The limit of a Matter label, in bytes of UTF-8.
const MAX_BYTES = 32;

export function checkName(name) {
    if (typeof name !== "string" || !name.trim() || name !== clean(name) || RESERVED.has(name)) {
        throw new Error("This name cannot be used");
    }
    if (Buffer.byteLength(name) > MAX_BYTES) throw new Error(`This name is longer than ${MAX_BYTES} bytes`);
    return name;
}

/** Without the characters that an MQTT topic cannot hold. */
export function clean(text) {
    return text.replace(/[/+#\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim();
}

function cut(text, bytes) {
    let short = "";
    for (const letter of text) {
        if (Buffer.byteLength(short + letter) > bytes) break;
        short += letter;
    }
    return short.trim();
}

export class Registry {
    constructor(path) {
        this.path = path;
        this.entries = [];
        if (!path) return;
        let text;
        try {
            text = readFileSync(path, "utf8");
        } catch (error) {
            if (error.code !== "ENOENT") throw error;
            return;
        }
        // A damaged file stops the bridge. Starting with an empty list would rename every device.
        this.entries = JSON.parse(text).devices;
    }

    save() {
        if (!this.path) return;
        mkdirSync(dirname(this.path), {recursive: true});
        writeFileSync(`${this.path}.tmp`, JSON.stringify({version: 1, devices: this.entries}, null, 1), {mode: 0o600});
        renameSync(`${this.path}.tmp`, this.path);
    }

    /**
     * Find or create the entry of a node. The vendor and product only tell devices apart, no rule depends on them.
     * @param present tells whether the server still has a node with this id
     */
    resolve(nodeId, attributes, present = () => false) {
        const node = String(nodeId);
        const vendor = Number(attributes["0/40/2"] ?? 0).toString(16).padStart(4, "0");
        const text = (key) => typeof attributes[key] === "string" && attributes[key].trim() ? attributes[key].trim() : null;
        const serial = text("0/40/15"), unique = text("0/40/18");
        const product = Number(attributes["0/40/4"] ?? 0);
        // Serial numbers are not always unique. Development firmware often has the same one on every board.
        // So a device only takes over the name of one that is gone from the server.
        const same = (item) => item.vendor === vendor && item.product === product && !(item.node && present(item.node))
            && ((serial && item.serial === serial) || (unique && item.unique === unique));
        // The node id comes first, because a firmware update can add the serial number later.
        let entry = this.entries.find((item) => item.node === node && item.vendor === vendor) ?? this.entries.find(same);
        if (!entry) {
            entry = {id: this.freeId(`matter-${vendor}-${serial ?? unique ?? `node-${node}`}`), vendor, product};
            this.entries.push(entry);
        }
        const before = JSON.stringify(entry);
        entry.name ??= this.freeName(text("0/40/3") ?? "device", entry, ` ${entry.id.slice(-4)}`);
        Object.assign(entry, {node, serial: serial ?? entry.serial ?? null, unique: unique ?? entry.unique ?? null});
        if (JSON.stringify(entry) !== before) {
            for (const other of this.entries) if (other !== entry && other.node === node) other.node = null;
            this.save();
        }
        return entry;
    }

    freeId(wanted) {
        let id = wanted;
        for (let i = 2; this.entries.some((item) => item.id === id); i++) id = `${wanted}-${i}`;
        return id;
    }

    /** A name that is allowed, short enough and not used by another device. */
    freeName(wanted, entry, end = "") {
        const fit = (suffix) => cut(clean(wanted) || "device", MAX_BYTES - Buffer.byteLength(suffix)) + suffix;
        let name = fit(end);
        for (let i = 2; RESERVED.has(name) || this.taken(name, entry); i++) name = fit(`${end} ${i}`);
        return name;
    }

    taken(name, entry) {
        return this.entries.some((item) => item !== entry && item.node !== null && item.name === name);
    }

    rename(entry, name) {
        checkName(name);
        if (this.taken(name, entry)) throw new Error("This name is taken");
        // A device that is gone gives its name to its replacement.
        for (const item of this.entries) if (item !== entry && item.name === name) delete item.name;
        entry.name = name;
        this.save();
    }

    /** The device left. It gets its name back when it returns, unless another device took it. */
    release(entry) {
        entry.node = null;
        this.save();
    }

    byName(name) {
        return this.entries.find((item) => item.node !== null && (item.name === name || item.id === name));
    }
}
