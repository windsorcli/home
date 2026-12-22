// Tests for placement.cjs. Run with:
//   node --test kustomize/home/install/zwave/test/placement.test.cjs
"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { commandClasses, describe, plan } = require("../placement.cjs");

const lock = { id: 5, name: "front", loc: "", ready: true, values: { "98-0-targetMode": {}, "32-0-targetValue": {} } };
const bulb = { id: 6, name: "lamp", loc: "", ready: true, values: { "38-0-targetValue": {} } };

test("reads command classes from a dict or a list", () => {
  assert.deepEqual([...commandClasses(lock)], [98, 32]);
  const list = { values: [{ commandClass: 99 }, { id: "37-0-currentValue" }] };
  assert.deepEqual([...commandClasses(list)], [99, 37]);
});

test("puts an unplaced lock in secure without a restart", () => {
  assert.deepEqual(plan([lock]), [{ id: 5, from: "", to: "secure", cause: "command class 98", restart: false }]);
});

test("moves a lock out of home and asks for a restart", () => {
  const [move] = plan([{ ...lock, loc: "home" }]);
  assert.equal(move.to, "secure");
  assert.equal(move.restart, true);
});

test("treats each secure command class as secure", () => {
  for (const cc of [98, 99, 102, 111, 118]) {
    const node = { id: 9, loc: "home", ready: true, values: { [`${cc}-0-x`]: {} } };
    assert.equal(plan([node])[0].to, "secure");
  }
});

test("puts an unplaced plain node in home", () => {
  assert.deepEqual(plan([bulb]), [{ id: 6, from: "", to: "home", cause: "no secure command class", restart: false }]);
});

test("leaves a placed plain node alone, and never moves secure to home", () => {
  assert.deepEqual(plan([{ ...bulb, loc: "home" }, { ...bulb, id: 7, loc: "secure" }]), []);
  assert.deepEqual(plan([{ ...lock, loc: "secure" }]), []);
});

test("skips the controller and nodes that are not ready", () => {
  assert.deepEqual(plan([{ ...bulb, isControllerNode: true }, { ...bulb, ready: false }]), []);
});

test("uses the secure node list by ID or name", () => {
  assert.equal(plan([{ ...bulb, loc: "home" }], new Set(["6"]))[0].to, "secure");
  assert.equal(plan([{ ...bulb, loc: "home" }], new Set(["lamp"]))[0].to, "secure");
});

test("puts a plain node with a room location in home without a restart", () => {
  assert.deepEqual(plan([{ ...bulb, loc: "Garden Room" }]), [
    { id: 6, from: "Garden Room", to: "home", cause: "no secure command class", restart: false },
  ]);
});

test("puts a lock with a room location in secure without a restart", () => {
  assert.deepEqual(plan([{ ...lock, loc: "Garden Room" }]), [
    { id: 5, from: "Garden Room", to: "secure", cause: "command class 98", restart: false },
  ]);
});

test("describes a move from a room location with the old location", () => {
  const [move] = plan([{ ...bulb, loc: "Garden Room" }]);
  assert.equal(describe(move), 'node 6 moved from "Garden Room" to home: no secure command class');
});
