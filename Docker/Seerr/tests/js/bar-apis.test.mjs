import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { load, tick, hintOf } from "./fixture.mjs";

const RESET = new Date(Date.now() + 3600e3).toISOString();
const MDB = { name: "MDBList", id: "mdblist", window: "utc-day", status: "ok", level: "ok",
  kind: { en: "Ratings for the suggestion lists (Jellyfin)", de: "Bewertungen für die Vorschlagslisten (Jellyfin)" },
  searches: { used: 212, limit: 1000, level: "ok", resetsAt: RESET, word: { en: "requests", de: "Anfragen" } }, downloads: { used: 0, limit: null, level: "ok", resetsAt: null } };

function usage(apis, extra = {}) {
  return { ok: true, generated: new Date().toISOString(), indexers: [], subscriptions: [], storage: [], apis, apisTitle: { en: "Data sources", de: "Datenquellen" }, ...extra };
}

const open = [];
afterEach(() => { while (open.length) open.pop().close(); });

async function bar(data) {
  const w = load("bar.js", "", (win) => { win.fetch = () => Promise.resolve({ ok: true, json: () => Promise.resolve(data) }); });
  open.push(w);
  await tick(); await tick(); await tick();
  return w;
}
const chip = (w, id) => w.document.querySelector(`#indexer-bar .ib-chips [data-ib-api="${id}"]`);
function text(n) {
  const parts = [];
  (function walk(x) { for (const c of x.childNodes) { if (c.nodeType === 3) parts.push(c.textContent); else { parts.push(" "); walk(c); parts.push(" "); } } })(n);
  return parts.join("").replace(/\s+/g, " ").trim();
}

test("api chip: requests used / limit with a meter, the collector's wording in the hint", async () => {
  const w = await bar(usage([MDB]));
  const c = chip(w, "mdblist");
  assert.equal(text(c), "MDBList 212/1000 requests");
  assert.equal(c.querySelectorAll(".ib-meter.ib-ok").length, 1);
  assert.deepEqual(hintOf(w, c), { title: "MDBList", sections: 1, text: ["MDBList", "Ratings for the suggestion lists (Jellyfin)", "Requests: 212/1000", "Counted: per day (00:00 UTC)"].join("\n") });
});

test("api used up: red meter, reset time and the bar dot", async () => {
  const w = await bar(usage([{ ...MDB, level: "full", searches: { ...MDB.searches, used: 1000, level: "full" } }]));
  const c = chip(w, "mdblist");
  assert.ok(c.querySelector(".ib-meter.ib-full"));
  assert.match(text(c), /used up, resets /);
  assert.ok(w.document.querySelector("#indexer-bar .ib-title .ib-dot.ib-full"));
});

test("panel: Data sources section", async () => {
  const w = await bar(usage([MDB]));
  w.document.querySelector("#indexer-bar .ib-more").click();
  assert.match(text(w.document.querySelector("#indexer-bar .ib-panel")), /Data sources MDBList per day \(00:00 UTC\) 212\/1000 requests/);
});

test("no apis in the data: nothing changes", async () => {
  const d = usage([]);
  delete d.apis; delete d.apisTitle;
  const w = await bar(d);
  assert.equal(w.document.querySelector("[data-ib-api]"), null);
  w.document.querySelector("#indexer-bar .ib-more").click();
  assert.doesNotMatch(text(w.document.querySelector("#indexer-bar .ib-panel")), /Data sources|APIs/);
});
