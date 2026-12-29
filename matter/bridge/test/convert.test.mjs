import assert from "node:assert/strict";
import {test} from "node:test";
import {booleanEvent, buttonAction, readFields, toCommands} from "../src/convert.mjs";

const type = (id) => [{0: id, 1: 1}];

test("converts the readings of a climate sensor", () => {
    assert.deepEqual(readFields({"1/1026/0": 2149, "2/1029/0": 4870, "0/47/12": 167, "0/47/11": 2570}),
        {temperature: 21.49, humidity: 48.7, battery: 83.5, voltage: 2570});
});

test("leaves out a missing reading", () => {
    assert.deepEqual(readFields({"1/1026/0": null, "2/1029/0": 0}), {humidity: 0});
});

test("names a boolean by the device type and ignores an unknown one", () => {
    const at = (id) => readFields({"1/69/0": true, "1/29/0": type(id)});
    assert.deepEqual(at(21), {contact: true});
    assert.deepEqual(at(67), {water_leak: true});
    assert.deepEqual(at(999), {});
});

test("converts occupancy and light", () => {
    assert.deepEqual(readFields({"1/1030/0": 1, "2/1024/0": 20001}), {occupancy: true, illuminance_lux: 100});
    assert.deepEqual(readFields({"1/1030/0": 0, "2/1024/0": 0}), {occupancy: false, illuminance_lux: 0});
});

test("converts concentrations by their unit and drops an unknown unit", () => {
    assert.deepEqual(readFields({"1/1037/0": 612, "1/1037/8": 0, "1/1066/0": 4, "1/1066/8": 4}), {co2: 612, pm25: 4});
    assert.deepEqual(readFields({"1/1037/0": 612}), {});
});

test("converts the meter of a plug", () => {
    assert.deepEqual(readFields({"1/6/0": true, "1/144/8": 12345, "1/144/4": 230100, "1/144/5": 54, "1/145/1": {0: 1234567}}),
        {state: "ON", power: 12.345, voltage: 230.1, current: 0.054, energy: 1.234567});
});

test("tells two sockets apart", () => {
    assert.deepEqual(readFields({"1/6/0": true, "2/6/0": false}), {state_1: "ON", state_2: "OFF"});
});

test("reads a contact event", () => {
    const attributes = {"3/69/0": true, "3/29/0": type(21)};
    const event = {endpoint_id: 3, cluster_id: 69, event_id: 0, data: {stateValue: false}};
    assert.deepEqual(booleanEvent(attributes, event), {contact: false});
    assert.equal(booleanEvent(attributes, {...event, endpoint_id: 4}), undefined);
});

test("reports each gesture once", () => {
    const attributes = {"1/59/65532": 30};
    const at = (event_id, data = {}) => buttonAction(attributes, {endpoint_id: 1, cluster_id: 59, event_id, data});
    assert.equal(at(1), undefined);
    assert.equal(at(3), undefined);
    assert.equal(at(5), undefined);
    assert.deepEqual(at(6, {totalNumberOfPressesCounted: 1}), {action: "single", action_count: 1});
    assert.deepEqual(at(6, {totalNumberOfPressesCounted: 2}), {action: "double", action_count: 2});
    assert.deepEqual(at(6, {totalNumberOfPressesCounted: 12}), {action: "many", action_count: 12});
    assert.equal(at(6, {totalNumberOfPressesCounted: 0}), undefined);
    assert.deepEqual(at(2), {action: "hold"});
    assert.deepEqual(at(4), {action: "release"});
});

test("uses the last event a simple button has", () => {
    const at = (features, event_id) => buttonAction({"1/59/65532": features}, {endpoint_id: 1, cluster_id: 59, event_id});
    assert.deepEqual(at(2, 1), {action: "single"});
    assert.deepEqual(at(6, 3), {action: "single"});
});

test("names the button when there are several", () => {
    const attributes = {"1/59/65532": 30, "2/59/65532": 30};
    assert.equal(buttonAction(attributes, {endpoint_id: 2, cluster_id: 59, event_id: 2}).action, "2_hold");
});

test("turns settings into commands", () => {
    assert.deepEqual(toCommands({"5/6/0": false}, {state: "on"}), [{kind: "command", endpoint: 5, cluster: 6, command: "on"}]);
    const valve = {"1/513/18": 2000, "1/513/28": 4, "1/513/21": 500, "1/513/22": 3000};
    assert.deepEqual(toCommands(valve, {occupied_heating_setpoint: 20.5, system_mode: "off"}), [
        {kind: "write", path: "1/513/18", value: 2050}, {kind: "write", path: "1/513/28", value: 0}]);
    assert.throws(() => toCommands(valve, {occupied_heating_setpoint: 45}), /5 to 30/);
    assert.throws(() => toCommands(valve, {state: "ON"}), /Unknown field/);
    assert.throws(() => toCommands({"1/1026/0": 2000}, {temperature: 20}), /cannot be set/);
    assert.throws(() => toCommands(valve, null), /JSON object/);
});
