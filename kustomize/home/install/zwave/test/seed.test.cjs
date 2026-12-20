// Tests for seed.cjs. Run with:
//   node --test kustomize/home/install/zwave/test/seed.test.cjs
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { run, seed } = require("../seed.cjs");

const env = {
  MQTT_HOST: "broker.system-mqtt.svc",
  MQTT_PORT: "1883",
  MQTT_USERNAME: "zwave",
  MQTT_PASSWORD: "test-password",
};

function tmpFile() {
  return path.join(fs.mkdtempSync(path.join(os.tmpdir(), "zwave-seed-")), "settings.json");
}

test("creates settings.json with login on and the broker set", () => {
  const file = tmpFile();
  assert.equal(run(file, env), "written");
  const out = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.equal(out.gateway.authEnabled, true);
  assert.equal(out.gateway.hassDiscovery, false);
  assert.equal(out.gateway.type, 0);
  assert.equal(out.gateway.payloadType, 2);
  assert.equal(out.gateway.nodeNames, false);
  assert.equal(out.gateway.ignoreLoc, false);
  assert.equal(out.gateway.sendEvents, true);
  assert.equal(out.mqtt.host, "broker.system-mqtt.svc");
  assert.equal(out.mqtt.port, 1883);
  assert.equal(out.mqtt.username, "zwave");
  assert.equal(out.mqtt.disabled, false);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
});

test("forces login on and the topic layout, and keeps the other keys the user set", () => {
  const out = seed(
    {
      zwave: { port: "/dev/zwave" },
      gateway: { type: 1, authEnabled: false, hassDiscovery: true, payloadType: 0, nodeNames: true, ignoreLoc: true, sendEvents: false },
      mqtt: { qos: 0, host: "other" },
    },
    env,
  );
  assert.equal(out.gateway.authEnabled, true);
  assert.equal(out.gateway.type, 0);
  assert.equal(out.gateway.payloadType, 2);
  assert.equal(out.gateway.nodeNames, false);
  assert.equal(out.gateway.ignoreLoc, false);
  assert.equal(out.gateway.sendEvents, true);
  assert.equal(out.gateway.hassDiscovery, true);
  assert.equal(out.mqtt.qos, 0);
  assert.equal(out.mqtt.host, "broker.system-mqtt.svc");
  assert.deepEqual(out.zwave, { port: "/dev/zwave" });
});

test("moves an existing named-topic store to node ID topics", () => {
  const file = tmpFile();
  fs.writeFileSync(file, JSON.stringify({ gateway: { type: 1, payloadType: 1, authEnabled: true } }));
  assert.equal(run(file, env), "written");
  const out = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.equal(out.gateway.type, 0);
  assert.equal(out.gateway.payloadType, 2);
  assert.equal(run(file, env), "unchanged");
});

test("a second run changes nothing", () => {
  const file = tmpFile();
  run(file, env);
  assert.equal(run(file, env), "unchanged");
});

test("fails when a variable is missing", () => {
  assert.throws(() => run(tmpFile(), { ...env, MQTT_PASSWORD: "" }), /MQTT_PASSWORD/);
});
