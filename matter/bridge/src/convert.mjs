// Matter clusters to Zigbee2MQTT field names. No I/O, so every rule can be tested alone.

const CONTACT = 21, FREEZE = 65, LEAK = 67, RAIN = 68;
const BOOLEAN_FIELDS = {[CONTACT]: "contact", [FREEZE]: "freeze", [LEAK]: "water_leak", [RAIN]: "rain"};
const SYSTEM_MODES = {0: "off", 1: "auto", 3: "cool", 4: "heat"};
const PRESSES = [null, "single", "double", "triple", "quadruple"];

const number = (value) => typeof value === "number" || typeof value === "bigint" ? Number(value) : undefined;
// The rounding only removes binary noise such as 21.490000000000002.
const scaled = (factor, digits = 2) => (value) => {
    const raw = number(value);
    return raw === undefined ? undefined : Number((raw * factor).toFixed(digits));
};
const flag = (value) => typeof value === "boolean" ? value : undefined;

// Concentration units of the Matter specification, converted to the unit our services store.
const concentration = (factors) => (value, attributes, prefix) => {
    const factor = factors[attributes[`${prefix}/8`]], raw = number(value);
    return factor === undefined || raw === undefined ? undefined : Number((raw * factor).toFixed(2));
};

// "cluster/attribute": [field, conversion]. An undefined result means that there is no reading.
const ATTRIBUTES = {
    "1026/0": ["temperature", scaled(0.01)],
    "1029/0": ["humidity", scaled(0.01)],
    "1027/0": ["pressure", scaled(1)],
    "1024/0": ["illuminance_lux", (value) => {
        const raw = number(value);
        return raw === undefined ? undefined : raw === 0 ? 0 : Math.round(10 ** ((raw - 1) / 10000));
    }],
    "1030/0": ["occupancy", (value) => {
        // The bitmap arrives as a number or as named bits, depending on the server.
        if (value && typeof value === "object") return Boolean(value.occupied);
        const raw = number(value);
        return raw === undefined ? undefined : (raw & 1) === 1;
    }],
    "1037/0": ["co2", concentration({0: 1, 1: 0.001})],
    "1066/0": ["pm25", concentration({3: 1000, 4: 1})],
    "47/12": ["battery", scaled(0.5, 1)],
    "47/11": ["voltage", scaled(1)],
    "6/0": ["state", (value) => typeof value === "boolean" ? (value ? "ON" : "OFF") : undefined],
    "144/8": ["power", scaled(0.001, 3)],
    "144/4": ["voltage", scaled(0.001, 3)],
    "144/5": ["current", scaled(0.001, 3)],
    "145/1": ["energy", (value) => scaled(0.000001, 6)(value?.[0] ?? value?.["0"] ?? value?.energy)],
    "513/0": ["local_temperature", scaled(0.01)],
    "513/8": ["pi_heating_demand", scaled(1)],
    "513/18": ["occupied_heating_setpoint", scaled(0.01)],
    "513/28": ["system_mode", (value) => SYSTEM_MODES[value]],
};

export function deviceTypes(attributes, endpoint) {
    const list = attributes[`${endpoint}/29/0`];
    return Array.isArray(list) ? list.map((item) => Number(item?.["0"] ?? item?.deviceType)) : [];
}

function plainField(attributes, key) {
    const [endpoint, cluster, attribute] = key.split("/");
    if (cluster === "69" && attribute === "0") {
        const type = deviceTypes(attributes, endpoint).find((item) => BOOLEAN_FIELDS[item]);
        return type === undefined ? undefined : [BOOLEAN_FIELDS[type], flag];
    }
    return ATTRIBUTES[`${cluster}/${attribute}`];
}

/** The mapped attributes of a node: "endpoint/cluster/attribute" to field name. */
export function fieldMap(attributes) {
    const found = Object.keys(attributes).map((key) => [key, plainField(attributes, key)?.[0]]).filter(([, name]) => name);
    const count = {};
    for (const [, name] of found) count[name] = (count[name] ?? 0) + 1;
    // Two endpoints with the same field, such as a double socket, are told apart by the endpoint number.
    return new Map(found.map(([key, name]) => [key, count[name] > 1 ? `${name}_${key.split("/")[0]}` : name]));
}

export function convert(attributes, key) {
    const conversion = plainField(attributes, key)?.[1];
    return conversion?.(attributes[key], attributes, key.split("/").slice(0, 2).join("/"));
}

