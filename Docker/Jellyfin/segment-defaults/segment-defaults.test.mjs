import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { applyDefaults, key } = createRequire(import.meta.url)("./segment-defaults.js");

function storage(init = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), map: m };
}

const U = "0123456789abcdef0123456789abcdef";

test("key is jellyfin-web's per-device user setting", () => {
  assert.equal(key(U, "Recap"), `${U}-segmentTypeAction__Recap`);
  assert.equal(key(U, "Preview"), `${U}-segmentTypeAction__Preview`);
});

test("no choice stored yet: Recap and Preview become Ask to skip", () => {
  const s = storage();
  assert.deepEqual(applyDefaults(s, U), ["Recap", "Preview"]);
  assert.equal(s.getItem(key(U, "Recap")), "AskToSkip");
  assert.equal(s.getItem(key(U, "Preview")), "AskToSkip");
});

test("an existing choice stays, also None", () => {
  const s = storage({ [key(U, "Recap")]: "None", [key(U, "Preview")]: "Skip" });
  assert.deepEqual(applyDefaults(s, U), []);
  assert.equal(s.getItem(key(U, "Recap")), "None");
  assert.equal(s.getItem(key(U, "Preview")), "Skip");
});

test("only the missing one is set", () => {
  const s = storage({ [key(U, "Recap")]: "Skip" });
  assert.deepEqual(applyDefaults(s, U), ["Preview"]);
  assert.equal(s.getItem(key(U, "Recap")), "Skip");
});

test("an empty value counts as no choice (jellyfin-web falls back to its default)", () => {
  const s = storage({ [key(U, "Recap")]: "" });
  assert.deepEqual(applyDefaults(s, U), ["Recap", "Preview"]);
});

test("other segment types and other users untouched", () => {
  const other = "fedcba9876543210fedcba9876543210";
  const s = storage({ [key(other, "Recap")]: "None" });
  applyDefaults(s, U);
  assert.equal(s.getItem(key(other, "Recap")), "None");
  assert.equal(s.getItem(key(U, "Intro")), null);
  assert.equal(s.getItem(key(U, "Outro")), null);
  assert.equal(s.getItem(key(U, "Commercial")), null);
});

test("no user (signed out) or no storage: nothing", () => {
  const s = storage();
  assert.deepEqual(applyDefaults(s, ""), []);
  assert.deepEqual(applyDefaults(s, null), []);
  assert.equal(s.map.size, 0);
  assert.deepEqual(applyDefaults(null, U), []);
});

test("a storage that throws (private mode) is no error", () => {
  const s = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
  assert.deepEqual(applyDefaults(s, U), []);
});
