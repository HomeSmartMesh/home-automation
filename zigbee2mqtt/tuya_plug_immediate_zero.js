// Publish zero power, current and voltage from our metering TS011F plugs as soon as they are reported.
//
// The stock TS011F_plug_1 converter holds a zero reading for 2 x the saved minimum report interval + 1 s and
// restarts the hold on every new report. With our 600 s rmsCurrent minimum a steady zero current was never
// published, and zero power arrived about 61 s late. The stock converter also writes power 0 while the relay
// is OFF, even if the plug did not report power.
//
// This definition is the stock TS011F_plug_1 definition with its electrical converter replaced by the standard
// fz.electrical_measurement, which publishes each reported value unchanged. Model, white labels, options,
// configure and definition version are inherited, so devices keep their model name and are not reconfigured.
// It applies only to the manufacturer codes below.
const {fromZigbee: fz} = require("zigbee-herdsman-converters");
const tuya = require("zigbee-herdsman-converters/lib/tuya");
const {definitions} = require("zigbee-herdsman-converters/devices/tuya");

// _TZ3000_w0qqde0g: entrance, tv and wifi mesh sockets. _TZ3000_gjnozsaz: sonos front socket (NAS-WR01B).
const MANUFACTURERS = ["_TZ3000_w0qqde0g", "_TZ3000_gjnozsaz"];

const stock = definitions.find((definition) => definition.model === "TS011F_plug_1");
const held = tuya.fz.TS011F_electrical_measurement;
let replaced = 0;
const extend = stock.extend.map((part) => {
    if (!part.fromZigbee?.includes(held)) return part;
    replaced++;
    return {...part, fromZigbee: part.fromZigbee.map((converter) => converter === held ? fz.electrical_measurement : converter)};
});
if (replaced !== 1) throw new Error(`Expected one held electrical converter in TS011F_plug_1, found ${replaced}`);

const {zigbeeModel, ...rest} = stock;
module.exports = {
    ...rest,
    // The stock TS011F_plug_1 matches these plugs only by zigbeeModel, so any fingerprint match takes precedence.
    // The washing machine plug shares _TZ3000_w0qqde0g but its application version matches a TS011F_plug_3
    // fingerprint with priority -1. Priority -2 leaves it, and any other higher-priority match, on its stock definition.
    fingerprint: MANUFACTURERS.map((manufacturerName) => ({modelID: "TS011F", manufacturerName, priority: -2})),
    extend,
};
