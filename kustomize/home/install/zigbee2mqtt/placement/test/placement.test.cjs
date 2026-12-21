// Tests for placement.cjs. Run with:
//   node --test kustomize/home/install/zigbee2mqtt/placement/test/placement.test.cjs
"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { hasSecureExpose, plan } = require("../placement.cjs");

function device(over = {}) {
  return {
    ieee_address: "0x1",
    friendly_name: "0x1",
    type: "Router",
    interview_state: "SUCCESSFUL",
    definition: { model: "BULB", exposes: [{ type: "light", features: [{ name: "state" }] }] },
    ...over,
  };
}
const lock = { model: "LOCK", exposes: [{ type: "lock", features: [{ name: "state" }] }] };

test("finds a lock or pin_code expose, also inside features", () => {
  assert.equal(hasSecureExpose(lock.exposes), true);
  assert.equal(hasSecureExpose([{ type: "composite", features: [{ name: "pin_code" }] }]), true);
  assert.equal(hasSecureExpose([{ type: "switch" }]), false);
});

test("puts an unplaced plain device in home", () => {
  const [move] = plan([device()]);
  assert.equal(move.to, "home/0x1");
  assert.equal(move.secure, false);
});

test("puts an unplaced lock in secure and lists its groups", () => {
  const groups = [{ id: 3, members: [{ ieee_address: "0x1" }] }];
  const [move] = plan([device({ definition: lock })], groups);
  assert.equal(move.to, "secure/0x1");
  assert.deepEqual(move.groups, [3]);
});

test("moves a lock named home/x to secure/x", () => {
  const [move] = plan([device({ friendly_name: "home/front", definition: lock })]);
  assert.equal(move.to, "secure/front");
});

test("never moves secure to home", () => {
  assert.deepEqual(plan([device({ friendly_name: "secure/odd" })]), []);
});

test("leaves a placed plain device alone", () => {
  assert.deepEqual(plan([device({ friendly_name: "home/lamp" })]), []);
});

test("skips the coordinator, unfinished interviews and unsupported devices", () => {
  assert.deepEqual(plan([device({ type: "Coordinator" })]), []);
  assert.deepEqual(plan([device({ interview_state: "IN_PROGRESS" })]), []);
  assert.deepEqual(plan([device({ definition: null })]), []);
});

test("uses the secure model list", () => {
  const [move] = plan([device({ friendly_name: "home/door" })], [], new Set(["BULB"]));
  assert.equal(move.to, "secure/door");
});

test("replaces a slash in a bare name", () => {
  const [move] = plan([device({ friendly_name: "a/b" })]);
  assert.equal(move.to, "home/a-b");
});

test("removes a device already in secure from its groups without a rename", () => {
  const groups = [{ id: 3, members: [{ ieee_address: "0x1" }] }];
  const [move] = plan([device({ friendly_name: "secure/front", definition: lock })], groups);
  assert.equal(move.rename, false);
  assert.deepEqual(move.groups, [3]);
});
