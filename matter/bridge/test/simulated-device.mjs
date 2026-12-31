// A Matter device in software, for tests without a radio. It joins over the network instead of Bluetooth and Thread.
// Everything above that layer is the same as for a real device: QR pairing, attestation, subscriptions and events.
import {Endpoint, ServerNode} from "@matter/main";
import {PowerSourceServer} from "@matter/main/behaviors/power-source";
import {SwitchServer} from "@matter/main/behaviors/switch";
import {PowerSource, Switch} from "@matter/main/clusters";
import {ContactSensorDevice} from "@matter/main/devices/contact-sensor";
import {GenericSwitchDevice} from "@matter/main/devices/generic-switch";
import {HumiditySensorDevice} from "@matter/main/devices/humidity-sensor";
import {OnOffPlugInUnitDevice} from "@matter/main/devices/on-off-plug-in-unit";
import {TemperatureSensorDevice} from "@matter/main/devices/temperature-sensor";

const Battery = PowerSourceServer.with(PowerSource.Feature.Battery, PowerSource.Feature.Replaceable);
const Button = SwitchServer.with(Switch.Feature.MomentarySwitch, Switch.Feature.MomentarySwitchRelease,
    Switch.Feature.MomentarySwitchLongPress, Switch.Feature.MomentarySwitchMultiPress);

export async function simulatedDevice({id, port, passcode = 20202021, discriminator = 3840}) {
    const node = await ServerNode.create(ServerNode.RootEndpoint, {
        id,
        network: {port},
        commissioning: {passcode, discriminator},
        basicInformation: {vendorName: "Test", productName: "Simulated sensor", vendorId: 0xfff1, productId: 0x8000,
            serialNumber: `serial-${id}`, uniqueId: `unique-${id}`},
    });
    const battery = {status: 1, order: 0, description: "Battery", batChargeLevel: 0, batReplacementNeeded: false,
        batReplaceability: 2, batPercentRemaining: 168, batVoltage: 2570, batReplacementDescription: "AAA", batQuantity: 2};
    const temperature = new Endpoint(TemperatureSensorDevice.with(Battery),
        {id: "temperature", number: 1, temperatureMeasurement: {measuredValue: 2150}, powerSource: battery});
    const humidity = new Endpoint(HumiditySensorDevice,
        {id: "humidity", number: 2, relativeHumidityMeasurement: {measuredValue: 4870}});
    const contact = new Endpoint(ContactSensorDevice, {id: "contact", number: 3, booleanState: {stateValue: true}});
    const button = new Endpoint(GenericSwitchDevice.with(Button),
        {id: "button", number: 4, switch: {numberOfPositions: 2, currentPosition: 0, multiPressMax: 3,
            longPressDelay: 300, multiPressDelay: 200}});
    const plug = new Endpoint(OnOffPlugInUnitDevice, {id: "plug", number: 5});
    for (const endpoint of [temperature, humidity, contact, button, plug]) await node.add(endpoint);
    await node.start();
    const position = (value) => button.set({switch: {rawPosition: value}});
    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    return {
        node, plug,
        label: () => node.state.basicInformation.nodeLabel,
        pairingCode: node.state.commissioning.pairingCodes.manualPairingCode,
        temperature: (value) => temperature.set({temperatureMeasurement: {measuredValue: value}}),
        humidity: (value) => humidity.set({relativeHumidityMeasurement: {measuredValue: value}}),
        contact: (closed) => contact.set({booleanState: {stateValue: closed}}),
        battery: (halfPercent) => temperature.set({powerSource: {batPercentRemaining: halfPercent}}),
        async press(times = 1, holdMs = 50) {
            for (let i = 0; i < times; i++) {
                await position(1); await wait(holdMs); await position(0); await wait(50);
            }
        },
        stop: () => node.cancel(),
        close: () => node.close(),
    };
}
