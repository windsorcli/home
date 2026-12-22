#!/usr/bin/env node
// Puts each Z-Wave node in the home or secure zone by setting its location through
// the Z-Wave JS UI MQTT API. A node with a secure command class goes to secure. Any
// other node whose location is not home or secure, such as none or a room name, goes
// to home. A node never moves from secure to home.
//
// Environment: MQTT_HOST, MQTT_PORT, MQTT_USERNAME, MQTT_PASSWORD,
// SECURE_NODES (comma list of node IDs or names), INTERVAL_SECONDS (default 300)
"use strict";

const SECURE_CLASSES = new Set([98, 99, 102, 111, 118]);
const API = "zwave/_CLIENTS/ZWAVE_GATEWAY-zwave/api";
const EVENTS = "zwave/_EVENTS/ZWAVE_GATEWAY-zwave";

function commandClasses(node) {
  const values = Array.isArray(node.values) ? node.values : Object.entries(node.values ?? {});
  const classes = new Set();
  for (const entry of values) {
    const [key, value] = Array.isArray(entry) ? entry : [entry.id, entry];
    const fromKey = Number(String(key).split("-")[0]);
    const cc = value && value.commandClass !== undefined ? Number(value.commandClass) : fromKey;
    if (Number.isFinite(cc)) classes.add(cc);
  }
  return classes;
}

function secureCause(node, secureNodes) {
  for (const cc of commandClasses(node)) {
    if (SECURE_CLASSES.has(cc)) return `command class ${cc}`;
  }
  if (secureNodes.has(String(node.id)) || secureNodes.has(node.name)) return "listed in secure nodes";
  return null;
}

// Returns the moves a pass needs. A move has the node id, old and new location,
// the cause, and whether the old topics stay writable until Z-Wave JS UI restarts.
function plan(nodes, secureNodes = new Set()) {
  const moves = [];
  for (const node of nodes) {
    if (node.isControllerNode || node.ready === false) continue;
    const from = node.loc ?? "";
    const cause = secureCause(node, secureNodes);
    if (cause) {
      if (from !== "secure") moves.push({ id: node.id, from, to: "secure", cause, restart: from === "home" });
    } else if (from !== "home" && from !== "secure") {
      moves.push({ id: node.id, from, to: "home", cause: "no secure command class", restart: false });
    }
  }
  return moves;
}

function describe(move) {
  const from = move.from === "" ? "unplaced" : `"${move.from}"`;
  return `node ${move.id} moved from ${from} to ${move.to}: ${move.cause}`;
}

function run(env, mqtt, log = console) {
  const secureNodes = new Set((env.SECURE_NODES ?? "").split(",").map((s) => s.trim()).filter(Boolean));
  const interval = Number(env.INTERVAL_SECONDS ?? 300) * 1000;
  const client = mqtt.connect({
    host: env.MQTT_HOST,
    port: Number(env.MQTT_PORT),
    username: env.MQTT_USERNAME,
    password: env.MQTT_PASSWORD,
    reconnectPeriod: 3000,
  });
  const ask = () => client.publish(`${API}/getNodes/set`, JSON.stringify({ args: [] }));
  let timer;
  const soon = () => {
    clearTimeout(timer);
    timer = setTimeout(ask, 5000);
  };
  client.on("connect", () => {
    client.subscribe([`${API}/getNodes`, `${EVENTS}/#`]);
    ask();
  });
  client.on("message", (topic, payload) => {
    if (topic.startsWith(EVENTS)) {
      if (/node_added|node_interview_completed/.test(topic)) soon();
      return;
    }
    let reply;
    try {
      reply = JSON.parse(payload.toString());
    } catch {
      return;
    }
    if (!reply.success || !Array.isArray(reply.result)) return;
    for (const move of plan(reply.result, secureNodes)) {
      client.publish(`${API}/setNodeLocation/set`, JSON.stringify({ args: [move.id, move.to] }));
      log.warn(`WARN ${describe(move)}`);
      if (move.restart) {
        log.error(
          `ERROR node ${move.id} was in home: its old topics stay writable until Z-Wave JS UI restarts; restart it`,
        );
      }
    }
  });
  client.on("error", (err) => log.error(`ERROR mqtt: ${err.message}`));
  setInterval(ask, interval);
  return client;
}

module.exports = { commandClasses, describe, plan, run, SECURE_CLASSES };

if (require.main === module) run(process.env, require("mqtt"));
