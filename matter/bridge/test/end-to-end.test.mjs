// The real Matter Server, the real bridge and a simulated device, with a broker in this process.
// Matter needs IPv6, so the test is skipped where the kernel has none.
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import dgram from "node:dgram";
import {mkdtempSync, rmSync} from "node:fs";
import {createServer} from "node:net";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {test} from "node:test";
import {fileURLToPath} from "node:url";
import WebSocket from "ws";

const root = fileURLToPath(new URL("..", import.meta.url));
const ipv6 = await new Promise((resolve) => {
    const socket = dgram.createSocket("udp6");
    socket.once("error", () => resolve(false));
    socket.bind(0, () => socket.close(() => resolve(true)));
});

const freePort = () => new Promise((resolve) => {
    const server = createServer().listen(0, "127.0.0.1", () => {
        const {port} = server.address();
        server.close(() => resolve(port));
    });
});

test("a device is paired, read, commanded and found again", {skip: !ipv6 && "no IPv6", timeout: 240_000}, async (t) => {
    const folder = mkdtempSync(join(tmpdir(), "matter-e2e-"));
    process.env.MATTER_STORAGE_PATH = join(folder, "device");
    const {Aedes} = await import("aedes");
    const {default: mqtt} = await import("mqtt");
    const {simulatedDevice} = await import("./simulated-device.mjs");
    const [serverPort, brokerPort, devicePort] = [await freePort(), await freePort(), await freePort()];
    const processes = [];
    const run = (file, args, env = {}) => {
        const child = spawn(process.execPath, [join(root, file), ...args], {env: {...process.env, ...env}, stdio: "pipe"});
        child.log = "";
        for (const stream of [child.stdout, child.stderr]) stream.on("data", (data) => { child.log += data; });
        processes.push(child);
        return child;
    };
    const ended = (child) => child.exitCode !== null ? Promise.resolve() : new Promise((resolve) => child.once("exit", resolve));

    const broker = await Aedes.createBroker();
    const listener = createServer(broker.handle).listen(brokerPort, "127.0.0.1");
    const seen = [];
    const client = await mqtt.connectAsync(`mqtt://127.0.0.1:${brokerPort}`);
    client.on("message", (topic, payload, {retain}) => seen.push({topic, retain, data: payload.length ? JSON.parse(payload) : null}));
    await client.subscribeAsync("matter/#");
    // Up to 60 s, because the Matter Server alone needs about 15 s to start on Silent.
    const until = async (what, check) => {
        for (let i = 0; i < 600; i++) {
            const found = seen.findLast(check);
            if (found) return found;
            await new Promise((resolve) => setTimeout(resolve, 100));
        }
        assert.fail(`${what}\n${processes.map((child) => child.log.slice(-1500)).join("\n----\n")}`);
    };
    const observed = (field, value) => (item) => item.topic === "matter/telemetry/observation" && item.data.fields[field] === value;
    const ask = async (command, data) => {
        seen.length = 0;
        await client.publishAsync(`matter/bridge/request/${command}`, JSON.stringify(data));
        return (await until(command, (item) => item.topic === `matter/bridge/response/${command}`)).data;
    };

    let device;
    t.after(async () => {
        for (const child of processes) child.kill("SIGKILL");
        await Promise.all(processes.map(ended));
        await client.endAsync(true);
        await device?.close();
        await new Promise((resolve) => broker.close(resolve));
        listener.close();
        rmSync(folder, {recursive: true, force: true});
    });

    run("node_modules/matter-server/dist/esm/MatterServer.js", ["--storage-path", join(folder, "server"), "--port", serverPort,
        "--listen-address", "127.0.0.1", "--enable-test-net-dcl", "--dcl-offline", "--disable-ota"]);
    const start = () => run("src/main.mjs", [], {MATTER_SERVER: `ws://127.0.0.1:${serverPort}/ws`,
        MQTT_BROKER: `mqtt://127.0.0.1:${brokerPort}`, STATE_DIRECTORY: folder});
    const bridge = start();
    device = await simulatedDevice({id: "e2e", port: devicePort});
    await until("bridge online", (item) => item.topic === "matter/bridge/state" && item.data.state === "online");

    const paired = await ask("device/commission", {code: device.pairingCode, name: "test sensor", transaction: "a"});
    assert.equal(paired.status, "ok", paired.error);
    const state = await until("state", (item) => item.topic === "matter/test sensor" && item.data);
    const {last_seen, ...fields} = state.data;
    assert.deepEqual(fields, {temperature: 21.5, humidity: 48.7, contact: true, battery: 84, voltage: 2570, state: "OFF"});

    await device.temperature(2234);
    await until("temperature", observed("temperature", 22.34));
    await device.contact(false);
    await until("open", observed("contact", false));
    await device.contact(true);
    await until("closed", observed("contact", true));

    // Open and closed again within one report. Only the events of the device show it.
    seen.length = 0;
    await device.contact(false);
    await device.contact(true);
    await until("fast open", observed("contact", false));
    await until("fast close", observed("contact", true));

    await device.press(2);
    const press = await until("double press", (item) => item.topic === "matter/test sensor" && item.data?.action === "double");
    assert.equal(press.retain, false);
    await device.press(1, 600);
    await until("hold", observed("action", "hold"));

    await client.publishAsync("matter/test sensor/set", JSON.stringify({state: "ON"}));
    await until("switched on", observed("state", "ON"));
    assert.equal(device.plug.state.onOff.onOff, true);

    // One name: it is stored on the device, whoever changes it.
    assert.equal(device.label(), "test sensor");
    assert.equal((await ask("device/rename", {id: "test sensor", to: "renamed here"})).status, "ok");
    assert.equal(device.label(), "renamed here");
    const page = new WebSocket(`ws://127.0.0.1:${serverPort}/ws`);
    await new Promise((resolve) => page.once("open", resolve));
    const node = (await until("registry", (item) => item.topic === "matter/bridge/devices" && item.data.length)).data[0].node_id;
    const type = (value) => page.send(JSON.stringify({message_id: value, command: "write_attribute",
        args: {node_id: Number(node), attribute_path: "0/40/5", value}}));
    type("typed/there");
    await until("renamed on the server", (item) => item.topic === "matter/typed there" && item.data);
    await until("label corrected", () => device.label() === "typed there");
    type("test sensor");
    await until("renamed back", (item) => item.topic === "matter/test sensor" && item.data);
    page.close();

    // A change while the bridge is stopped.
    bridge.kill("SIGTERM");
    await ended(bridge);
    await until("bridge offline", (item) => item.topic === "matter/bridge/state" && item.data.state === "offline");
    seen.length = 0;
    await device.contact(false);
    await new Promise((resolve) => setTimeout(resolve, 1500));
    start();
    await until("missed opening", observed("contact", false));
    const registry = await until("registry", (item) => item.topic === "matter/bridge/devices" && item.data.length);
    assert.equal(registry.data[0].friendly_name, "test sensor");

    assert.equal((await ask("device/remove", {id: "test sensor"})).status, "ok");
    await until("left", (item) => item.topic === "matter/bridge/event" && item.data.type === "device_leave");
});
