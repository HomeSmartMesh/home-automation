import assert from "node:assert/strict";
import {mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {beforeEach, test} from "node:test";
import {Bridge} from "../src/bridge.mjs";
import {Registry} from "../src/registry.mjs";

const START = Date.UTC(2026, 11, 29, 18);
let clock, sent, client, bridge, registry;

const attributes = (more = {}) => ({"0/40/1": "Test", "0/40/2": 0x117c, "0/40/3": "Window", "0/40/15": "S1",
    "1/29/0": [{0: 21}], "1/69/0": true, "0/47/12": 180, "2/59/65532": 30, ...more});
const node = (id, more, available = true) => ({node_id: id, available, attributes: attributes(more),
    date_commissioned: "2026-12-01T10:00:00.000000"});

function fakeClient(...nodes) {
    return {
        nodes: Object.fromEntries(nodes.map((item) => [String(item.node_id), item])), calls: [], serverInfo: {bluetooth_enabled: true},
        addEventListener(name, listener) { this.changed = listener; },
        addNodeEventListener(listener) { this.event = listener; },
        async startListening() {},
        async deviceCommand(...args) { this.calls.push(["command", ...args]); },
        async writeAttribute(id, path, value) {
            this.calls.push(["write", id, path, value]);
            await null;
            if (this.fail) throw this.fail;
            if (!this.status) this.update(String(id), path, value);
            return [{Path: {}, Status: this.status ?? 0}];
        },
        async removeNode(id) { delete this.nodes[String(id)]; this.changed({reason: "node_removed", nodeId: id}); },
        async commissionWithCode(code, networkOnly) {
            this.calls.push(["commission", code, networkOnly]);
            this.nodes["9"] = node(9, {"0/40/15": "S9", ...this.paired});
            this.changed({reason: "node_added", nodeId: 9});
            return this.nodes["9"];
        },
        update(id, key, value) {
            this.nodes[id].attributes[key] = value;
            this.changed({reason: "attribute_updated", nodeId: id, attributeKey: key});
        },
    };
}

const quiet = {error() {}, warn() {}};
const last = (topic) => sent.findLast((item) => item.topic === topic);
const observations = () => sent.filter((item) => item.topic === "matter/telemetry/observation").map((item) => item.data);

async function run(...nodes) {
    client = fakeClient(...nodes);
    bridge = new Bridge({client, registry, log: quiet, now: () => clock,
        publish: (topic, text, {retain}) => sent.push({topic, retain, data: text ? JSON.parse(text) : null})});
    await bridge.start();
}

beforeEach(async () => {
    clock = START;
    sent = [];
    registry = new Registry();
    await run(node(1));
    registry.rename(registry.entries[0], "bedroom window");
    sent = [];
    await run(node(1));
});

const contactEvent = (number, value, timestamp, type = 1) => client.event({node_id: 1, endpoint_id: 1, cluster_id: 69,
    event_id: 0, event_number: number, timestamp, timestamp_type: type, data: {stateValue: value}});
const press = (number, timestamp, count = 1) => client.event({node_id: 1, endpoint_id: 2, cluster_id: 59, event_id: 6,
    event_number: number, timestamp, timestamp_type: 1, data: {totalNumberOfPressesCounted: count}});

test("the start publishes a retained state with an old time and no observation", () => {
    const state = last("matter/bedroom window");
    assert.equal(state.retain, true);
    assert.deepEqual(state.data, {contact: true, battery: 90, last_seen: "2026-12-01T10:00:00.000Z"});
    assert.deepEqual(observations(), []);
    assert.deepEqual(last("matter/bedroom window/availability"), {topic: "matter/bedroom window/availability", retain: true, data: {state: "online"}});
});

test("a report gives one observation and a new state", () => {
    client.update(1, "1/69/0", false);
    contactEvent(1, false, START);
    assert.equal(observations().length, 1);
    assert.deepEqual(observations()[0], {id: "matter-117c-S1", name: "bedroom window", model: "Window",
        observedAtMs: START, fields: {contact: false}, source: "attributeReport"});
    assert.deepEqual(last("matter/bedroom window").data, {contact: false, battery: 90, last_seen: "2026-12-29T18:00:00.000Z"});
});

test("a fast open and close is observed although the state did not change", () => {
    contactEvent(1, false, START - 100);
    contactEvent(2, true, START - 50);
    assert.deepEqual(observations().map((item) => [item.fields.contact, item.observedAtMs]), [[false, START - 100], [true, START - 50]]);
    assert.equal(last("matter/bedroom window").data.contact, true);
});

test("late events never replace the current state", () => {
    client.update(1, "1/69/0", false);
    contactEvent(1, true, START - 1_800_000);
    assert.equal(last("matter/bedroom window").data.contact, false);
});

test("a repeated event number is ignored", () => {
    press(5, START);
    press(5, START);
    assert.equal(observations().length, 1);
});

test("a press is published once, unretained, and not when it is late", () => {
    press(1, START, 2);
    const state = last("matter/bedroom window");
    assert.equal(state.retain, false);
    assert.equal(state.data.action, "double");
    sent = [];
    press(2, START - 60_000);
    assert.equal(last("matter/bedroom window"), undefined);
    assert.equal(observations().length, 1);
});

test("a time counted from the start of the device is replaced by the arrival", () => {
    contactEvent(1, false, 5000, 0);
    assert.equal(observations()[0].observedAtMs, START);
});

test("a value the device withdrew disappears", () => {
    client.update(1, "0/47/12", null);
    assert.equal("battery" in last("matter/bedroom window").data, false);
});

test("a change during a stop of the bridge is reported at the next start", async () => {
    sent = [];
    await run(node(1, {"1/69/0": false}));
    assert.deepEqual(observations().map((item) => item.fields), [{contact: false}]);
    assert.equal(last("matter/bedroom window").data.last_seen, "2026-12-29T18:00:00.000Z");
});

test("availability follows the server", () => {
    client.nodes["1"] = node(1, {}, false);
    client.changed({reason: "node_updated", nodeId: 1});
    assert.deepEqual(last("matter/bedroom window/availability").data, {state: "offline"});
    client.nodes["1"] = node(1);
    client.changed({reason: "node_updated", nodeId: 1});
    bridge.offline();
    assert.deepEqual(last("matter/bedroom window/availability").data, {state: "offline"});
    assert.deepEqual(last("matter/bridge/state").data, {state: "offline"});
});

test("a device keeps its name and id when it is commissioned again", async () => {
    await client.removeNode(1);
    assert.equal(last("matter/bedroom window").data, null);
    client.nodes["2"] = node(2);
    client.changed({reason: "node_added", nodeId: 2});
    assert.equal(last("matter/bridge/devices").data[0].friendly_name, "bedroom window");
    assert.equal(last("matter/bridge/devices").data[0].id, "matter-117c-S1");
});

test("two boards with the same serial number stay two devices", () => {
    client.nodes["2"] = node(2);
    client.changed({reason: "node_added", nodeId: 2});
    const list = last("matter/bridge/devices").data;
    assert.equal(list.length, 2);
    assert.equal(new Set(list.map((item) => item.id)).size, 2);
    assert.equal(list.find((item) => item.node_id === "1").friendly_name, "bedroom window");
});

test("the maker of a device changes nothing but its identity", async () => {
    const results = [];
    for (const [vendor, product] of [[0x117c, 1], [0xfff1, 0x8000], [0x1234, 77]]) {
        registry = new Registry();
        sent = [];
        await run(node(1, {"0/40/1": `maker ${vendor}`, "0/40/2": vendor, "0/40/3": "thing", "0/40/4": product, "0/40/15": "SERIAL01", "7/1026/0": 2000}));
        client.update(1, "1/69/0", false);
        press(3, START);
        results.push(JSON.stringify(sent).replaceAll(`matter-${vendor.toString(16).padStart(4, "0")}`, "ID").replaceAll(`maker ${vendor}`, "MAKER"));
    }
    assert.equal(results[1], results[0]);
    assert.equal(results[2], results[0]);
});

test("the registry shows cells and what is not translated", async () => {
    await run(node(1, {"0/47/19": "AAA", "0/47/25": 1, "1/257/0": 1}));
    const [device] = last("matter/bridge/devices").data;
    assert.deepEqual(device.battery, {cell: "AAA", cell_count: 1});
    assert.deepEqual(device.unmapped_clusters, [257]);
});

test("a serial number added by a firmware update keeps the id", async () => {
    registry = new Registry();
    await run(node(3, {"0/40/15": undefined, "0/40/18": "U3"}));
    const {id} = registry.entries[0];
    await run(node(3, {"0/40/15": "S3", "0/40/18": "U3"}));
    assert.equal(registry.entries.length, 1);
    assert.equal(registry.entries[0].id, id);
});

test("commands reach the device, retained ones do not", async () => {
    client.nodes["1"].attributes["4/6/0"] = false;
    await bridge.message("matter/bedroom window/set", '{"state":"ON"}', true);
    assert.deepEqual(client.calls, []);
    await bridge.message("matter/bedroom window/set", '{"state":"ON"}', false);
    assert.deepEqual(client.calls, [["command", 1, 4, 6, "on"]]);
    await bridge.message("matter/bedroom window/set", "not json", false);
    assert.equal(last("matter/bridge/event").data.type, "set_failed");
});

test("commissioning names the device and answers the transaction", async () => {
    await bridge.message("matter/bridge/request/device/commission", '{"code":"123","name":"office air","transaction":"t1"}', false);
    const answer = last("matter/bridge/response/device/commission").data;
    assert.deepEqual(answer, {status: "ok", data: {id: "matter-117c-S9", friendly_name: "office air"}, transaction: "t1"});
    assert.deepEqual(client.calls, [["commission", "123", false]]);
    assert.equal(JSON.stringify(sent).includes("123"), false);
});

test("bad requests are refused", async () => {
    const ask = async (command, data) => {
        await bridge.message(`matter/bridge/request/${command}`, JSON.stringify(data), false);
        return last(`matter/bridge/response/${command}`).data;
    };
    assert.match((await ask("device/rename", {id: "bedroom window", to: "bridge"})).error, /cannot be used/);
    assert.match((await ask("device/rename", {id: "bedroom window", to: "a/b"})).error, /cannot be used/);
    assert.match((await ask("device/remove", {id: "nobody"})).error, /Unknown device/);
    assert.match((await ask("reboot", {})).error, /Unknown request/);
});

test("a rename clears the old topics", async () => {
    await bridge.message("matter/bridge/request/device/rename", '{"id":"bedroom window","to":"office window"}', false);
    assert.equal(last("matter/bedroom window").data, null);
    assert.equal(last("matter/office window").data.contact, true);
    assert.deepEqual(last("matter/office window/availability").data, {state: "online"});
});

const LABEL = "0/40/5";
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
const labelOf = (id) => client.nodes[id].attributes[LABEL];
const writes = () => client.calls.filter(([kind, , path]) => kind === "write" && path === LABEL).map((call) => [call[1], call[3]]);
const devices = () => Object.fromEntries(last("matter/bridge/devices").data.map((item) => [item.node_id, item]));
const ask = async (command, data) => {
    await bridge.message(`matter/bridge/request/${command}`, JSON.stringify(data), false);
    return last(`matter/bridge/response/${command}`).data;
};
const named = async (...labels) => {
    registry = new Registry();
    await run(...labels.map((label, i) => node(i + 1, {"0/40/15": `SERIAL${i + 1}`, [LABEL]: label})));
    await settle();
};

test("a label set on the server's page is the name and moves the topics", async () => {
    await named("bedroom window");
    assert.equal(last("matter/bedroom window").data.contact, true);
    assert.deepEqual(writes(), []);
    sent = [];
    client.update("1", LABEL, "office window");
    assert.equal(last("matter/bedroom window").data, null);
    assert.equal(last("matter/office window").data.contact, true);
    assert.deepEqual(last("matter/office window/availability").data, {state: "online"});
    assert.deepEqual(last("matter/bridge/event").data,
        {type: "device_renamed", data: {from: "bedroom window", to: "office window", id: "matter-117c-SERIAL1"}});
    assert.equal(devices()[1].name_on_device, true);
    assert.deepEqual(observations(), []);
});

test("a rename over MQTT writes the label", async () => {
    await named("bedroom window");
    assert.equal((await ask("device/rename", {id: "bedroom window", to: "office window"})).status, "ok");
    assert.equal(labelOf(1), "office window");
    assert.equal(devices()[1].friendly_name, "office window");
    assert.equal(sent.filter((item) => item.data?.type === "device_renamed").length, 1);
});

test("a rename that the device does not take changes nothing", async () => {
    await named("bedroom window");
    client.fail = new Error("no answer");
    assert.match((await ask("device/rename", {id: "bedroom window", to: "office window"})).error, /no answer/);
    client.fail = undefined;
    client.status = 135;
    assert.match((await ask("device/rename", {id: "bedroom window", to: "office window"})).error, /status 135/);
    assert.equal(devices()[1].friendly_name, "bedroom window");
    assert.equal(last("matter/office window"), undefined);
    assert.match((await ask("device/rename", {id: "bedroom window", to: "x".repeat(33)})).error, /longer than 32/);
    assert.match((await ask("device/rename", {id: "bedroom window", to: "Window"})).error, /product name/);
});

test("a new device without a name, or with only its product name, gets one on the device", async () => {
    await named("", "Window");
    assert.deepEqual(writes(), [[1, "Window IAL1"], [2, "Window IAL2"]]);
    assert.equal(devices()[1].friendly_name, "Window IAL1");
    assert.equal(devices()[2].name_on_device, true);
});

test("two devices with the same label end with different names, also on the device", async () => {
    await named("desk light", "desk light");
    assert.deepEqual([labelOf(1), labelOf(2)], ["desk light", "desk light 2"]);
    client.update("1", LABEL, "desk light 2");
    await settle();
    assert.equal(labelOf(1), "desk light 2 2");
    const long = "a name of exactly 32 bytes, yes!";
    client.update("1", LABEL, long);
    client.update("2", LABEL, long);
    await settle();
    assert.equal(labelOf(2), "a name of exactly 32 bytes, ye 2");
});

test("characters that a topic cannot hold are replaced, also on the device", async () => {
    await named("up/down +#1", "bridge");
    assert.deepEqual([labelOf(1), labelOf(2)], ["up down 1", "bridge 2"]);
    assert.equal(last("matter/up down 1").data.contact, true);
});

test("a cleared label is filled with the last name", async () => {
    await named("desk light");
    client.update("1", LABEL, "");
    await settle();
    assert.equal(labelOf(1), "desk light");
    assert.equal(devices()[1].friendly_name, "desk light");
});

test("a device that was removed and reset gets its name back, a replacement can take it", async () => {
    await named("hallway");
    await client.removeNode(1);
    const add = async (id, serial, label) => {
        client.nodes[id] = node(id, {"0/40/15": serial, [LABEL]: label});
        client.changed({reason: "node_added", nodeId: id});
        await settle();
    };
    await add(2, "SERIAL1", "");
    assert.equal(labelOf(2), "hallway");
    await client.removeNode(2);
    await add(3, "OTHER", "hallway");
    assert.equal(labelOf(3), "hallway");
    await add(4, "SERIAL1", "");
    assert.equal(labelOf(4), "Window IAL1");
});

test("a sleeping device is named when it reports again, without a flood of writes", async () => {
    registry = new Registry();
    await run(node(1, {[LABEL]: ""}, false));
    await settle();
    assert.match((await ask("device/rename", {id: "matter-117c-S1", to: "hallway"})).error, /offline/);
    assert.deepEqual(writes(), []);
    client.fail = new Error("asleep");
    client.nodes["1"].available = true;
    client.changed({reason: "node_updated", nodeId: 1});
    await settle();
    client.update("1", "1/69/0", false);
    await settle();
    assert.equal(writes().length, 1);
    assert.equal(devices()[1].name_on_device, false);
    client.fail = undefined;
    clock += 61_000;
    client.update("1", "1/69/0", true);
    await settle();
    assert.equal(writes().length, 2);
    assert.equal(devices()[1].name_on_device, true);
});

test("a device that cannot store a label is named by the bridge", async () => {
    registry = new Registry();
    client = fakeClient();
    await run(node(1, {[LABEL]: "factory text"}));
    client.status = 136;
    assert.equal((await ask("device/rename", {id: "factory text", to: "hallway"})).status, "ok");
    client.update("1", "1/69/0", false);
    await run(node(1, {[LABEL]: "factory text"}));
    assert.equal(devices()[1].friendly_name, "hallway");
    assert.equal(devices()[1].name_on_device, false);
});

test("a label changed or a device removed while the bridge was stopped", async () => {
    await named("desk light", "desk button");
    sent = [];
    await run(node(1, {"0/40/15": "SERIAL1", [LABEL]: "shelf light"}));
    assert.equal(last("matter/desk light").data, null);
    assert.equal(last("matter/desk button").data, null);
    assert.equal(last("matter/shelf light").data.contact, true);
    assert.deepEqual(Object.keys(devices()), ["1"]);
});

test("a name given at pairing is the only one written, and a failure is told", async () => {
    client.paired = {[LABEL]: ""};
    assert.equal((await ask("device/commission", {code: "1", name: "office air"})).data.friendly_name, "office air");
    assert.deepEqual(writes(), [[9, "office air"]]);
    assert.match((await ask("device/commission", {code: "2", name: "office air"})).error, /taken/);
    await client.removeNode(9);
    client.paired = {[LABEL]: "", "0/40/15": "S10"};
    client.fail = new Error("asleep");
    const {status, data} = await ask("device/commission", {code: "3", name: "kitchen air"});
    assert.deepEqual([status, data.friendly_name, data.name_error], ["ok", "Window -S10", "asleep"]);
});

test("names survive a restart and a damaged file is not overwritten", () => {
    const folder = mkdtempSync(join(tmpdir(), "matter-bridge-")), path = join(folder, "devices.json");
    try {
        const first = new Registry(path);
        first.rename(first.resolve(1, attributes()), "hallway");
        assert.equal(new Registry(path).byName("hallway").node, "1");
        writeFileSync(path, "{");
        assert.throws(() => new Registry(path));
    } finally {
        rmSync(folder, {recursive: true});
    }
});
