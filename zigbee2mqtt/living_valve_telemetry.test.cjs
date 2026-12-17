const { test } = require("node:test");
const assert = require("node:assert/strict");
const LivingValveTelemetry = require("./living_valve_telemetry.js");

test("records genuine thermostat reports separately from reads and other frames", (t) => {
    const output = [];
    let receive;
    const eventBus = {
        onDeviceMessage(owner, callback) {
            assert.equal(owner, extension);
            receive = callback;
        },
        removeListeners(owner) {
            assert.equal(owner, extension);
            receive = null;
        },
    };
    const mqtt = { async publish(topic, payload, options) {
        output.push({ topic, ...JSON.parse(payload), retain: options.clientOptions?.retain });
    } };
    // Zigbee2MQTT 2.x constructor arguments.
    const extension = new LivingValveTelemetry(null, mqtt, null, null, eventBus, null, null, null, {}, console);
    extension.start();
    t.after(() => extension.stop());
    const event = {
        device: { name: "living heat", zh: { modelID: "SPZB0001" } },
        type: "attributeReport",
        cluster: "hvacThermostat",
        endpoint: { ID: 1 },
        data: { localTemp: 2110 },
    };
    receive({ ...event, device: { ...event.device, name: "bedroom heat" } });
    receive({ ...event, type: "readResponse" });
    receive({ ...event, cluster: "genPowerCfg", data: { batteryPercentageRemaining: 150 } });
    receive(event);
    receive(event);
    assert.deepEqual(output.map(({topic}) => topic.split("/").at(-1)),
        ["observer", "frame", "frame", "frame", "report", "frame", "report"]);
    assert.deepEqual(output[4].attributes, ["localTemp"]);
    assert.equal(output[4].count, 1);
    assert.equal(output[4].maxGapMs, null);
    assert.equal(output[6].count, 2);
    assert.ok(output[6].maxGapMs >= 0);
    assert.ok(output.every(({retain, startedAt}) => retain && startedAt === output[0].startedAt));
});
