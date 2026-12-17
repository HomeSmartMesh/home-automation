const { test } = require("node:test");
const assert = require("node:assert/strict");
const TelemetryObserver = require("./telemetry_observer.js");

test("exports a raw zero current that the plug converter holds back", (t) => {
    const output = [];
    let receive;
    const eventBus = {
        onPublishEntityState() {},
        onDeviceMessage(owner, callback) {
            receive = callback;
        },
        removeListeners() {},
    };
    const mqtt = { async publish(topic, payload) {
        output.push({ topic, ...JSON.parse(payload) });
    } };
    const observer = new TelemetryObserver(null, mqtt, null, null, eventBus, null, console);
    observer.start();
    t.after(() => observer.stop());
    const plug = { ieeeAddr: "0xa4c138cbd86e46eb", name: "entrance socket", definition: { model: "TS011F_plug_1" },
        zh: { modelID: "TS011F" } };
    const event = { device: plug, type: "attributeReport", cluster: "haElectricalMeasurement", endpoint: { ID: 1 },
        data: { activePower: 0, rmsCurrent: 0, rmsVoltage: 232 } };
    receive(event);
    receive({ ...event, type: "readResponse", data: { rmsCurrent: 0 } });
    receive({ ...event, data: { rmsCurrent: 120 } });
    receive({ ...event, data: { rmsVoltage: 231 } });
    receive({ ...event, cluster: "seMetering", data: { rmsCurrent: 0 } });
    receive({ ...event, type: "configureReporting" });
    const observations = output.filter(({ topic }) => topic === "telemetry/observation");
    assert.deepEqual(observations.map(({ fields, source }) => [fields, source]),
        [[{ current: 0 }, "attributeReport"], [{ current: 0 }, "readResponse"]]);
    assert.equal(observations[0].ieee, plug.ieeeAddr);
    assert.equal(observations[0].model, "TS011F_plug_1");
});
