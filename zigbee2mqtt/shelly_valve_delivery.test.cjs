const { test } = require("node:test");
const assert = require("node:assert/strict");
const ShellyValveDelivery = require("./shelly_valve_delivery.js");

function setup(t, model = "SBTR-001AEU") {
    t.mock.timers.enable({ apis: ["setInterval", "Date"] });
    const sent = [], reads = [], warnings = [], blinks = [];
    const valve = { awake: true };
    let receive, report;
    const meta = {};
    const records = meta.shelly_trv_heating_setpoints_v4 = {};
    const device = { ieeeAddr: "0x1", definition: { model }, zh: { meta, getEndpoint: () => ({
        command: async (...args) => { blinks.push(args); if (!valve.awake) throw new Error("Data confirm error"); },
        read: async (...args) => { reads.push(args); if (!valve.awake) throw new Error("TIMEOUT"); },
    }) } };
    const bus = {
        onMQTTMessage(owner, callback) { receive = callback; },
        onDeviceMessage(owner, callback) { report = callback; },
        // As in Zigbee2MQTT, the extension also hears the messages it emits.
        emitMQTTMessage(event) { sent.push([event.topic, JSON.parse(event.message)]); receive(event); },
        removeListeners() { receive = null; },
    };
    const zigbee = { resolveEntity: (name) => name === "living trv" ? device : undefined };
    const extension = new ShellyValveDelivery(zigbee, null, null, null, bus, null, null, null,
        { get: () => ({ mqtt: { base_topic: "lzig" } }) }, { warning: (text) => warnings.push(text) });
    extension.start();
    t.after(() => extension.stop());
    return { extension, sent, reads, warnings, records, blinks, valve, tick: (ms = 3_000) => t.mock.timers.tick(ms),
             get: (body) => receive({ topic: "lzig/living trv/get", message: JSON.stringify(body) }),
             report: (data) => report({ device, type: "readResponse", cluster: "hvacThermostat", data }),
             set: (body, name = "living trv") => receive({ topic: `lzig/${name}/set`, message: JSON.stringify(body) }) };
}

test("resends a failed write, reads back a sent one and stops once confirmed", async (t) => {
    const { extension, sent, reads, records, tick, set } = setup(t);
    set({ system_mode: "off" });
    records.system_mode = { status: "pending", deliveryStatus: "pending" };
    tick();
    assert.deepEqual(sent, []);
    records.system_mode.deliveryStatus = "failed";
    tick();
    assert.deepEqual(sent.pop(), ["lzig/living trv/set", { system_mode: "off" }]);
    records.system_mode = { status: "sent", deliveryStatus: "sent" };
    tick();
    assert.deepEqual(reads.pop(), ["hvacThermostat", ["systemMode"], { timeout: 3_000, sendPolicy: "immediate" }]);
    records.system_mode.status = "confirmed";
    tick();
    await settle();
    tick(9_000);
    assert.deepEqual([...sent, ...reads], []);
    assert.equal(extension.timer, undefined);
});

const settle = () => new Promise(setImmediate);

test("blinks for 5 seconds once each mode change is confirmed, not for a target", async (t) => {
    const { extension, blinks, records, tick, set } = setup(t);
    for (const mode of ["off", "heat"]) {
        blinks.length = 0;
        set({ system_mode: mode });
        records.system_mode = { status: "sent", deliveryStatus: "sent" };
        tick();
        assert.deepEqual(blinks, []);
        records.system_mode.status = "confirmed";
        tick();
        assert.deepEqual(blinks, [["genIdentify", "identify", { identifytime: 5 }]]);
        await settle();
        tick(9_000);
        assert.equal(blinks.length, 1);
        assert.equal(extension.timer, undefined);
    }
    set({ occupied_heating_setpoint: 20 });
    records.occupied_heating_setpoint = { status: "confirmed" };
    tick(9_000);
    assert.equal(blinks.length, 1);
});

test("repeats a blink while the valve sleeps, then drops it", async (t) => {
    const { extension, blinks, valve, records, tick, set } = setup(t);
    valve.awake = false;
    set({ system_mode: "off" });
    records.system_mode = { status: "confirmed" };
    tick();
    tick();
    assert.equal(blinks.length, 1, "one attempt at a time");
    for (let i = 0; i < 20; i++) { await settle(); tick(); }
    assert.ok(blinks.length > 5 && blinks.length <= 10);
    assert.equal(extension.waiting.size, 0);
    assert.equal(extension.timer, undefined);
});

test("a newer mode command cancels a blink still waiting", async (t) => {
    const { extension, blinks, valve, records, tick, set } = setup(t);
    valve.awake = false;
    set({ system_mode: "off" });
    records.system_mode = { status: "confirmed" };
    tick();
    await settle();
    set({ system_mode: "heat" });
    records.system_mode = { status: "pending", deliveryStatus: "pending" };
    tick();
    assert.equal(blinks.length, 1);
    assert.deepEqual([...extension.waiting.keys()], ["0x1/system_mode"]);
});

test("a window closing again replaces the waiting off command", (t) => {
    const { sent, records, tick, set } = setup(t);
    records.system_mode = { status: "pending", deliveryStatus: "failed" };
    set({ system_mode: "off" });
    set({ system_mode: "heat" });
    tick();
    assert.deepEqual(sent, [["lzig/living trv/set", { system_mode: "heat" }]]);
});

test("gives up with a warning and does not extend its own deadline", (t) => {
    const { extension, sent, warnings, records, tick, set } = setup(t);
    records.occupied_heating_setpoint = { status: "pending", deliveryStatus: "failed" };
    set({ occupied_heating_setpoint: 21 });
    for (let i = 0; i < 45; i++) tick();
    assert.equal(sent.length, 39);
    assert.equal(warnings.length, 1);
    assert.equal(extension.waiting.size, 0);
});

test("repeats a read quietly until the valve answers it", async (t) => {
    const { extension, sent, reads, warnings, valve, tick, get, report } = setup(t);
    valve.awake = false;
    get({ occupied_heating_setpoint: "" });
    tick();
    await settle();
    report({ localTemp: 2000 });
    tick();
    await settle();
    assert.deepEqual(reads, Array(2).fill(["hvacThermostat", ["occupiedHeatingSetpoint"], { timeout: 3_000, sendPolicy: "immediate" }]));
    report({ occupiedHeatingSetpoint: 2100 });
    tick(9_000);
    assert.equal(reads.length, 2);
    assert.deepEqual([...sent, ...warnings], []);
    assert.equal(extension.timer, undefined);
});

test("warns once when a read is never answered", async (t) => {
    const { extension, reads, warnings, valve, tick, get } = setup(t);
    valve.awake = false;
    get({ system_mode: "" });
    for (let i = 0; i < 45; i++) { tick(); await settle(); }
    assert.equal(reads.length, 39);
    assert.equal(warnings.length, 1);
    assert.equal(extension.waiting.size, 0);
});

test("ignores other devices and other messages", (t) => {
    const other = setup(t, "SPZB0001");
    other.set({ system_mode: "off" });
    other.set({ system_mode: "off" }, "unknown");
    assert.equal(other.extension.waiting.size, 0);
});
