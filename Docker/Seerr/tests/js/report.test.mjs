import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { pickLang, statusInfo, linkQuery, itemLabel, browseQuery, rowLabel, TEXT, REASONS } = createRequire(import.meta.url)("../../download-now/report-www/report.js");

test("language from the browser, German or English", () => {
  assert.equal(pickLang(["de-CH", "en"]), "de");
  assert.equal(pickLang(["fr-CH", "en-GB"]), "en");
  assert.equal(pickLang(["fr"]), "en");
  assert.equal(pickLang([]), "en");
});

test("every reason and status has both languages", () => {
  for (const l of ["en", "de"]) {
    for (const r of REASONS) assert.ok(TEXT[l].reasons[r], `${l} ${r}`);
    assert.deepEqual(Object.keys(TEXT[l].status).sort(), Object.keys(TEXT.en.status).sort());
  }
});

test("status text, colour and progress", () => {
  assert.deepEqual(statusInfo(TEXT.en, { status: "downloading", progress: 42 }), { text: "Downloading 42 %", cls: "warn", done: false });
  assert.equal(statusInfo(TEXT.de, { status: "imported" }).cls, "ok");
  assert.equal(statusInfo(TEXT.en, { status: "failed" }).cls, "bad");
  assert.equal(statusInfo(TEXT.en, { status: "review" }).done, true);
});

test("Jellyfin link query: only known numeric fields", () => {
  assert.equal(linkQuery("?type=movie&tmdb=4242"), "type=movie&tmdb=4242");
  assert.equal(linkQuery("?type=tv&tvdb=9090&tmdb=4040&season=1&episode=8"), "type=tv&tmdb=4040&tvdb=9090&season=1&episode=8");
  assert.equal(linkQuery("?type=tv&tmdb=1;drop&tvdb=2"), "type=tv&tvdb=2");
  assert.equal(linkQuery("?type=book&tmdb=1"), null);
  assert.equal(linkQuery("?type=movie"), null);
  assert.equal(linkQuery(""), null);
});

test("item label with episode", () => {
  assert.equal(itemLabel(TEXT.en, { title: "Company Retreat", year: 2026, season: 1, episode: 8, episodeTitle: "Eight" }), "Company Retreat (2026) · S01E08 Eight");
  assert.equal(itemLabel(TEXT.en, { title: "Some Film", year: 2004 }), "Some Film (2004)");
});

test("browse list: query, row text, every sort and label in both languages", () => {
  assert.equal(browseQuery("movie", "az", 1), "kind=movie&sort=az&page=1");
  assert.equal(browseQuery("tv", "watched", 3), "kind=tv&sort=watched&page=3");
  assert.equal(rowLabel({ title: "Some Film", year: 2004 }), "Some Film (2004)");
  assert.equal(rowLabel({ title: "Old" }), "Old");
  for (const l of ["en", "de"]) {
    for (const k of ["browse", "films", "series", "more", "noPoster"]) assert.ok(TEXT[l][k], `${l} ${k}`);
    for (const k of ["az", "year", "added", "watched"]) assert.ok(TEXT[l].sorts[k], `${l} sort ${k}`);
  }
  assert.deepEqual(Object.keys(TEXT.de).sort(), Object.keys(TEXT.en).sort());
});

const { toggle, reportBody, sentText, limitText } = createRequire(import.meta.url)("../../download-now/report-www/report.js");

test("several episodes: tick and untick", () => {
  assert.deepEqual(toggle([], 7), [7]);
  assert.deepEqual(toggle([7, 3], 5), [7, 3, 5]);
  assert.deepEqual(toggle([7, 3, 5], 3), [7, 5]);
});

test("report body: one episode as before, several as a list, films without", () => {
  assert.deepEqual(reportBody({ ref: "radarr:12", kind: "movie", episodeIds: [] }, "video", " x "), { ref: "radarr:12", reason: "video", note: "x" });
  assert.deepEqual(reportBody({ ref: "sonarr:5", kind: "tv", episodeIds: [501] }, "wrong", ""), { ref: "sonarr:5", reason: "wrong", note: "", episodeId: 501 });
  assert.deepEqual(reportBody({ ref: "sonarr:5", kind: "tv", episodeIds: [501, 502] }, "wrong", ""), { ref: "sonarr:5", reason: "wrong", note: "", episodeIds: [501, 502] });
});

