// Export fresh Zigbee observations, before merged MQTT cache fields are added.
module.exports = class TelemetryObserver {
    constructor(zigbee, mqtt, state, publishEntityState, eventBus, settings, logger) {
        this.mqtt = mqtt;
        this.eventBus = eventBus;
        this.logger = logger;
    }

    start() {
        this.eventBus.onPublishEntityState(this, (event) => this.converted(event));
        this.eventBus.onDeviceMessage(this, (event) => {
            this.thermostat(event);
            this.zeroCurrent(event);
        });
        const heartbeat = () => this.publish("observer", {version: 1, observedAtMs: Date.now()}, true);
        heartbeat();
        this.timer = setInterval(heartbeat, 60_000);
    }

    stop() {
        clearInterval(this.timer);
        this.eventBus.removeListeners(this);
    }

    publish(topic, payload, retain = false) {
        this.mqtt.publish(`telemetry/${topic}`, JSON.stringify(payload), {clientOptions: {retain}})
            .catch((error) => this.logger.warning(`Telemetry observer: ${error.message}`));
    }

    observation(device, fields, source) {
        if (Object.keys(fields).length) {
            this.publish("observation", {
                ieee: device.ieeeAddr, name: device.name, model: device.definition?.model,
                observedAtMs: Date.now(), fields, source,
            });
        }
    }

    converted({entity, payload, stateChangeReason}) {
        if (!entity.isDevice() || ![undefined, "publishDebounce", "publishThrottle"].includes(stateChangeReason)) return;
        const fields = {};
        for (const key of ["power", "energy", "total_energy", "current", "voltage", "state", "contact", "action",
            "battery", "temperature", "humidity", "pressure", "illuminance", "device_temperature"]) {
            if (Object.hasOwn(payload, key)) fields[key] = payload[key];
        }
        this.observation(entity, fields, "device_payload");
    }

    thermostat({device, type, cluster, endpoint, data}) {
        if (device.zh.modelID !== "SPZB0001" || endpoint?.ID !== 1 || cluster !== "hvacThermostat" ||
            !["attributeReport", "readResponse"].includes(type)) return;
        const fields = {};
        const copy = (key, value, min, max, scale = 1) => {
            if (Number.isInteger(value) && value >= min && value <= max) fields[key] = value / scale;
        };
        copy("current_heating_setpoint", data.currentHeatingSetpoint ?? data[0x4003], 500, 3000, 100);
        copy("local_temperature", data.localTemp, -5000, 10000, 100);
        copy("pi_heating_demand", data.pIHeatingDemand, 0, 255);
        if ("pi_heating_demand" in fields) fields.pi_heating_demand = Math.round(fields.pi_heating_demand * 100 / 255);
        copy("trv_mode", data.trvMode ?? data[0x4000], 1, 2);
        copy("valve_position", data.valvePosition ?? data[0x4001], 0, 255);
        copy("error_status", data.errorStatus ?? data[0x4002], 0, 255);
        const flags = data.hostFlags ?? data[0x4008];
        if (Number.isInteger(flags)) fields.window_override = (flags & 0x30) !== 0;
        this.observation(device, fields, type);
    }

    // The Tuya plug converter holds a zero reading for 2 x the minimum report interval + 1 s and restarts that
    // hold on every new report. With the 600 s rmsCurrent minimum, a steady zero current is never published.
    // A raw zero needs no divisor, so export it from the device message.
    zeroCurrent({device, type, cluster, data}) {
        if (cluster !== "haElectricalMeasurement" || !["attributeReport", "readResponse"].includes(type)) return;
        if (data?.rmsCurrent === 0) this.observation(device, {current: 0}, type);
    }
};
