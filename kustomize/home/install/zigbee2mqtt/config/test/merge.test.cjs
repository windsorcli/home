// Tests for merge.cjs. Run inside the Zigbee2MQTT image so js-yaml matches:
//   NODE_PATH=/app/node_modules node --test kustomize/zigbee2mqtt/install/zigbee2mqtt/config/test/merge.test.cjs
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const yaml = require("js-yaml");
const { MergeError, merge, run, validateUser } = require("../merge.cjs");

const fixtures = path.join(__dirname, "fixtures");

function volume() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "z2m-merge-"));
  for (const f of ["configuration.yaml", "coordinator_backup.json", "database.db"]) {
    fs.copyFileSync(path.join(fixtures, f), path.join(dir, f));
  }
  return dir;
}

function writeYaml(dir, name, doc) {
  const file = path.join(dir, name);
  fs.writeFileSync(file, typeof doc === "string" ? doc : yaml.dump(doc));
  return file;
}

const load = (file) => yaml.load(fs.readFileSync(file, "utf8"));

test("user files win on names and options, and volume-only devices and keys stay", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const result = run(config, path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml"));
  assert.equal(result, "written");
  const out = load(config);
  assert.deepEqual(out.devices, {
    "0x00124b0023b88a5b": { friendly_name: "home/plug-b88a5b", retain: true, qos: 1 },
    "0x00158d0001a2b3c4": { friendly_name: "home/motion-a2b3c4" },
    "0x0017880100aabbcc": { friendly_name: "home/bulb-aabbcc" },
  });
  assert.deepEqual(out.groups, {
    7: { friendly_name: "home/studio-lights", off_state: "last_member_state" },
    8: { friendly_name: "home/kitchen-lights" },
  });
});

test("network settings and the other keys are unchanged", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const before = load(config);
  run(config, path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml"));
  const after = load(config);
  for (const key of Object.keys(before)) {
    if (key !== "devices" && key !== "groups") assert.deepEqual(after[key], before[key], key);
  }
  assert.deepEqual(Object.keys(after), Object.keys(before));
});

test("database.db and coordinator_backup.json are not touched", () => {
  const dir = volume();
  const stat = (f) => {
    const p = path.join(dir, f);
    return { bytes: fs.readFileSync(p, "utf8"), mtime: fs.statSync(p).mtimeMs };
  };
  const before = ["database.db", "coordinator_backup.json"].map(stat);
  run(path.join(dir, "configuration.yaml"), path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml"));
  assert.deepEqual(["database.db", "coordinator_backup.json"].map(stat), before);
});

test("the previous file is kept as a backup", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const original = fs.readFileSync(config, "utf8");
  run(config, path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml"));
  assert.equal(fs.readFileSync(path.join(dir, "configuration.yaml.windsor-backup"), "utf8"), original);
});

test("a second run changes nothing", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const args = [config, path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml")];
  run(...args);
  const first = fs.readFileSync(config, "utf8");
  const mtime = fs.statSync(config).mtimeMs;
  assert.equal(run(...args), "unchanged");
  assert.equal(fs.readFileSync(config, "utf8"), first);
  assert.equal(fs.statSync(config).mtimeMs, mtime);
});

test("empty user files leave the volume file alone", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const original = fs.readFileSync(config, "utf8");
  const devices = writeYaml(dir, "user-devices.yaml", "{}\n");
  const groups = writeYaml(dir, "user-groups.yaml", "# none\n");
  assert.equal(run(config, devices, groups), "unchanged");
  assert.equal(fs.readFileSync(config, "utf8"), original);
});

test("a missing configuration.yaml is left for Zigbee2MQTT to create", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "z2m-merge-"));
  const config = path.join(dir, "configuration.yaml");
  assert.equal(run(config, path.join(fixtures, "devices.yaml"), path.join(fixtures, "groups.yaml")), "missing");
  assert.equal(fs.existsSync(config), false);
});

test("a name clash with a volume-only device fails without writing", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const original = fs.readFileSync(config, "utf8");
  const devices = writeYaml(dir, "user-devices.yaml", { "0x00124b0023b88a5b": { friendly_name: "home/motion-a2b3c4" } });
  const groups = writeYaml(dir, "user-groups.yaml", {});
  assert.throws(() => run(config, devices, groups), MergeError);
  assert.equal(fs.readFileSync(config, "utf8"), original);
});

test("separate device files are refused", () => {
  assert.throws(() => merge({ devices: "devices.yaml" }, {}, {}), /separate file/);
});

test("invalid user entries are refused", () => {
  assert.throws(() => validateUser({ "0x00124B0023B88A5B": { friendly_name: "x" } }, {}), /IEEE/);
  assert.throws(() => validateUser({ "0x00124b0023b88a5b": {} }, {}), /friendly_name/);
  assert.throws(() => validateUser({ "0x00124b0023b88a5b": { friendly_name: "home/a+" } }, {}), /MQTT/);
  assert.throws(() => validateUser({}, { lights: { friendly_name: "home/x" } }), /group ID/);
});

test("a device name needs a home or secure zone and no other slash", () => {
  const device = (name) => validateUser({ "0x00124b0023b88a5b": { friendly_name: name } }, {});
  assert.doesNotThrow(() => device("home/bulb"));
  assert.doesNotThrow(() => device("secure/front-door"));
  for (const name of ["bulb", "0x00124b0023b88a5b", "kitchen/bulb", "/bulb", "home/a/b", "secure/a/b", "Home/bulb"]) {
    assert.throws(() => device(name), /must be home\/<name> or secure\/<name>/, name);
  }
});

test("a group name needs the home zone", () => {
  const group = (name) => validateUser({}, { 7: { friendly_name: name } });
  assert.doesNotThrow(() => group("home/studio"));
  for (const name of ["studio", "secure/studio", "home/a/b"]) {
    assert.throws(() => group(name), /must be home\/<name>/, name);
  }
});

test("a bad name stops the merge before it writes", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const original = fs.readFileSync(config, "utf8");
  const devices = writeYaml(dir, "user-devices.yaml", { "0x00124b0023b88a5b": { friendly_name: "plug" } });
  const groups = writeYaml(dir, "user-groups.yaml", {});
  assert.throws(() => run(config, devices, groups), MergeError);
  assert.equal(fs.readFileSync(config, "utf8"), original);
  assert.throws(() => run(path.join(dir, "missing.yaml"), devices, groups), MergeError);
});

test("missing user files count as empty", () => {
  const dir = volume();
  const config = path.join(dir, "configuration.yaml");
  const original = fs.readFileSync(config, "utf8");
  assert.equal(run(config, path.join(dir, "no-devices.yaml"), path.join(dir, "no-groups.yaml")), "unchanged");
  assert.equal(fs.readFileSync(config, "utf8"), original);
});
