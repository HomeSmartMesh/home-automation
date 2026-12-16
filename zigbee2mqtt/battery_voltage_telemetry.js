// Publish only voltage carried by a spontaneous frame. Device state may contain cached values.
module.exports = class BatteryVoltageTelemetry {
    constructor(zigbee, mqtt, state, publishEntityState, eventBus, enableDisableExtension, restartCallback, addExtension, settings, logger) {
        this.mqtt = mqtt;
        this.eventBus = eventBus;
        this.logger = logger;
    }

    start() {
        this.eventBus.onDeviceMessage(this, (event) => this.observe(event));
    }

    stop() {
        this.eventBus.removeListeners(this);
    }

    observe({ device, type, cluster, data }) {
        if (type !== "attributeReport" || device.zh.type !== "EndDevice" || !data) return;
        const id = device.zh.ieeeAddr;
        if (!/^0x[0-9a-f]{16}$/i.test(id)) return;
        let voltage;
        if (cluster === "genPowerCfg") {
            voltage = typeof data.batteryVoltage === "number" ? data.batteryVoltage * 100 : undefined;
        } else if (cluster === "genBasic" && /^lumi\./i.test(device.zh.modelID ?? "")) {
            voltage = data[65281]?.[1];
        }
        if (!Number.isInteger(voltage) || voltage < 1000 || voltage > 20000) return;
        const topic = `battery-observation/${id.toLowerCase()}`;
        this.mqtt.publish(topic, JSON.stringify({ voltage, observedAt: Date.now() }), { clientOptions: { retain: false } })
            .catch((error) => this.logger.warning(`Battery voltage telemetry: ${error.message}`));
    }
};
