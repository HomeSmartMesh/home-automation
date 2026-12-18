const { test } = require("node:test");
const assert = require("node:assert/strict");
const ShellyValveDelivery = require("./shelly_valve_delivery.js");

function setup(t, model = "SBTR-001AEU") {
    t.mock.timers.enable({ apis: ["setInterval", "Date"] });
    const sent = [], warnings = [];
    let receive, report;
    const meta = {};
    const records = meta.shelly_trv_heating_setpoints_v4 = {};
    const device = { ieeeAddr: "0x1", definition: { model }, zh: { meta } };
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
    return { extension, sent, warnings, records, tick: (ms = 3_000) => t.mock.timers.tick(ms),
             get: (body) => receive({ topic: "lzig/living trv/get", message: JSON.stringify(body) }),
             report: (data) => report({ device, type: "readResponse", cluster: "hvacThermostat", data }),
             set: (body, name = "living trv") => receive({ topic: `lzig/${name}/set`, message: JSON.stringify(body) }) };
}

test("resends a failed write, reads back a sent one and stops once confirmed", (t) => {
    const { extension, sent, records, tick, set } = setup(t);
    set({ system_mode: "off" });
    records.system_mode = { status: "pending", deliveryStatus: "pending" };
    tick();
    assert.deepEqual(sent, []);
    records.system_mode.deliveryStatus = "failed";
    tick();
    assert.deepEqual(sent.pop(), ["lzig/living trv/set", { system_mode: "off" }]);
    records.system_mode = { status: "sent", deliveryStatus: "sent" };
    tick();
    assert.deepEqual(sent.pop(), ["lzig/living trv/get", { system_mode: "" }]);
    records.system_mode.status = "confirmed";
    tick(9_000);
    assert.deepEqual(sent, []);
    assert.equal(extension.timer, undefined);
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

test("repeats a read until the valve answers it", (t) => {
    const { extension, sent, tick, get, report } = setup(t);
    get({ occupied_heating_setpoint: "" });
    tick();
    report({ localTemp: 2000 });
    tick();
    assert.deepEqual(sent, Array(2).fill(["lzig/living trv/get", { occupied_heating_setpoint: "" }]));
    report({ occupiedHeatingSetpoint: 2100 });
    tick(9_000);
    assert.equal(sent.length, 2);
    assert.equal(extension.timer, undefined);
});

test("ignores other devices and other messages", (t) => {
    const other = setup(t, "SPZB0001");
    other.set({ system_mode: "off" });
    other.set({ system_mode: "off" }, "unknown");
    assert.equal(other.extension.waiting.size, 0);
});
