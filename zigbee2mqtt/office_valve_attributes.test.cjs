const { test } = require("node:test");
const assert = require("node:assert/strict");
const OfficeValveAttributes = require("./office_valve_attributes.js");

test("dates current, occupied and local temperature independently", (t) => {
    const readings = new Map();
    let receive;
    const bus = {
        onDeviceMessage(owner, callback) { receive = callback; },
        removeListeners() { receive = null; },
    };
    const mqtt = { async publish(topic, payload, options) {
        assert.equal(options.clientOptions.retain, true);
        readings.set(topic.replace("valve-diagnostics/office/", ""), JSON.parse(payload));
    } };
    const pilot = new OfficeValveAttributes(null, mqtt, null, null, bus, null, console);
    t.after(() => pilot.stop());
    const event = {
        device: { name: "office heat", zh: { modelID: "SPZB0001" } },
        type: "attributeReport",
        cluster: "hvacThermostat",
        endpoint: { ID: 1 },
    };
    const clock = t.mock.method(Date, "now", () => 1_000);
    pilot.start();
    receive({ ...event, data: { occupiedHeatingSetpoint: 1600, 16387: 2200 } });
    clock.mock.mockImplementation(() => 2_000);
    receive({ ...event, data: { localTemp: 2175, pIHeatingDemand: 25 } });
    receive({ ...event, cluster: "genPowerCfg", data: { 16387: 2000 } });
    receive({ ...event, data: { occupiedHeatingSetpoint: -32768 } });
    assert.deepEqual(readings.get("occupied_heating_setpoint"), {
        valueC: 16, observedAtMs: 1_000, kind: "attributeReport", reportObservedAtMs: 1_000,
    });
    assert.deepEqual(readings.get("local_temperature"), {
        valueC: 21.75, observedAtMs: 2_000, kind: "attributeReport", reportObservedAtMs: 2_000,
    });
    clock.mock.mockImplementation(() => 3_000);
    receive({ ...event, type: "readResponse", data: { currentHeatingSetpoint: 2210, 16387: 2300 } });
    assert.deepEqual(readings.get("current_heating_setpoint"), {
        valueC: 22.1, observedAtMs: 3_000, kind: "readResponse", reportObservedAtMs: 1_000,
    });
    assert.deepEqual(readings.get("heating_demand"), {
        valuePct: 10, observedAtMs: 2_000, kind: "attributeReport",
    });
    const kitchen = { name: "kitchen heat", zh: { modelID: "SPZB0001" } };
    receive({ ...event, device: kitchen, data: { pIHeatingDemand: 0, localTemp: 1900 } });
    receive({ ...event, data: { pIHeatingDemand: 256 } });
    receive({ ...event, type: "readResponse", data: { pIHeatingDemand: 90 } });
    assert.equal(readings.get("heating_demand").valuePct, 10);
    receive({ ...event, data: { pIHeatingDemand: 255 } });
    assert.equal(readings.get("heating_demand").valuePct, 100);
    assert.equal(readings.get("valve-diagnostics/kitchen/heating_demand").valuePct, 0);
    for (const [name, room] of [
        ["bedroom heat", "bedroom"], ["kitchen heat", "kitchen"],
        ["bathroom heat", "bathroom"], ["office heat", "office"],
    ]) {
        const device = { name, zh: { modelID: "SPZB0001" } };
        const prefix = room === "office" ? "" : `valve-diagnostics/${room}/`;
        assert.equal(readings.get(`${prefix}recovery/observer`).startedAtMs, 1_000);
        const previousReport = readings.get(`${prefix}recovery/report`);
        receive({ ...event, device, type: "readResponse", data: { currentHeatingSetpoint: 1800 } });
        assert.equal(readings.get(`${prefix}current_heating_setpoint`).valueC, 18);
        assert.equal(readings.get(`${prefix}recovery/frame`).observedAtMs, 3_000);
        assert.equal(readings.get(`${prefix}recovery/report`), previousReport);
        receive({ ...event, device, data: { pIHeatingDemand: 0 } });
        assert.equal(readings.get(`${prefix}recovery/report`).observedAtMs, 3_000);
        receive({ ...event, device, data: { currentHeatingSetpoint: 1850 } });
        assert.deepEqual(readings.get(`${prefix}current_heating_setpoint`), {
            valueC: 18.5, observedAtMs: 3_000, kind: "attributeReport", reportObservedAtMs: 3_000,
        });
    }
    // The Shelly valve reports demand directly in percent and has no separate display target.
    const shelly = { name: "living trv", zh: { modelID: "BLU TRV" } };
    receive({ ...event, device: shelly, data: { occupiedHeatingSetpoint: 2100, pIHeatingDemand: 30 } });
    assert.equal(readings.get("valve-diagnostics/livingroom/occupied_heating_setpoint").valueC, 21);
    assert.equal(readings.get("valve-diagnostics/livingroom/heating_demand").valuePct, 30);
    receive({ ...event, device: shelly, data: { pIHeatingDemand: 101 } });
    assert.equal(readings.get("valve-diagnostics/livingroom/heating_demand").valuePct, 30);
    assert.equal(readings.has("valve-diagnostics/livingroom/observer"), false);
    pilot.stop();
    assert.equal(receive, null);
});