/** Every field of a node that has a reading. */
export function readFields(attributes) {
    const fields = {};
    for (const [key, name] of fieldMap(attributes)) {
        const value = convert(attributes, key);
        if (value !== undefined) fields[name] = value;
    }
    return fields;
}

// Clusters every device has for its own operation: descriptor, groups, access, network, diagnostics and the like.
const UTILITY = new Set([3, 4, 5, 29, 30, 31, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 60, 62, 63,
    64, 65, 70, 98, 101]);

/** Clusters of a node that this bridge does not translate, so that an unknown device shows what is missing. */
export function unmappedClusters(attributes) {
    const mapped = new Set([59, ...[...fieldMap(attributes).keys()].map((key) => Number(key.split("/")[1]))]);
    const all = new Set(Object.keys(attributes).map((key) => Number(key.split("/")[1])));
    return [...all].filter((cluster) => !mapped.has(cluster) && !UTILITY.has(cluster)).sort((a, b) => a - b);
}

/** The cells a device says it uses, if it does. */
export function batteryCells(attributes) {
    const prefix = Object.keys(attributes).find((key) => key.endsWith("/47/12"))?.slice(0, -2);
    if (!prefix) return null;
    return {cell: attributes[`${prefix}19`] || null, cell_count: attributes[`${prefix}25`] ?? null};
}

/** A change event of a contact, leak or similar sensor. It survives when the value flips back at once. */
export function booleanEvent(attributes, event) {
    if (Number(event.cluster_id) !== 69 || Number(event.event_id) !== 0) return undefined;
    const name = fieldMap(attributes).get(`${event.endpoint_id}/69/0`);
    const value = flag(event.data?.stateValue ?? event.data?.["0"]);
    return name && value !== undefined ? {[name]: value} : undefined;
}

/** A finished gesture of a button. Intermediate events give undefined. */
export function buttonAction(attributes, event) {
    if (Number(event.cluster_id) !== 59) return undefined;
    const features = Number(attributes[`${event.endpoint_id}/59/65532`] ?? 0);
    const release = features & 4, multi = features & 16;
    let gesture, count;
    switch (Number(event.event_id)) {
        case 1: if (!release && !multi) gesture = "single"; break;
        case 2: gesture = "hold"; break;
        case 3: if (!multi) gesture = "single"; break;
        case 4: gesture = "release"; break;
        case 6:
            count = Number(event.data?.totalNumberOfPressesCounted ?? event.data?.["1"] ?? 0);
            // Zero means that the device gave up counting.
            if (count > 0) gesture = PRESSES[count] ?? "many";
            break;
    }
    if (!gesture) return undefined;
    const buttons = Object.keys(attributes).filter((key) => key.endsWith("/59/65532")).length;
    return {action: buttons > 1 ? `${event.endpoint_id}_${gesture}` : gesture, ...(count > 0 && {action_count: count})};
}

/** A `/set` message to Matter commands and attribute writes. Throws on anything it does not know. */
export function toCommands(attributes, message) {
    if (!message || typeof message !== "object" || Array.isArray(message)) throw new Error("Expected a JSON object");
    const keys = new Map([...fieldMap(attributes)].map(([key, name]) => [name, key]));
    return Object.entries(message).map(([name, value]) => {
        const key = keys.get(name);
        if (!key) throw new Error(`Unknown field ${name}`);
        const [endpoint, cluster] = key.split("/").map(Number);
        if (cluster === 6) {
            const command = {ON: "on", OFF: "off", TOGGLE: "toggle"}[String(value).toUpperCase()];
            if (!command) throw new Error(`${name} takes ON, OFF or TOGGLE`);
            return {kind: "command", endpoint, cluster, command};
        }
        if (key.endsWith("/513/18")) {
            const low = attributes[`${endpoint}/513/21`] ?? 500, high = attributes[`${endpoint}/513/22`] ?? 3000;
            const raw = typeof value === "number" ? Math.round(value * 100) : NaN;
            if (!(raw >= low && raw <= high)) throw new Error(`${name} takes ${low / 100} to ${high / 100}`);
            return {kind: "write", path: key, value: raw};
        }
        if (key.endsWith("/513/28")) {
            const mode = Object.keys(SYSTEM_MODES).find((item) => SYSTEM_MODES[item] === value);
            if (mode === undefined) throw new Error(`${name} takes ${Object.values(SYSTEM_MODES).join(", ")}`);
            return {kind: "write", path: key, value: Number(mode)};
        }
        throw new Error(`${name} cannot be set`);
    });
}
