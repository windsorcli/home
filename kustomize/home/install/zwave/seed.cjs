#!/usr/bin/env node
// Writes the settings that the Z-Wave JS UI hardening needs into settings.json
// on the store volume before the app starts: login on, the topic layout that
// routines use (type, payloadType, nodeNames, ignoreLoc, sendEvents), and the MQTT broker with its own user.
// The web UI cannot change those keys; other keys stay as the user set them.
//
// Usage: seed.cjs <settings.json>
// Environment: MQTT_HOST, MQTT_PORT, MQTT_USERNAME, MQTT_PASSWORD
"use strict";

const fs = require("node:fs");
const path = require("node:path");

function seed(settings, env) {
  const out = { ...settings };
  out.gateway = {
    hassDiscovery: false,
    ...(settings.gateway ?? {}),
    authEnabled: true,
    // Forced: the broker ACL reads the zone from the node location in each topic.
    type: 0,
    payloadType: 2,
    nodeNames: false,
    ignoreLoc: false,
    sendEvents: true,
  };
  out.mqtt = {
    reconnectPeriod: 3000,
    qos: 1,
    retain: true,
    clean: true,
    store: false,
    allowSelfsigned: false,
    ...(settings.mqtt ?? {}),
    name: "zwave",
    prefix: "zwave",
    host: env.MQTT_HOST,
    port: Number(env.MQTT_PORT),
    auth: true,
    username: env.MQTT_USERNAME,
    password: env.MQTT_PASSWORD,
    disabled: false,
  };
  return out;
}

function run(file, env) {
  for (const key of ["MQTT_HOST", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD"]) {
    if (!env[key]) throw new Error(`${key} is not set`);
  }
  const settings = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : {};
  const next = JSON.stringify(seed(settings, env), null, 2) + "\n";
  if (fs.existsSync(file) && fs.readFileSync(file, "utf8") === next) return "unchanged";
  const tmp = path.join(path.dirname(file), ".settings.json.windsor-tmp");
  const fd = fs.openSync(tmp, "w", 0o600);
  try {
    fs.writeSync(fd, next);
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
  fs.renameSync(tmp, file);
  return "written";
}

module.exports = { seed, run };

if (require.main === module) {
  const file = process.argv[2];
  if (!file) {
    console.error("usage: seed.cjs <settings.json>");
    process.exit(2);
  }
  try {
    console.log(`${file}: ${run(file, process.env)}`);
  } catch (err) {
    console.error(`seed failed: ${err.message}`);
    process.exit(1);
  }
}
