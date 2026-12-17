// Use actual device frames because the merged MQTT state can repeat old watts.
const pcSocketAddress = '0x540f57fffe1667a2';

module.exports = class PcSocketObservation {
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

    observe({device, endpoint, type, cluster, data}) {
        if (device.zh.ieeeAddr !== pcSocketAddress || endpoint.ID !== 1 || !data
            || (type !== 'readResponse' && type !== 'attributeReport')) return;
        const observedAt = Date.now();
        let report;
        if (cluster === 'genOnOff' && (data.onOff === 0 || data.onOff === 1)) {
            report = {observedAt, state: data.onOff === 1 ? 'ON' : 'OFF'};
        } else if (cluster === 'haElectricalMeasurement' && Number.isFinite(data.activePower)
                   && data.activePower >= 0 && data.activePower < 32768) {
            const multiplier = endpoint.getClusterAttributeValue(cluster, 'acPowerMultiplier') ?? 1;
            const divisor = endpoint.getClusterAttributeValue(cluster, 'acPowerDivisor') ?? 1;
            if (!Number.isFinite(multiplier) || !Number.isFinite(divisor) || multiplier <= 0 || divisor <= 0) return;
            report = {observedAt, watts: data.activePower * multiplier / divisor};
        }
        if (report) {
            this.mqtt.publish('pc-observation', JSON.stringify(report), {clientOptions: {retain: false}})
                .catch((error) => this.logger.warning(`PC socket observation: ${error.message}`));
        }
    }
};
