#!/usr/bin/env node
// Puts each interviewed Zigbee device in the home or secure zone by renaming it to
// home/<name> or secure/<name>. A device with a lock expose, a pin_code expose, or a
// listed model goes to secure, leaves its groups, and is hidden from Home Assistant
// discovery. A device never moves from secure to home.
//
// Environment: MQTT_HOST, MQTT_PORT, MQTT_USERNAME, MQTT_PASSWORD,
// SECURE_MODELS (comma list of models), BASE_TOPIC (default zigbee2mqtt)
"use strict";

function hasSecureExpose(exposes) {
  return (exposes ?? []).some(
    (e) => e.type === "lock" || e.name === "pin_code" || hasSecureExpose(e.features),
  );
}

function secureCause(device, secureModels) {
  const definition = device.definition;
  if (!definition) return null;
  if (hasSecureExpose(definition.exposes)) return "lock or pin_code expose";
  if (secureModels.has(definition.model)) return "listed in secure models";
  return null;
}

function zoneOf(name) {
  if (name.startsWith("secure/")) return "secure";
  if (name.startsWith("home/")) return "home";
  return "";
}

function baseName(device, zone) {
  const name = device.friendly_name;
  if (zone === "") return name === device.ieee_address ? device.ieee_address : name;
  return name.slice(zone.length + 1);
}

// Returns the moves a pass needs. A move has the IEEE address, old and new name,
// the cause, and whether the device is in a group that it must leave.
function plan(devices, groups = [], secureModels = new Set()) {
  const moves = [];
  for (const device of devices) {
    if (device.type === "Coordinator") continue;
    if (device.interview_state !== "SUCCESSFUL" && device.interview_completed !== true) continue;
    if (!device.definition) continue;
    const zone = zoneOf(device.friendly_name);
    const cause = secureCause(device, secureModels);
    const to = cause ? "secure" : zone === "" ? "home" : zone;
    const memberOf = groups
      .filter((g) => (g.members ?? []).some((m) => m.ieee_address === device.ieee_address))
      .map((g) => g.id);
    if (to === zone) {
      if (zone === "secure" && memberOf.length > 0) {
        moves.push({ id: device.ieee_address, from: device.friendly_name, to: device.friendly_name, rename: false, secure: true, cause: "secure device in a group", groups: memberOf });
      }
      continue;
    }
    const suffix = baseName(device, zone).replace(/\//g, "-");
    moves.push({
      id: device.ieee_address,
      from: device.friendly_name,
      to: `${to}/${suffix}`,
      rename: true,
      secure: to === "secure",
      cause: cause ?? "no secure capability",
      groups: to === "secure" ? memberOf : [],
    });
  }
  return moves;
}

function describe(move) {
  return `device ${move.id} renamed from ${move.from} to ${move.to}: ${move.cause}`;
}

function run(env, mqtt, log = console) {
  const base = env.BASE_TOPIC ?? "zigbee2mqtt";
  const secureModels = new Set((env.SECURE_MODELS ?? "").split(",").map((s) => s.trim()).filter(Boolean));
  const client = mqtt.connect({
    host: env.MQTT_HOST,
    port: Number(env.MQTT_PORT),
    username: env.MQTT_USERNAME,
    password: env.MQTT_PASSWORD,
    reconnectPeriod: 3000,
  });
  const send = (path, body) => client.publish(`${base}/bridge/request/${path}`, JSON.stringify(body));
  let devices = null;
  let groups = null;
  const reconcile = () => {
    if (devices === null || groups === null) return;
    for (const move of plan(devices, groups, secureModels)) {
      if (move.rename) {
        send("device/rename", { from: move.id, to: move.to, homeassistant_rename: false });
        log.warn(`WARN ${describe(move)}`);
      }
      if (move.secure) {
        if (move.rename) send("device/options", { id: move.id, options: { homeassistant: null } });
        for (const group of move.groups) {
          send("group/members/remove", { group, device: move.id });
          log.warn(`WARN device ${move.id} removed from group ${group}: secure device`);
        }
      }
    }
  };
  client.on("connect", () => client.subscribe([`${base}/bridge/devices`, `${base}/bridge/groups`, `${base}/bridge/response/#`]));
  client.on("message", (topic, payload) => {
    let body;
    try {
      body = JSON.parse(payload.toString());
    } catch {
      return;
    }
    if (topic === `${base}/bridge/devices`) {
      devices = body;
      reconcile();
    } else if (topic === `${base}/bridge/groups`) {
      groups = body;
      reconcile();
    } else if (body.status === "error") {
      log.error(`ERROR ${topic}: ${body.error}`);
    }
  });
  client.on("error", (err) => log.error(`ERROR mqtt: ${err.message}`));
  return client;
}

module.exports = { hasSecureExpose, plan, run };

if (require.main === module) run(process.env, require("mqtt"));
