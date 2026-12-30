import {homedir} from "node:os";
import {join} from "node:path";
import {MatterClient} from "@matter-server/ws-client";
import mqtt from "mqtt";
import WebSocket from "ws";
import {Bridge} from "./bridge.mjs";
import {Registry} from "./registry.mjs";

const env = process.env;
const server = env.MATTER_SERVER ?? "ws://127.0.0.1:5580/ws";
const broker = env.MQTT_BROKER ?? "mqtt://127.0.0.1:1883";
const base = env.MATTER_BASE_TOPIC ?? "matter";
const state = join(env.STATE_DIRECTORY ?? join(homedir(), ".local/state/matter-bridge"), "devices.json");
// The client's own log lines can contain whole messages, so only its warnings are kept.
const quiet = {debug() {}, info() {}, warn: (text) => console.warn(text), error: (text) => console.error(text)};

const registry = new Registry(state);
const connection = mqtt.connect(broker, {
    clientId: "matter-bridge",
    will: {topic: `${base}/bridge/state`, payload: JSON.stringify({state: "offline"}), retain: true, qos: 1},
});
connection.on("error", (error) => console.error(`MQTT: ${error.message}`));
await new Promise((resolve) => connection.once("connect", resolve));

let bridge, stopping = false;
const publish = (topic, text, options) => connection.publish(topic, text, {qos: 1, ...options});
connection.on("message", (topic, payload, packet) => bridge?.message(topic, payload.toString(), packet.retain));
// The broker published our last will if the connection was lost.
connection.on("connect", () => bridge?.publish("bridge/state", {state: "online"}, true));
await connection.subscribeAsync([`${base}/+/set`, `${base}/bridge/request/#`]);

async function stop() {
    stopping = true;
    bridge?.offline();
    await connection.endAsync();
    process.exit(0);
}
process.on("SIGTERM", stop);
process.on("SIGINT", stop);

for (let delay = 1000; !stopping; delay = Math.min(delay * 2, 60_000)) {
    const client = new MatterClient(server, {wsFactory: (url) => new WebSocket(url), logger: quiet});
    const lost = new Promise((resolve) => client.addEventListener("connection_lost", resolve));
    const next = new Bridge({client, publish, registry, base});
    try {
        await next.start();
        bridge = next;
        delay = 1000;
        console.log(`Connected to the Matter Server with ${next.devices.size} devices`);
        await lost;
        if (!stopping) console.warn("The connection to the Matter Server is lost");
    } catch (error) {
        console.error(`Matter Server: ${error.message}`);
        client.disconnect();
    }
    bridge = undefined;
    if (!stopping) next.offline();
    await new Promise((resolve) => setTimeout(resolve, delay));
}