test("sent note and daily limit in both languages, with the server's number", () => {
  assert.equal(sentText(TEXT.en, 3, 0), "3 episodes reported, as one report.");
  assert.equal(sentText(TEXT.en, 2, 1), "2 episodes reported, as one report. 1 was already reported.");
  assert.equal(sentText(TEXT.de, 3, 2), "3 Folgen gemeldet, als eine Meldung. 2 waren schon gemeldet.");
  assert.equal(limitText(TEXT.en, 5), "You have used your 5 reports for today. Try again tomorrow.");
  assert.equal(limitText(TEXT.de, 5), "Du hast deine 5 Meldungen für heute gebraucht. Morgen wieder.");
});

const page = createRequire(import.meta.url)("../../download-now/report-www/report.js");

test("which view: wide screens show both columns, phones start with the choice", () => {
  const { viewOf } = page;
  assert.equal(viewOf("", true), "both");
  assert.equal(viewOf("#bug", true), "both");
  assert.equal(viewOf("#title", true), "both");
  assert.equal(viewOf("", false), "choice");
  assert.equal(viewOf("#", false), "choice");
  assert.equal(viewOf("#title", false), "title");
  assert.equal(viewOf("#bug", false), "bug");
  assert.equal(viewOf("#r=0123456789ab", false), "status");
  assert.equal(viewOf("#r=0123456789ab", true), "status");
  assert.equal(viewOf("#nonsense", false), "choice");
});

test("bug status text and colour in both languages", () => {
  const { bugStatusInfo, TEXT, BUG_STATUSES } = page;
  assert.deepEqual(BUG_STATUSES, ["open", "progress", "fixed", "wontfix"]);
  for (const l of ["en", "de"]) for (const s of BUG_STATUSES) assert.ok(TEXT[l].bugStatus[s], `${l} ${s}`);
  assert.deepEqual(bugStatusInfo(TEXT.en, "fixed"), { text: "Fixed", cls: "ok" });
  assert.deepEqual(bugStatusInfo(TEXT.de, "progress"), { text: "In Arbeit", cls: "warn" });
  assert.equal(bugStatusInfo(TEXT.en, "wontfix").cls, "bad");
  assert.equal(bugStatusInfo(TEXT.en, "open").cls, "muted");
});

test("every text exists in both languages", () => {
  const { TEXT } = page;
  assert.deepEqual(Object.keys(TEXT.de).sort(), Object.keys(TEXT.en).sort());
  assert.deepEqual(Object.keys(TEXT.de.errors).sort(), Object.keys(TEXT.en.errors).sort());
});

test("bug body is trimmed, device optional", () => {
  const { bugBody } = page;
  assert.deepEqual(bugBody("  Skipping fails \n", "  Samsung TV "), { text: "Skipping fails", device: "Samsung TV" });
  assert.deepEqual(bugBody("x", ""), { text: "x", device: "" });
});

test("bug limit line", () => {
  const { bugLeftText, TEXT } = page;
  assert.equal(bugLeftText(TEXT.en, { admin: false, bugsLeft: 3, bugsDaily: 5 }), "You can send 3 more bug reports today.");
  assert.equal(bugLeftText(TEXT.en, { admin: false, bugsLeft: 0, bugsDaily: 5 }), "You have used your 5 bug reports for today. Try again tomorrow.");
  assert.equal(bugLeftText(TEXT.de, { admin: true, bugsLeft: null, bugsDaily: 5 }), "Admin: kein Tageslimit, du siehst alle Fehlermeldungen.");
});

test("?view= survives the login redirect (a #fragment does not)", () => {
  const { viewParam } = page;
  assert.equal(viewParam("?view=bug"), "#bug");
  assert.equal(viewParam("?view=title"), "#title");
  assert.equal(viewParam("?view=other"), null);
  assert.equal(viewParam(""), null);
});
