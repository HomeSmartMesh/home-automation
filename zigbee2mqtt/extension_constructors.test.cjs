const { test } = require("node:test");
const assert = require("node:assert/strict");
const TelemetryObserver = require("./telemetry_observer.js");
const PcSocketObservation = require("./pc_socket_observation.js");

// Zigbee2MQTT 2.x constructs external extensions with these arguments, in this order.
function construct(Extension, mqtt, logger) {
    const eventBus = { onPublishEntityState() {}, onDeviceMessage() {}, removeListeners() {} };
    const restartCallback = () => assert.fail("restart callback used as logger");
    return new Extension(null, mqtt, null, null, eventBus, () => {}, restartCallback, () => {}, {}, logger);
}

for (const Extension of [TelemetryObserver, PcSocketObservation]) {
    test(`${Extension.name} keeps the Zigbee2MQTT logger and MQTT client`, () => {
        const logger = { warning() {} };
        const mqtt = { publish: () => Promise.reject(new Error("broker down")) };
        const extension = construct(Extension, mqtt, logger);
        assert.equal(extension.logger, logger);
        assert.equal(extension.mqtt, mqtt);
    });
}

test("TelemetryObserver reports a publish failure through the logger", async () => {
    const warnings = [];
    const logger = { warning: (message) => warnings.push(message) };
    const mqtt = { publish: () => Promise.reject(new Error("broker down")) };
    const observer = construct(TelemetryObserver, mqtt, logger);
    observer.publish("observation", {});
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(warnings, ["Telemetry observer: broker down"]);
});
