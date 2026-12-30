#!/usr/bin/env node
// Merges the user's devices.yaml and groups.yaml into the `devices` and `groups`
// keys of Zigbee2MQTT's configuration.yaml on the data volume. The init
// container runs it before Zigbee2MQTT starts.
//
// A device friendly_name is `home/<name>` or `secure/<name>`, and a group
// friendly_name is `home/<name>`, where <name> has no "/". A user file with
// another name fails the script, so Zigbee2MQTT does not start.
//
// Usage: merge.cjs <configuration.yaml> <devices.yaml> <groups.yaml>
//
// For each IEEE address (or group ID) in the user files, each key in the user
// entry replaces the same key on the volume. Keys that only the volume has
// stay, and so do devices and groups that only the volume has, such as a newly
// paired device. A missing devices.yaml or groups.yaml counts as empty. Every
// other key in configuration.yaml, including the network key and PAN IDs, is
// copied through unchanged, and the script refuses to write if any of them
// would differ. It never opens database.db or coordinator_backup.json.
//
// js-yaml comes from the Zigbee2MQTT image (NODE_PATH=/app/node_modules), the
// same library Zigbee2MQTT uses to rewrite configuration.yaml.
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { isDeepStrictEqual } = require("node:util");
const yaml = require("js-yaml");

const IEEE = /^0x[0-9a-f]{16}$/;
const GROUP_ID = /^[1-9][0-9]*$/;

class MergeError extends Error {}

function loadMapping(file, what, missingOk = false) {
  if (missingOk && !fs.existsSync(file)) return {};
  const text = fs.readFileSync(file, "utf8");
  // js-yaml 5 rejects a file with only comments, so treat it as empty.
  if (text.split("\n").every((line) => /^\s*(#.*)?$/.test(line))) return {};
  const doc = yaml.load(text);
  if (doc === undefined || doc === null) return {};
  if (typeof doc !== "object" || Array.isArray(doc)) {
    throw new MergeError(`${file}: ${what} must be a mapping`);
  }
  return doc;
}

function checkName(file, key, entry, zones) {
  if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
    throw new MergeError(`${file}: entry ${key} must be a mapping`);
  }
  const name = entry.friendly_name;
  if (typeof name !== "string" || name === "") {
    throw new MergeError(`${file}: entry ${key} needs a friendly_name`);
  }
  if (/[+#]/.test(name) || name.endsWith("/") || /^[0-9]+$/.test(name)) {
    throw new MergeError(`${file}: friendly_name ${name} is not a valid MQTT topic name`);
  }
  const parts = name.split("/");
  if (parts.length !== 2 || parts[1] === "" || !zones.includes(parts[0])) {
    const want = zones.map((zone) => `${zone}/<name>`).join(" or ");
    throw new MergeError(`${file}: friendly_name ${name} must be ${want}, where <name> has no "/"`);
  }
}

// Validates the user files. Throws MergeError on the first problem.
function validateUser(devices, groups, files = { devices: "devices.yaml", groups: "groups.yaml" }) {
  for (const [key, entry] of Object.entries(devices)) {
    if (!IEEE.test(key)) {
      throw new MergeError(`${files.devices}: ${key} is not a lowercase IEEE address like 0x00124b0023b88a5b`);
    }
    checkName(files.devices, key, entry, ["home", "secure"]);
  }
  for (const [key, entry] of Object.entries(groups)) {
    if (!GROUP_ID.test(key)) {
      throw new MergeError(`${files.groups}: ${key} is not a group ID; use a positive integer`);
    }
    checkName(files.groups, key, entry, ["home"]);
  }
}

function mergeEntries(volume, user) {
  const out = { ...(volume ?? {}) };
  for (const [key, entry] of Object.entries(user)) {
    out[key] = { ...(out[key] ?? {}), ...entry };
  }
  return out;
}

function checkUniqueNames(devices, groups) {
  const seen = new Map();
  for (const [kind, map] of [["device", devices], ["group", groups]]) {
    for (const [key, entry] of Object.entries(map ?? {})) {
      const name = entry?.friendly_name;
      if (name === undefined) continue;
      if (seen.has(name)) {
        throw new MergeError(`friendly_name ${name} is used by ${seen.get(name)} and ${kind} ${key}`);
      }
      seen.set(name, `${kind} ${key}`);
    }
  }
}

function withoutLists(config) {
  const { devices, groups, ...rest } = config;
  return rest;
}

// Returns the merged configuration object. Does not touch the filesystem.
function merge(config, devices, groups) {
  for (const key of ["devices", "groups"]) {
    if (typeof config[key] === "string" || Array.isArray(config[key])) {
      throw new MergeError(`configuration.yaml keeps ${key} in a separate file; the merge supports only inline ${key}`);
    }
  }
  validateUser(devices, groups);
  const merged = { ...config };
  if (Object.keys(devices).length > 0 || config.devices !== undefined) {
    merged.devices = mergeEntries(config.devices, devices);
  }
  if (Object.keys(groups).length > 0 || config.groups !== undefined) {
    merged.groups = mergeEntries(config.groups, groups);
  }
  checkUniqueNames(merged.devices, merged.groups);
  if (!isDeepStrictEqual(withoutLists(merged), withoutLists(config))) {
    throw new MergeError("merge would change keys other than devices and groups; refusing to write");
  }
  return merged;
}

// Merges the user files into configPath. Returns "missing", "unchanged" or "written".
function run(configPath, devicesPath, groupsPath) {
  const devices = loadMapping(devicesPath, "devices", true);
  const groups = loadMapping(groupsPath, "groups", true);
  if (!fs.existsSync(configPath)) {
    // Zigbee2MQTT writes its defaults and network keys on first start. The
    // user names apply on the next restart.
    validateUser(devices, groups);
    return "missing";
  }
  const config = loadMapping(configPath, "configuration.yaml");
  const merged = merge(config, devices, groups);
  if (isDeepStrictEqual(merged, config)) return "unchanged";

  const dir = path.dirname(configPath);
  fs.copyFileSync(configPath, path.join(dir, "configuration.yaml.windsor-backup"));
  const tmp = path.join(dir, ".configuration.yaml.windsor-tmp");
  const fd = fs.openSync(tmp, "w", fs.statSync(configPath).mode & 0o777);
  try {
    fs.writeSync(fd, yaml.dump(merged));
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
  fs.renameSync(tmp, configPath);
  return "written";
}

module.exports = { MergeError, merge, run, validateUser };

if (require.main === module) {
  const [configPath, devicesPath, groupsPath] = process.argv.slice(2);
  if (!groupsPath) {
    console.error("usage: merge.cjs <configuration.yaml> <devices.yaml> <groups.yaml>");
    process.exit(2);
  }
  try {
    const result = run(configPath, devicesPath, groupsPath);
    const messages = {
      missing: `${configPath} does not exist yet; Zigbee2MQTT creates it, and the user names apply on the next restart`,
      unchanged: `${configPath} already matches the user files`,
      written: `merged the user devices and groups into ${configPath}; the previous file is configuration.yaml.windsor-backup`,
    };
    console.log(messages[result]);
  } catch (err) {
    console.error(err instanceof MergeError ? `merge failed: ${err.message}` : err);
    process.exit(1);
  }
}
