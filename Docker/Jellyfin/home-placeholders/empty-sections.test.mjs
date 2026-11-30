import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { JSDOM } from "jsdom";

const es = createRequire(import.meta.url)("./empty-sections.js");

const ENABLED = ["MyMedia", "ContinueWatching", "NextUp", "BecauseYouWatched", "HiddenGems", "MyList", "UpcomingMovies"];
const NAMES = { MyMedia: "My Media", ContinueWatching: "Continue Watching", NextUp: "Next Up", BecauseYouWatched: "Because You Watched", HiddenGems: "Hidden Gems", MyList: "My List", UpcomingMovies: "Upcoming Movies" };

function section(cls, order, items, hidden) {
  return `<div data-page="1" style="order:${order};" class="verticalSection ${cls}${hidden ? " hide" : ""}">` +
    `<div class="sectionTitleContainer sectionTitleContainer-cards padded-left"><h2 class="sectionTitle sectionTitle-cards">${cls}</h2></div>` +
    `<div is="emby-itemscontainer" class="itemsContainer">${"<div class=\"card\"></div>".repeat(items)}</div></div>`;
}

function home(inner) {
  const dom = new JSDOM(`<div class="homeSectionsContainer"><div id="hssLoadingIndicator" class="verticalSection" style="order: 2147000000;display:none;"></div>${inner}</div>`);
  return dom.window.document.querySelector(".homeSectionsContainer");
}

function order(c) {
  return [...c.children].filter((e) => e.id !== "hssLoadingIndicator" && !e.classList.contains("hide"))
    .map((e) => e.getAttribute("data-hss-placeholder") ? "_" + e.getAttribute("data-hss-placeholder") : e.classList[1]);
}

function full() {
  return section("MyMedia", 1, 2) + section("ContinueWatching", 2, 0, true) + section("NextUp", 3, 3) + section("HiddenGems", 8, 0, true) + section("MyList", 10, 1) + section("UpcomingMovies", 16, 0, true);
}

test("empty and missing sections get a placeholder in the configured order", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  assert.deepEqual(order(c), ["MyMedia", "_ContinueWatching", "NextUp", "_BecauseYouWatched", "_HiddenGems", "MyList", "_UpcomingMovies"]);
});

test("placeholder shows heading and the section hint", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  const p = c.querySelector('[data-hss-placeholder="ContinueWatching"]');
  assert.equal(p.querySelector("h2.sectionTitle.sectionTitle-cards").textContent, "Continue Watching");
  assert.equal(p.querySelector("[data-hss-hint]").textContent, "Nothing to continue — start something to see it here.");
  assert.ok(p.classList.contains("verticalSection"));
  assert.equal(p.style.order, "2");
});

test("missing section takes the order of its previous neighbour", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  assert.equal(c.querySelector('[data-hss-placeholder="BecauseYouWatched"]').style.order, "3");
});

test("non-empty sections get no placeholder", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  for (const id of ["MyMedia", "NextUp", "MyList"]) assert.equal(c.querySelector(`[data-hss-placeholder="${id}"]`), null, id);
});

test("multi-row section with one visible row counts as filled", () => {
  const c = home(section("BecauseYouWatched-Dark", 7, 2) + section("BecauseYouWatched-Heat", 7, 0, true));
  es.render(c, ["BecauseYouWatched"], NAMES, "en");
  assert.equal(c.querySelector("[data-hss-placeholder]"), null);
});

test("idempotent", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  const once = c.innerHTML;
  es.render(c, ENABLED, NAMES, "en");
  es.render(c, ENABLED, NAMES, "en");
  assert.equal(c.innerHTML, once);
  assert.equal(c.querySelectorAll('[data-hss-placeholder="HiddenGems"]').length, 1);
});

test("placeholder goes away when the real section fills later", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  const real = c.querySelector(".verticalSection.HiddenGems");
  real.querySelector(".itemsContainer").innerHTML = '<div class="card"></div>';
  real.classList.remove("hide");
  es.render(c, ENABLED, NAMES, "en");
  assert.equal(c.querySelector('[data-hss-placeholder="HiddenGems"]'), null);
});

test("missing section appearing later replaces its placeholder", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  c.insertAdjacentHTML("beforeend", section("BecauseYouWatched-Dark", 7, 2));
  es.render(c, ENABLED, NAMES, "en");
  assert.equal(c.querySelector('[data-hss-placeholder="BecauseYouWatched"]'), null);
});

test("german hints", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "de-CH");
  assert.equal(c.querySelector('[data-hss-placeholder="ContinueWatching"] [data-hss-hint]').textContent, "Nichts fortzusetzen – starte etwas, dann erscheint es hier.");
});

test("every hint has english and german, others generic", () => {
  for (const id of ["ContinueWatching", "NextUp", "BecauseYouWatched", "HiddenGems", "FinishTheseCollections", "RecentlyWatchedMovies", "RecentlyWatchedSeries", "UpcomingShows", "UpcomingMovies", "MyList", "CollectionsSection", "Studio"]) {
    assert.ok(es.hintFor(id, "en"), id);
    assert.ok(es.hintFor(id, "de"), id);
    assert.notEqual(es.hintFor(id, "en"), es.hintFor(id, "de"), id);
  }
  assert.equal(es.hintFor("MyMedia", "en"), "Nothing here yet.");
  assert.equal(es.hintFor("MyMedia", "de"), "Noch nichts hier.");
  assert.equal(es.hintFor("UpcomingMovies", "en"), "No films releasing in the next months.");
  assert.equal(es.hintFor("UpcomingShows", "en"), "No episodes airing in the next month.");
  assert.equal(es.hintFor("MyList", "en"), "Nothing here yet — mark films or series with ♥ to see them here.");
});

test("names are text, not html", () => {
  const c = home("");
  es.render(c, ["MyList"], { MyList: "<img src=x onerror=alert(1)>" }, "en");
  const p = c.querySelector('[data-hss-placeholder="MyList"]');
  assert.equal(p.querySelector("img"), null);
  assert.equal(p.querySelector("h2").textContent, "<img src=x onerror=alert(1)>");
});

test("missing name falls back to the section id", () => {
  const c = home("");
  es.render(c, ["Studio"], {}, "en");
  assert.equal(c.querySelector('[data-hss-placeholder="Studio"] h2').textContent, "Studio");
});

test("section removed from the config loses its placeholder", () => {
  const c = home(full());
  es.render(c, ENABLED, NAMES, "en");
  es.render(c, ["MyMedia"], NAMES, "en");
  assert.equal(c.querySelectorAll("[data-hss-placeholder]").length, 0);
});

test("names from the catalogue response", () => {
  assert.deepEqual(es.namesOf({ Items: [{ Section: "MyList", DisplayText: "Meine Liste" }, { Section: "x" }] }), { MyList: "Meine Liste" });
  assert.deepEqual(es.namesOf(null), {});
});

test("enabled list from the user settings response", () => {
  assert.deepEqual(es.enabledOf({ EnabledSections: ["A", "B"], DefaultEnabledSections: ["C"] }), ["A", "B"]);
  assert.deepEqual(es.enabledOf({}), []);
  assert.deepEqual(es.enabledOf(null), []);
  assert.deepEqual(es.enabledOf({ EnabledSections: ["A", 3, "<x>"] }), ["A"]);
});

test("start: without Home Screen Sections nothing happens", async () => {
  const dom = new JSDOM('<html><body><div class="homeSectionsContainer"><div class="verticalSection section0" data-page="1"></div></div></body></html>');
  const win = dom.window;
  let calls = 0;
  win.ApiClient = { getCurrentUserId: () => "u1", getUrl: () => { calls++; return ""; }, getJSON: () => Promise.resolve({}) };
  es.start(win);
  win.document.body.appendChild(win.document.createElement("div"));
  await new Promise((r) => setTimeout(r, 1500));
  assert.equal(calls, 0);
  assert.equal(win.document.querySelectorAll("[data-hss-placeholder]").length, 0);
  win.close();
});

function upcoming(texts) {
  const cards = texts.map((t) => `<div class="card upcoming-show-card"><div class="cardText cardText-first"><bdi><div class="itemAction textActionButton">Show</div></bdi></div>` +
    `<div class="cardText cardText-tertiary"><bdi><div class="itemAction textActionButton" title="${t}">${t}</div></bdi></div></div>`).join("");
  return home(`<div class="verticalSection UpcomingShows" data-page="1"><div class="itemsContainer">${cards}</div></div>`);
}

function dates(c) {
  return [...c.querySelectorAll(".cardText-tertiary .textActionButton")].map((e) => e.textContent);
}

const NOW = new Date(2026, 9, 27);

test("upcoming dates show weekday, day and month", () => {
  const c = upcoming(["2 Weeks, 1 Day - 11.11.2026", "3 Weeks, 1 Day - 18.11.2026"]);
  es.upcomingDates(c, "en-US", NOW);
  assert.deepEqual(dates(c), ["Wed 11 Nov", "Wed 18 Nov"]);
});

test("upcoming dates next year carry the year", () => {
  const c = upcoming(["2 Months - 04.01.2027"]);
  es.upcomingDates(c, "en", NOW);
  assert.deepEqual(dates(c), ["Mon 4 Jan 2027"]);
});

test("upcoming dates in german", () => {
  const c = upcoming(["2 Weeks, 1 Day - 11.11.2026"]);
  es.upcomingDates(c, "de-CH", NOW);
  assert.match(dates(c)[0], /^Mi.*11.*Nov/);
});

test("upcoming dates: idempotent, unknown text untouched, movies too", () => {
  const c = upcoming(["2 Weeks, 1 Day - 11.11.2026", "TBA"]);
  c.querySelector(".card").className = "card upcoming-movie-card";
  es.upcomingDates(c, "en", NOW);
  es.upcomingDates(c, "en", NOW);
  assert.deepEqual(dates(c), ["Wed 11 Nov", "TBA"]);
  assert.equal(c.querySelector(".cardText-tertiary .textActionButton").title, "2 Weeks, 1 Day - 11.11.2026");
});

function shows(list) {
  const cards = list.map(([name, ep, date]) => `<div class="card upcoming-show-card"><div class="cardText cardText-first"><bdi><div class="itemAction textActionButton" title="${name}">${name}</div></bdi></div>` +
    `<div class="cardText cardText-secondary"><bdi><div class="itemAction textActionButton" title="${ep}">${ep}</div></bdi></div>` +
    `<div class="cardText cardText-tertiary"><bdi><div class="itemAction textActionButton" title="${date}">${date}</div></bdi></div></div>`).join("");
  return home(`<div class="verticalSection UpcomingShows" data-page="1"><div class="itemsContainer">${cards}</div></div>`);
}

function visible(c) {
  return [...c.querySelectorAll(".upcoming-show-card")].filter((e) => e.style.display !== "none")
    .map((e) => [...e.querySelectorAll(".textActionButton")].map((t) => t.textContent).join(" | "));
}

test("upcoming shows: one card per series, the next episode's season and date", () => {
  const c = shows([["Rings", "S03E01 - TBA", "2 Weeks - 11.11.2026"], ["Rings", "S03E02 - TBA", "2 Weeks - 11.11.2026"], ["Frieren", "S02E05 - Title", "3 Weeks - 18.11.2026"], ["Rings", "S03E05 - TBA", "3 Weeks - 18.11.2026"]]);
  es.upcomingSeries(c);
  es.upcomingDates(c, "en", NOW);
  assert.deepEqual(visible(c), ["Rings | S03 | Wed 11 Nov", "Frieren | S02 | Wed 18 Nov"]);
});

test("upcoming shows: idempotent and movies untouched", () => {
  const c = shows([["Rings", "S03E01 - TBA", "x - 11.11.2026"], ["Rings", "S03E02 - TBA", "x - 11.11.2026"]]);
  c.querySelector(".itemsContainer").insertAdjacentHTML("beforeend", '<div class="card upcoming-movie-card"><div class="cardText cardText-first"><bdi><div class="itemAction textActionButton">Film</div></bdi></div></div><div class="card upcoming-movie-card"><div class="cardText cardText-first"><bdi><div class="itemAction textActionButton">Film</div></bdi></div></div>');
  es.upcomingSeries(c);
  es.upcomingSeries(c);
  assert.deepEqual(visible(c), ["Rings | S03 | x - 11.11.2026"]);
  assert.equal([...c.querySelectorAll(".upcoming-movie-card")].filter((e) => e.style.display !== "none").length, 2);
});

function prefsHome() {
  const sel = (n) => `<div class="selectContainer"><label>Home screen section ${n}</label><select is="emby-select" id="selectHomeSection${n}"></select></div>`;
  return new JSDOM(`<html><head></head><body><div class="homeScreenSettingsContainer"><form>` +
    `<div class="verticalSection"><label class="checkboxContainer"><input class="chkHidePlayedFromLatest" type="checkbox"/></label></div>` +
    `${[1, 2, 10].map(sel).join("")}<div class="selectContainer"><select class="selectLanding"></select></div></form></div></body></html>`);
}

test("lock: Jellyfin's own home section pickers are hidden, the rest of Settings → Home stays", () => {
  const dom = prefsHome();
  es.lockHomeSettings(dom.window.document);
  const hidden = [...dom.window.document.querySelectorAll(es.LOCKED_SELECTOR)];
  assert.deepEqual(hidden.map((e) => e.querySelector("select").id), ["selectHomeSection1", "selectHomeSection2", "selectHomeSection10"]);
  assert.match(dom.window.document.getElementById("hss-lock-style").textContent, /display:\s*none\s*!important/);
});

test("lock: style is added once", () => {
  const dom = prefsHome();
  es.lockHomeSettings(dom.window.document);
  es.lockHomeSettings(dom.window.document);
  assert.equal(dom.window.document.querySelectorAll("#hss-lock-style").length, 1);
});

test("start: locks the home settings even without Home Screen Sections on the page", () => {
  const dom = new JSDOM("<html><head></head><body></body></html>");
  es.start(dom.window);
  assert.equal(dom.window.document.querySelectorAll("#hss-lock-style").length, 1);
  dom.window.close();
});

test("because you watched says what the plugin needs", () => {
  assert.equal(es.hintFor("BecauseYouWatched", "en"), "Nothing here yet — finish a film to get recommendations.");
  assert.equal(es.hintFor("BecauseYouWatched", "de"), "Noch nichts hier – schau einen Film fertig, dann gibt es Empfehlungen.");
});

const RNOW = new Date("2026-10-27T22:00:00Z");
const daysAgo = (d) => d === null ? null : new Date(RNOW.getTime() - d * 86400000).toISOString();
const movie = (id, d, extra) => ({ Id: id, Name: "Film " + id, Type: "Movie", ServerId: "s1", ProductionYear: 2025, ImageTags: { Thumb: "t" + id }, UserData: { Played: true, LastPlayedDate: daysAgo(d) }, ...extra });
const episode = (series, d, season = 1, id) => ({ Id: id || "e" + series + d + "-" + season, Type: "Episode", SeriesId: series, ParentIndexNumber: season, UserData: { Played: true, LastPlayedDate: daysAgo(d) } });
const show = (id, unplayed, extra) => ({ Id: id, Name: "Show " + id, Type: "Series", ServerId: "s1", ImageTags: {}, BackdropImageTags: ["b" + id], UserData: { UnplayedItemCount: unplayed, Played: unplayed === 0 }, ...extra });
const boxset = (id, unplayed, count = 3) => ({ Id: id, Name: "Collection " + id, Type: "BoxSet", ServerId: "s1", ImageTags: { Primary: "p" + id }, RecursiveItemCount: count, UserData: { UnplayedItemCount: unplayed, Played: unplayed === 0 } });
const ids = (items) => items.map((i) => i.Id);

test("recent movies: played films by last play, newest first, last 60 days, at most 20", () => {
  assert.deepEqual(ids(es.pickMovies([movie("m1", 0.1), movie("m2", 10), movie("m3", 61), movie("m4", null), movie("m5", 59)], RNOW)), ["m1", "m2", "m5"]);
  assert.deepEqual(ids(es.pickMovies([movie("m2", 10), movie("m1", 0.1)], RNOW)), ["m1", "m2"]);
  assert.equal(es.pickMovies(Array.from({ length: 30 }, (_, i) => movie("m" + i, i)), RNOW).length, 20);
  assert.equal(es.RECENT_DAYS, 60);
  assert.equal(es.RECENT_LIMIT, 20);
});

test("recent series: candidates are series with a regular episode played in the last 60 days, newest play wins", () => {
  const c = es.seriesCandidates([episode("s1", 1), episode("s1", 5), episode("s2", 20), episode("s3", 70), episode("s4", 2, 0), episode("s5", null)], RNOW);
  assert.deepEqual(Object.keys(c).sort(), ["s1", "s2"]);
  assert.equal(c.s1, Date.parse(daysAgo(1)));
});

test("recent series: only series watched completely, one episode of The Boys is not enough", () => {
  const cand = es.seriesCandidates([episode("boys", 0.1), episode("done", 3)], RNOW);
  assert.deepEqual(ids(es.pickSeries([show("boys", 15), show("done", 0)], cand, [], [], RNOW)), ["done"]);
});

test("recent series: unwatched specials and unaired episodes do not count", () => {
  const cand = es.seriesCandidates([episode("a", 1), episode("b", 2), episode("c", 3)], RNOW);
  const left = [
    { Id: "x1", SeriesId: "a", ParentIndexNumber: 0 }, { Id: "x2", SeriesId: "a", ParentIndexNumber: 0 },
    { Id: "x3", SeriesId: "b", ParentIndexNumber: 3 },
    { Id: "x3", SeriesId: "b", ParentIndexNumber: 3 },
    { Id: "x4", SeriesId: "c", ParentIndexNumber: 0 }
  ];
  assert.deepEqual(ids(es.pickSeries([show("a", 2), show("b", 1), show("c", 2)], cand, left, [], RNOW)), ["a", "b"]);
});

test("recent series: complete collections join the row by their last film play, newest first, at most 20", () => {
  const cand = es.seriesCandidates([episode("s1", 5), episode("s2", 1)], RNOW);
  const cols = [{ item: boxset("c1", 0), at: Date.parse(daysAgo(3)) }, { item: boxset("c2", 0), at: Date.parse(daysAgo(61)) }];
  assert.deepEqual(ids(es.pickSeries([show("s1", 0), show("s2", 0)], cand, [], cols, RNOW)), ["s2", "c1", "s1"]);
  const many = Array.from({ length: 25 }, (_, i) => "s" + i);
  const manyCand = es.seriesCandidates(many.map((s, i) => episode(s, i)), RNOW);
  assert.equal(es.pickSeries(many.map((s) => show(s, 0)), manyCand, [], [], RNOW).length, 20);
});

test("recent series: a series missing from the answer is left out", () => {
  const cand = es.seriesCandidates([episode("gone", 1)], RNOW);
  assert.deepEqual(es.pickSeries([], cand, [], [], RNOW), []);
});

test("recent: collection is complete when every film is played", () => {
  assert.equal(es.completeCollection(boxset("c", 0)), true);
  assert.equal(es.completeCollection(boxset("c", 1)), false);
  assert.equal(es.completeCollection(boxset("c", 0, 0)), false);
  assert.equal(es.completeCollection({ Id: "c", Type: "BoxSet" }), false);
});

test("recent: both rows sit right after Recently Added Shows, films first, else at the end", () => {
  assert.deepEqual(es.withRecent(["NextUp", "RecentlyAddedShows", "BecauseYouWatched"]), ["NextUp", "RecentlyAddedShows", "RecentlyWatchedMovies", "RecentlyWatchedSeries", "BecauseYouWatched"]);
  assert.deepEqual(es.withRecent(["NextUp", "MyList"]), ["NextUp", "MyList", "RecentlyWatchedMovies", "RecentlyWatchedSeries"]);
  assert.deepEqual(es.withRecent(["RecentlyAddedShows", "RecentlyWatchedMovies", "RecentlyWatchedSeries"]), ["RecentlyAddedShows", "RecentlyWatchedMovies", "RecentlyWatchedSeries"]);
});

test("recent: names and hints in english and german", () => {
  assert.equal(es.recentName("RecentlyWatchedMovies", "en"), "Recently Watched Movies");
  assert.equal(es.recentName("RecentlyWatchedMovies", "de-CH"), "Kürzlich angesehene Filme");
  assert.equal(es.recentName("RecentlyWatchedSeries", "en"), "Recently Watched TV Series & Collections");
  assert.equal(es.recentName("RecentlyWatchedSeries", "de"), "Kürzlich angesehene Serien & Filmreihen");
  assert.equal(es.hintFor("RecentlyWatchedMovies", "en"), "Nothing here yet — films you finish show up here.");
  assert.equal(es.hintFor("RecentlyWatchedMovies", "de"), "Noch nichts hier – Filme, die du fertig schaust, erscheinen hier.");
  assert.equal(es.hintFor("RecentlyWatchedSeries", "en"), "Nothing here yet — series you finish completely and complete film collections show up here.");
  assert.equal(es.hintFor("RecentlyWatchedSeries", "de"), "Noch nichts hier – Serien, die du ganz fertig schaust, und komplett geschaute Filmreihen erscheinen hier.");
});

const fakeApi = { getScaledImageUrl: (id, o) => `https://jf.example.com/Items/${id}/Images/${o.type}?tag=${o.tag}&fillWidth=${o.fillWidth}` };
const MOV = "RecentlyWatchedMovies";
const SER = "RecentlyWatchedSeries";

test("recent: cards link to the item, show name and year, use the thumb, names are text", () => {
  const c = home(section("RecentlyAddedShows", 6, 0, true));
  es.syncRecent(c, MOV, [movie("m1", 0, { Name: "<b>Sirāt</b>" })], "Recently Watched Movies", fakeApi);
  es.syncRecent(c, SER, [show("s1", 0, { ProductionYear: 2019 }), boxset("c1", 0)], "Recently Watched TV Series & Collections", fakeApi);
  const sec = c.querySelector(".verticalSection.RecentlyWatchedMovies[data-hss-client]");
  assert.equal(sec.querySelector("h2.sectionTitle").textContent, "Recently Watched Movies");
  const card = sec.querySelector(".itemsContainer > .card");
  assert.equal(card.getAttribute("data-id"), "m1");
  assert.equal(card.getAttribute("data-type"), "Movie");
  assert.equal(card.getAttribute("data-serverid"), "s1");
  assert.equal(card.querySelector("a.cardImageContainer").getAttribute("href"), "#/details?id=m1&serverId=s1");
  assert.match(card.querySelector(".cardImageContainer").style.backgroundImage, /Images\/Thumb\?tag=tm1/);
  assert.equal(card.querySelector(".cardText-first bdi").textContent, "<b>Sirāt</b>");
  assert.equal(card.querySelector("b"), null);
  assert.equal(card.querySelector(".cardText-secondary bdi").textContent, "2025");
  assert.ok(card.querySelector('[data-action="resume"]'));
  const cards = c.querySelectorAll(".verticalSection.RecentlyWatchedSeries .itemsContainer > .card");
  assert.deepEqual([...cards].map((e) => [e.getAttribute("data-type"), e.getAttribute("data-isfolder")]), [["Series", "true"], ["BoxSet", "true"]]);
  assert.match(cards[0].querySelector(".cardImageContainer").style.backgroundImage, /Images\/Backdrop\?tag=bs1/);
  assert.match(cards[1].querySelector(".cardImageContainer").style.backgroundImage, /Images\/Primary\?tag=pc1/);
});

test("recent: TV layout gets focusable button cards like Jellyfin's own", () => {
  const c = home("");
  c.ownerDocument.documentElement.classList.add("layout-tv");
  es.syncRecent(c, MOV, [movie("m1", 0)], "Recently Watched Movies", fakeApi);
  const card = c.querySelector(".RecentlyWatchedMovies .card");
  assert.equal(card.tagName, "BUTTON");
  assert.equal(card.getAttribute("data-action"), "link");
  assert.ok(card.classList.contains("itemAction") && card.classList.contains("show-focus"));
  assert.equal(card.querySelector("a"), null);
});

test("recent: no items = no row (placeholder instead), same items = untouched, rows independent", () => {
  const c = home("");
  es.syncRecent(c, MOV, [movie("m1", 0)], "Recently Watched Movies", fakeApi);
  es.syncRecent(c, SER, [show("s1", 0)], "Series", fakeApi);
  const first = c.querySelector(".RecentlyWatchedMovies");
  es.syncRecent(c, MOV, [movie("m1", 0)], "Recently Watched Movies", fakeApi);
  assert.equal(c.querySelector(".RecentlyWatchedMovies"), first);
  es.syncRecent(c, MOV, [], "Recently Watched Movies", fakeApi);
  assert.equal(c.querySelector(".RecentlyWatchedMovies"), null);
  assert.ok(c.querySelector(".RecentlyWatchedSeries"));
});

const RNAMES = { NextUp: "Next Up", RecentlyAddedShows: "Recently Added Shows", BecauseYouWatched: "Because You Watched", RecentlyWatchedMovies: "Recently Watched Movies", RecentlyWatchedSeries: "Recently Watched TV Series & Collections" };

test("recent: render places both rows right after Recently Added Shows, empty = placeholder with hint", () => {
  const enabled = es.withRecent(["NextUp", "RecentlyAddedShows", "BecauseYouWatched"]);
  const c = home(section("NextUp", 3, 1) + section("RecentlyAddedShows", 6, 0, true) + section("BecauseYouWatched-x", 7, 2));
  es.syncRecent(c, MOV, [movie("m1", 0)], RNAMES[MOV], fakeApi);
  es.render(c, enabled, RNAMES, "en");
  assert.deepEqual(order(c), ["NextUp", "_RecentlyAddedShows", MOV, "_" + SER, "BecauseYouWatched-x"]);
  assert.equal(c.querySelector("." + MOV).style.order, "6");
  assert.equal(c.querySelector(`[data-hss-placeholder="${SER}"] [data-hss-hint]`).textContent, "Nothing here yet — series you finish completely and complete film collections show up here.");
  es.syncRecent(c, MOV, [], RNAMES[MOV], fakeApi);
  es.syncRecent(c, SER, [show("s1", 0)], RNAMES[SER], fakeApi);
  es.render(c, enabled, RNAMES, "en");
  assert.deepEqual(order(c), ["NextUp", "_RecentlyAddedShows", "_" + MOV, SER, "BecauseYouWatched-x"]);
});

test("recent: a new row is inserted where its placeholder is, so Jellyfin's scroller is attached once", () => {
  const enabled = es.withRecent(["NextUp", "RecentlyAddedShows", "BecauseYouWatched"]);
  const c = home(section("NextUp", 3, 1) + section("RecentlyAddedShows", 6, 0, true) + section("BecauseYouWatched-x", 7, 2));
  es.render(c, enabled, {}, "en");
  const moved = [];
  new c.ownerDocument.defaultView.MutationObserver((ms) => ms.forEach((m) => m.removedNodes.forEach((n) => n.classList && /^RecentlyWatched/.test(n.classList[1]) && moved.push(n)))).observe(c, { childList: true });
  es.syncRecent(c, MOV, [movie("m1", 0)], "Movies", fakeApi);
  es.syncRecent(c, SER, [show("s1", 0)], "Series", fakeApi);
  assert.equal(c.querySelector("." + MOV).nextSibling, c.querySelector(`[data-hss-placeholder="${MOV}"]`));
  es.render(c, enabled, {}, "en");
  assert.deepEqual(order(c), ["NextUp", "_RecentlyAddedShows", MOV, SER, "BecauseYouWatched-x"]);
  return new Promise((r) => setTimeout(r, 0)).then(() => assert.equal(moved.length, 0));
});

function recordingApi(answer) {
  const calls = [];
  return {
    calls,
    getUrl: (p, q) => { calls.push([p, q]); return p + "?" + new URLSearchParams(q); },
    getJSON: (u) => Promise.resolve({ Items: answer(u) || [] })
  };
}

test("recent: loads both rows with batched queries", async () => {
  const api = recordingApi((u) => {
    const q = new URLSearchParams(u.split("?")[1]);
    if (q.get("IncludeItemTypes") === "Movie") return [movie("m1", 0)];
    if (q.get("IncludeItemTypes") === "Episode" && q.get("IsPlayed") === "true") return [episode("boys", 0.05), episode("done", 2), episode("spec", 4)];
    if (q.get("IncludeItemTypes") === "BoxSet") return [boxset("c1", 0), boxset("c2", 2)];
    if (q.get("Ids")) return [show("boys", 15), show("done", 0), show("spec", 1)];
    if (q.get("ParentIndexNumber") === "0") return [{ Id: "x1", SeriesId: "spec", ParentIndexNumber: 0 }];
    if (q.get("IsUnaired") === "true") return [];
    if (q.get("ParentId") === "c1") return [movie("m7", 1)];
    return null;
  });
  const rows = await es.loadRecent(api, "u1", RNOW);
  assert.deepEqual(ids(rows[MOV]), ["m1"]);
  assert.deepEqual(ids(rows[SER]), ["c1", "done", "spec"]);
  const qs = api.calls.map(([p, q]) => { assert.equal(p, "Users/u1/Items"); return q; });
  assert.equal(qs.length, 7);
  const series = qs.filter((q) => q.Ids);
  assert.equal(series.length, 1);
  assert.deepEqual(series[0].Ids.split(",").sort(), ["boys", "done", "spec"]);
  assert.equal(qs.filter((q) => q.ParentId).length, 1);
  for (const q of qs.filter((q) => q.IncludeItemTypes === "Movie" || (q.IncludeItemTypes === "Episode" && q.IsPlayed === true))) {
    assert.equal(q.SortBy, "DatePlayed");
    assert.equal(q.SortOrder, "Descending");
    assert.equal(q.Recursive, true);
  }
  for (const q of qs.filter((q) => q.IsPlayed === false)) assert.equal(q.ExcludeLocationTypes, "Virtual");
});

test("recent: nothing played = only the three base queries", async () => {
  const api = recordingApi(() => []);
  const rows = await es.loadRecent(api, "u1", RNOW);
  assert.deepEqual(rows, { [MOV]: [], [SER]: [] });
  assert.equal(api.calls.length, 3);
});

test("recent: all candidate series without unwatched episodes = no specials or unaired queries", async () => {
  const api = recordingApi((u) => {
    const q = new URLSearchParams(u.split("?")[1]);
    if (q.get("IncludeItemTypes") === "Episode") return [episode("done", 2)];
    if (q.get("Ids")) return [show("done", 0)];
    return null;
  });
  const rows = await es.loadRecent(api, "u1", RNOW);
  assert.deepEqual(ids(rows[SER]), ["done"]);
  assert.equal(api.calls.length, 4);
});

test("start: fetches settings, names and rows, then renders after the page settles", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>');
  const win = dom.window;
  const urls = [];
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = {
    getCurrentUserId: () => "u1",
    getUrl: (p, q) => { urls.push(p); return p + "?" + new URLSearchParams(q); },
    getJSON: (u) => Promise.resolve(u.startsWith("ModularHomeViews/UserSettings")
      ? { EnabledSections: ["MyMedia", "NextUp"] }
      : u.startsWith("Users/") ? { Items: [] }
      : { Items: [{ Section: "MyMedia", DisplayText: "My Media" }, { Section: "NextUp", DisplayText: "Next Up" }] })
  };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("MyMedia", 1, 2) + section("NextUp", 3, 0, true);
  await new Promise((r) => setTimeout(r, 1500));
  assert.deepEqual(urls.sort(), ["ModularHomeViews/Sections", "ModularHomeViews/UserSettings", "UserViews", ...Array(5).fill("Users/u1/Items")]);
  assert.equal(c.querySelector('[data-hss-placeholder="NextUp"] h2').textContent, "Next Up");
  assert.equal(c.querySelector('[data-hss-placeholder="RecentlyWatchedMovies"] h2').textContent, "Recently Watched Movies");
  assert.equal(c.querySelector('[data-hss-placeholder="RecentlyWatchedSeries"] h2').textContent, "Recently Watched TV Series & Collections");
  assert.equal(c.querySelector('[data-hss-placeholder="DiscoverNetworks"] h2').textContent, "Networks");
  assert.equal(c.querySelectorAll("[data-hss-placeholder]").length, 7);
  win.close();
});

test("start: a ticking clock (TV layout) does not hold the run back", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="currentTimeText"></div><div class="homeSectionsContainer"></div></body></html>');
  const win = dom.window;
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = {
    getCurrentUserId: () => "u1",
    getUrl: (p, q) => p + "?" + new URLSearchParams(q),
    getJSON: (u) => Promise.resolve(u.startsWith("ModularHomeViews/UserSettings") ? { EnabledSections: ["NextUp"] }
      : u.startsWith("Users/") ? { Items: [] } : { Items: [{ Section: "NextUp", DisplayText: "Next Up" }] })
  };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("NextUp", 3, 0, true);
  const clock = win.document.querySelector(".currentTimeText");
  const tick = setInterval(() => { clock.textContent = String(Date.now()); }, 400);
  await new Promise((r) => setTimeout(r, 3200));
  clearInterval(tick);
  assert.ok(c.querySelector('[data-hss-placeholder="NextUp"]'));
  win.close();
});

const STU = "DiscoverStudios";
const NET = "DiscoverNetworks";
const MGEN = "DiscoverMovieGenres";
const SGEN = "DiscoverSeriesGenres";
const pair = (n) => ({ Name: n, Id: "id-" + n });
const film = (id, studios, genres, rating, backdrop = true) => ({ Id: id, Name: "Film " + id, Type: "Movie", ServerId: "s1", CommunityRating: rating, Studios: studios.map(pair), GenreItems: genres.map(pair), BackdropImageTags: backdrop ? ["b" + id] : [] });
const series = (id, studios, genres, rating) => ({ ...film(id, studios, genres, rating), Name: "Show " + id, Type: "Series" });
const VIEWS = [{ Id: "lib-m", CollectionType: "movies" }, { Id: "lib-s", CollectionType: "tvshows" }, { Id: "lib-c", CollectionType: "boxsets" }];

test("discover: the four rows sit after By Studio, else at the end", () => {
  assert.deepEqual(es.withDiscover(["CollectionsSection", "Studio", "UpcomingShows"]), ["CollectionsSection", "Studio", STU, NET, MGEN, SGEN, "UpcomingShows"]);
  assert.deepEqual(es.withDiscover(["NextUp"]), ["NextUp", STU, NET, MGEN, SGEN]);
  assert.deepEqual(es.withDiscover(["Studio", STU, NET, MGEN, SGEN]), ["Studio", STU, NET, MGEN, SGEN]);
});

test("discover: german and english names and hints", () => {
  assert.deepEqual([STU, NET, MGEN, SGEN].map((id) => es.discoverName(id, "de-CH")), ["Studios", "Sender", "Film-Genres", "Serien-Genres"]);
  assert.deepEqual([STU, NET, MGEN, SGEN].map((id) => es.discoverName(id, "en")), ["Studios", "Networks", "Movie Genres", "Series Genres"]);
  for (const id of [STU, NET, MGEN, SGEN]) assert.notEqual(es.hintFor(id, "en"), es.hintFor(id, "de"), id);
});

test("discover: studios and genres by item count, most first, ties by name, at most 20", () => {
  const items = [film("a", ["Pixar", "Disney"], ["Comedy"]), film("b", ["Disney"], ["Drama", "Comedy"]), film("c", ["A24"], ["Drama"])];
  assert.deepEqual(es.countBy(items, "Studios").map((s) => [s.Name, s.count]), [["Disney", 2], ["A24", 1], ["Pixar", 1]]);
  assert.deepEqual(es.countBy(items, "GenreItems").map((s) => s.Id), ["id-Comedy", "id-Drama"]);
  const many = Array.from({ length: 30 }, (_, i) => film("f" + i, ["S" + i], []));
  assert.equal(es.countBy(many, "Studios").length, 20);
  assert.equal(es.DISCOVER_LIMIT, 20);
});

const WB = { name: "Warner Bros.", ids: ["id-Warner Bros. Pictures", "id-Warner Bros. Entertainment"] };
const DIS = { name: "Walt Disney", ids: ["id-Walt Disney Pictures"] };
const PIX = { name: "Pixar", ids: ["id-Pixar"] };

test("one card per title: each title counts only for its first (biggest) studio, others and unlisted studios get nothing", () => {
  const items = [film("hp1", ["Heyday Films", "Warner Bros. Pictures", "1492 Pictures"], []), film("hp2", ["Warner Bros. Entertainment"], []),
    film("toy", ["Pixar", "Walt Disney Pictures"], []), film("up", ["Pixar"], []), film("indie", ["Small Films"], [])];
  const cards = es.assignCards(items, [WB, DIS, PIX]);
  assert.deepEqual(cards.map((c) => [c.name, c.items]), [["Warner Bros.", ["hp1", "hp2"]], ["Walt Disney", ["toy"]], ["Pixar", ["up"]]]);
  assert.deepEqual(cards[0].ids, WB.ids);
});

test("one card per title: most titles first, ties in list order, at most 20, no list = no cards", () => {
  const items = [film("a", ["Pixar"], []), film("b", ["Pixar"], []), film("c", ["Walt Disney Pictures"], []), film("d", ["Warner Bros. Pictures"], [])];
  assert.deepEqual(es.assignCards(items, [WB, DIS, PIX]).map((c) => c.name), ["Pixar", "Warner Bros.", "Walt Disney"]);
  const many = Array.from({ length: 30 }, (_, i) => ({ name: "S" + i, ids: ["id-S" + i] }));
  assert.equal(es.assignCards(many.map((g, i) => film("f" + i, ["S" + i], [])), many).length, 20);
  assert.deepEqual(es.assignCards(items, undefined), []);
  assert.deepEqual(es.assignCards(items, ["id-Pixar"]).map((c) => [c.name, c.items]), [[null, ["a", "b"]]]);
});

test("one card per title: a smaller studio needs its minimum of titles (studio-logos.py min), the majors one", () => {
  const items = [film("a", ["A24"], []), film("b", ["Pixar"], []), film("c", ["Neon"], []), film("d", ["Neon"], [])];
  const cards = es.assignCards(items, [{ name: "Pixar", ids: ["id-Pixar"] }, { name: "A24", ids: ["id-A24"], min: 2 }, { name: "Neon", ids: ["id-Neon"], min: 2 }]);
  assert.deepEqual(cards.map((c) => [c.name, c.items.length]), [["Neon", 2], ["Pixar", 1]]);
});

test("discover: each genre's backdrop is its best rated title with a backdrop, a different one per genre where possible", () => {
  const items = [film("top", [], ["Action", "Comedy"], 8.5), film("mid", [], ["Comedy"], 7.0), film("nob", [], ["Comedy"], 9.9, false), film("low", [], ["Action"], 5.0)];
  const genres = es.countBy(items, "GenreItems");
  const picks = es.pickBackdrops(genres, items);
  assert.deepEqual(picks["id-Comedy"], { Id: "top", tag: "btop" });
  assert.deepEqual(picks["id-Action"], { Id: "low", tag: "blow" });
  const alone = es.pickBackdrops(es.countBy([film("one", [], ["Drama", "Crime"], 7)], "GenreItems"), [film("one", [], ["Drama", "Crime"], 7)]);
  assert.deepEqual(alone["id-Crime"], { Id: "one", tag: "bone" });
  assert.equal(es.pickBackdrops(es.countBy([film("n", [], ["War"], 7, false)], "GenreItems"), [film("n", [], ["War"], 7, false)])["id-War"], undefined);
});

test("discover: genre colours are fixed per genre, german names too, unknown ones still get one", () => {
  assert.deepEqual(es.genreColors("Action"), es.genreColors("action"));
  assert.deepEqual(es.genreColors("Komödie"), es.genreColors("Comedy"));
  assert.notDeepEqual(es.genreColors("Comedy"), es.genreColors("Drama"));
  const odd = es.genreColors("Zzz Unknown");
  assert.equal(odd.length, 2);
  assert.deepEqual(es.genreColors("Zzz Unknown"), odd);
  for (const c of [...es.genreColors("Horror"), ...odd]) assert.match(c, /^#[0-9a-f]{6}$/);
});

function discoverApi(movies, shows, logos, views = VIEWS) {
  const calls = [];
  return {
    calls,
    getUrl: (p, q) => { calls.push([p, q]); return p + "?" + new URLSearchParams(q); },
    getJSON: (u) => {
      const [p, qs] = u.split("?");
      const q = new URLSearchParams(qs);
      if (p === "UserViews") return Promise.resolve({ Items: views });
      if (q.get("Ids")) return Promise.resolve({ Items: q.get("Ids").split(",").filter((id) => logos[id]).map((id) => ({ Id: id, Type: "Studio", ImageTags: { Logo: logos[id] } })) });
      return Promise.resolve({ Items: q.get("IncludeItemTypes") === "Movie" ? movies : shows });
    }
  };
}

test("discover: loads four rows with the user's session in four requests, logos by tag, libraries as parent", async () => {
  const movies = [film("a", ["Walt Disney Pictures", "Pixar"], ["Comedy"], 8), film("b", ["Walt Disney Pictures"], ["Drama"], 7), film("c", ["Pixar"], ["Drama"], 7), film("d", ["Warner Bros. Entertainment"], ["Drama"], 7)];
  const shows = [series("x", ["Prime Video", "Amazon Studios"], ["Drama"], 8.4)];
  const api = discoverApi(movies, shows, { "id-Walt Disney Pictures": "L1", "id-Prime Video": "L2", "id-Warner Bros. Entertainment": "L3" });
  const rows = await es.loadDiscover(api, "u1", { studios: [WB, DIS, PIX], networks: [{ name: "Prime Video", ids: ["id-Prime Video"] }] });
  assert.deepEqual(rows[STU].map((c) => [c.Id, c.Name, c.Type, c.ParentId, c.logo, c.items]), [
    ["id-Walt Disney Pictures", "Walt Disney", "Studio", "lib-m", "L1", ["a", "b"]], ["id-Warner Bros. Entertainment", "Warner Bros.", "Studio", "lib-m", "L3", ["d"]], ["id-Pixar", "Pixar", "Studio", "lib-m", null, ["c"]]]);
  assert.deepEqual(rows[NET].map((c) => [c.Name, c.ParentId, c.logo, c.items]), [["Prime Video", "lib-s", "L2", ["x"]]]);
  assert.deepEqual(rows[MGEN].map((c) => [c.Name, c.Type, c.ParentId, c.backdrop.Id]), [["Drama", "Genre", "lib-m", "b"], ["Comedy", "Genre", "lib-m", "a"]]);
  assert.deepEqual(rows[SGEN].map((c) => [c.Name, c.ParentId, c.backdrop.Id]), [["Drama", "lib-s", "x"]]);
  assert.equal(rows[STU][0].ServerId, "s1");
  assert.equal(api.calls.length, 4);
  const items = api.calls.filter(([p]) => p === "Users/u1/Items").map(([, q]) => q);
  for (const q of items.filter((q) => q.IncludeItemTypes)) {
    assert.equal(q.Recursive, true);
    assert.equal(q.Fields, "Studios,Genres");
    assert.equal(q.EnableUserData, false);
  }
  assert.deepEqual(items.find((q) => q.Ids).Ids.split(",").sort(), ["id-Pixar", "id-Prime Video", "id-Walt Disney Pictures", "id-Warner Bros. Entertainment", "id-Warner Bros. Pictures"]);
  assert.equal(api.calls.find(([p]) => p === "UserViews")[1].userId, "u1");
});

test("discover: trending placeholders (window.HssTrendingHide items) count for no studio, network or genre", async () => {
  const api = discoverApi([film("a", ["Pixar"], ["Comedy"], 8), film("ph1", ["Pixar"], ["Horror"], 9)], [series("ph2", ["HBO"], ["Western"], 9)], {});
  const rows = await es.loadDiscover(api, "u1", { studios: [PIX], networks: [{ name: "HBO", ids: ["id-HBO"] }], hide: { lib: ["l1", "l2"], items: ["ph1", "ph2"] } });
  assert.deepEqual(rows[STU].map((c) => c.items), [["a"]]);
  assert.deepEqual(rows[NET], []);
  assert.deepEqual(rows[MGEN].map((c) => c.Name), ["Comedy"]);
  assert.deepEqual(rows[SGEN], []);
});

test("discover: no networks list = empty Networks row, two movie libraries = no parent filter, empty library = three requests", async () => {
  const api = discoverApi([film("a", ["Walt Disney Pictures"], ["Comedy"], 8)], [series("x", ["HBO"], ["Drama"], 8)], {}, [...VIEWS, { Id: "lib-m2", CollectionType: "movies" }]);
  const rows = await es.loadDiscover(api, "u1", { studios: [DIS] });
  assert.deepEqual(rows[NET], []);
  assert.equal(rows[STU][0].ParentId, null);
  assert.equal(rows[SGEN][0].ParentId, "lib-s");
  const empty = discoverApi([], [], {});
  const none = await es.loadDiscover(empty, "u1", { studios: [DIS], networks: [] });
  assert.deepEqual(none, { [STU]: [], [NET]: [], [MGEN]: [], [SGEN]: [] });
  assert.equal(empty.calls.length, 3);
});

test("discover: studio cards show the logo on a dark card, else the name, and the title count; they open their own list, not Jellyfin's studio page", () => {
  const c = home(section("Studio", 15, 1));
  const cards = [{ Id: "st1", Name: "Disney", Type: "Studio", ServerId: "s1", ParentId: "lib-m", logo: "L1", items: ["m1", "m2"] }, { Id: "st2", Name: "<b>Pixar</b>", Type: "Studio", ServerId: "s1", ParentId: null, logo: null, items: ["m3"] }];
  es.syncDiscover(c, STU, cards, "Studios", fakeApi);
  const sec = c.querySelector(".verticalSection.DiscoverStudios[data-hss-client]");
  assert.equal(sec.querySelector("h2").textContent, "Studios");
  const [a, b] = sec.querySelectorAll(".itemsContainer > .card");
  assert.ok(a.classList.contains("hssStudioCard"));
  assert.equal(a.getAttribute("data-id"), "st1");
  assert.equal(a.getAttribute("data-type"), "Studio");
  assert.equal(a.getAttribute("data-parentid"), "lib-m");
  assert.equal(a.getAttribute("aria-label"), "Disney");
  assert.equal(a.querySelector(".itemAction, [data-action], a"), null);
  assert.equal(a.querySelector(".cardImageContainer.hssOpen").getAttribute("role"), "button");
  assert.equal(a.getAttribute("data-hss-items"), "m1,m2");
  assert.equal(a.querySelector(".hssCount").textContent, "2");
  assert.match(a.querySelector(".hssLogo").style.backgroundImage, /Items\/st1\/Images\/Logo\?tag=L1/);
  assert.equal(a.querySelector(".hssName"), null);
  assert.equal(b.querySelector(".hssLogo"), null);
  assert.equal(b.querySelector(".hssName").textContent, "<b>Pixar</b>");
  assert.equal(b.querySelector("b"), null);
  assert.equal(b.querySelector(".hssCount").textContent, "1");
});

test("discover: genre cards are the name over a duotone backdrop in the genre's colours and link to the genre in its library", () => {
  const c = home("");
  es.syncDiscover(c, MGEN, [{ Id: "g1", Name: "Comedy", Type: "Genre", ServerId: "s1", ParentId: "lib-m", backdrop: { Id: "a", tag: "ba" } }, { Id: "g2", Name: "War", Type: "Genre", ServerId: "s1", ParentId: "lib-m", backdrop: null }], "Movie Genres", fakeApi);
  const [g, w] = c.querySelectorAll(".DiscoverMovieGenres .itemsContainer > .card");
  assert.ok(g.classList.contains("hssGenreCard"));
  assert.equal(g.getAttribute("data-type"), "Genre");
  assert.equal(g.querySelector("a.cardImageContainer").getAttribute("href"), "#/list?genreId=g1&serverId=s1&parentId=lib-m");
  assert.equal(g.querySelector(".hssGenreName").textContent, "Comedy");
  assert.equal(g.querySelector(".hssDuo .hssGenreName"), null, "the name stays bright: outside the dimmed duotone");
  assert.match(g.querySelector(".hssDuoImg").style.backgroundImage, /Items\/a\/Images\/Backdrop\?tag=ba/);
  const [dark, light] = es.genreColors("Comedy");
  assert.equal(g.querySelector(".hssDuo").style.getPropertyValue("--hss-dark"), dark);
  assert.equal(g.querySelector(".hssDuo").style.getPropertyValue("--hss-light"), light);
  assert.equal(w.querySelector(".hssDuoImg"), null);
  assert.equal(w.querySelector(".hssGenreName").textContent, "War");
});

test("discover: TV layout gets focusable button cards; genres open Jellyfin's list, studios and networks their own", () => {
  const dom = new JSDOM('<html class="layout-tv"><body><div class="homeSectionsContainer"></div></body></html>');
  const c = dom.window.document.querySelector(".homeSectionsContainer");
  es.syncDiscover(c, NET, [{ Id: "n1", Name: "HBO", Type: "Studio", ServerId: "s1", ParentId: "lib-s", logo: "L", items: ["x"] }], "Networks", fakeApi);
  es.syncDiscover(c, MGEN, [{ Id: "g1", Name: "Comedy", Type: "Genre", ServerId: "s1", ParentId: "lib-m", backdrop: null }], "Movie Genres", fakeApi);
  const card = c.querySelector(".DiscoverNetworks .card");
  assert.equal(card.tagName, "BUTTON");
  assert.ok(card.classList.contains("hssOpen"));
  assert.ok(card.classList.contains("show-focus"));
  assert.equal(card.classList.contains("itemAction"), false);
  assert.equal(card.hasAttribute("data-action"), false);
  assert.equal(card.querySelector("a"), null);
  const genre = c.querySelector(".DiscoverMovieGenres .card");
  assert.equal(genre.tagName, "BUTTON");
  assert.equal(genre.getAttribute("data-action"), "link");
  assert.ok(genre.classList.contains("itemAction"));
});

test("discover: same cards = untouched, no cards = no row", () => {
  const c = home("");
  const cards = [{ Id: "st1", Name: "Disney", Type: "Studio", ServerId: "s1", ParentId: null, logo: "L1", items: ["m1"] }];
  es.syncDiscover(c, STU, cards, "Studios", fakeApi);
  const sec = c.querySelector(".DiscoverStudios");
  const card = sec.querySelector(".card");
  es.syncDiscover(c, STU, cards, "Studios", fakeApi);
  assert.equal(sec.querySelector(".card"), card);
  es.syncDiscover(c, STU, [{ ...cards[0], logo: "L2" }], "Studios", fakeApi);
  assert.notEqual(sec.querySelector(".card"), card);
  const again = sec.querySelector(".card");
  es.syncDiscover(c, STU, [{ ...cards[0], logo: "L2", items: ["m1", "m2"] }], "Studios", fakeApi);
  assert.notEqual(sec.querySelector(".card"), again);
  es.syncDiscover(c, STU, [], "Studios", fakeApi);
  assert.equal(c.querySelector(".DiscoverStudios"), null);
});

test("home styles: discover cards and the My List heart, added once", () => {
  const dom = new JSDOM("<html><head></head><body></body></html>");
  es.homeStyles(dom.window.document);
  es.homeStyles(dom.window.document);
  const all = dom.window.document.querySelectorAll("#hss-home-style");
  assert.equal(all.length, 1);
  const css = all[0].textContent;
  assert.match(css, /\.hssStudioCard/);
  assert.match(css, /mix-blend-mode:\s*multiply/);
  assert.match(css, /mix-blend-mode:\s*lighten/);
  assert.match(css, /\.hssDuo \{[^}]*filter: brightness\(0\.8\)/);
  assert.match(css, /\.verticalSection\.MyList \.sectionTitle::after/);
  assert.match(css, /\[data-hss-placeholder="MyList"\] \.sectionTitle::after/);
  assert.match(css, /content:\s*"favorite"/);
  assert.match(css, /font-family:\s*"Material Icons"/);
});

test("no flash: Upcoming cards stay hidden (space kept) until rewritten, a CSS timer reveals them if the script fails", () => {
  const dom = new JSDOM("<html><head></head><body></body></html>");
  es.homeStyles(dom.window.document);
  const css = dom.window.document.getElementById("hss-home-style").textContent;
  assert.match(css, /\.verticalSection\.UpcomingShows:not\(\[data-hss-ready\]\) \.itemsContainer/);
  assert.match(css, /\.verticalSection\.UpcomingMovies:not\(\[data-hss-ready\]\) \.itemsContainer/);
  assert.match(css, /visibility:\s*hidden/);
  assert.match(css, /animation:\s*hssReveal 0s 1\.5s forwards/);
  assert.match(css, /@keyframes hssReveal\s*\{\s*to\s*\{\s*visibility:\s*visible/);
});

test("no flash: rewriting marks the Upcoming section ready, only once it has cards", () => {
  const c = shows([["Rings", "S03E01 - TBA", "x - 11.11.2026"], ["Rings", "S03E02 - TBA", "x - 11.11.2026"]]);
  c.insertAdjacentHTML("beforeend", '<div class="verticalSection UpcomingMovies" data-page="1"><div class="itemsContainer"></div></div>');
  es.upcomingNow(c, "en", NOW);
  assert.ok(c.querySelector(".UpcomingShows").hasAttribute("data-hss-ready"));
  assert.deepEqual(visible(c), ["Rings | S03 | Wed 11 Nov"]);
  assert.equal(c.querySelector(".UpcomingMovies").hasAttribute("data-hss-ready"), false);
});

test("no flash: start rewrites Upcoming on the first change, without waiting for the page to settle", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>');
  const win = dom.window;
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getUrl: (p, q) => p + "?" + new URLSearchParams(q), getJSON: () => new Promise(() => {}) };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = `<div class="verticalSection UpcomingShows" data-page="1"><div class="itemsContainer"><div class="card upcoming-show-card"><div class="cardText cardText-first"><bdi><div class="itemAction textActionButton">Rings</div></bdi></div><div class="cardText cardText-secondary"><bdi><div class="itemAction textActionButton">S03E01 - TBA</div></bdi></div></div></div></div>`;
  await new Promise((r) => setTimeout(r, 50));
  assert.ok(c.querySelector(".UpcomingShows").hasAttribute("data-hss-ready"));
  win.close();
});

function memStore() {
  const m = {};
  return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; }, m };
}

test("cache: per user, survives a round trip, broken or blocked storage reads as empty and never throws", () => {
  const s = memStore();
  es.writeCache(s, "u1", { base: { at: 1, enabled: ["NextUp"], names: {} } });
  assert.deepEqual(es.readCache(s, "u1").base.enabled, ["NextUp"]);
  assert.equal(es.readCache(s, "u2"), null);
  s.setItem("hss-home:u3", "{not json");
  assert.equal(es.readCache(s, "u3"), null);
  const bad = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("quota"); } };
  assert.equal(es.readCache(bad, "u1"), null);
  es.writeCache(bad, "u1", {});
  assert.equal(es.readCache(null, "u1"), null);
});

test("cache: watched rows and section settings refresh after a minute, watched rows show for 10 min, the layout and discover rows until replaced, discover rows refresh after a day", () => {
  const now = 10 * 86400000;
  const entry = (age) => ({ at: now - age });
  const c = { base: entry(30000), recent: entry(30000), discover: { ...entry(3600000), nets: es.netsKey(undefined) } };
  assert.deepEqual(es.staleParts(c, now), []);
  assert.deepEqual(es.staleParts({ ...c, recent: entry(61000) }, now), ["recent"]);
  assert.deepEqual(es.staleParts({ ...c, discover: { ...entry(86400001), nets: es.netsKey(undefined) } }, now), ["discover"]);
  assert.deepEqual(es.staleParts(null, now), ["base", "recent", "discover"]);
  assert.equal(es.drawable({ ...c, recent: entry(601000) }, now).recent, null);
  assert.equal(es.drawable({ ...c, discover: entry(30 * 86400000) }, now).discover.at, now - 30 * 86400000);
  assert.equal(es.drawable({ ...c, base: entry(30 * 86400000) }, now).base.at, now - 30 * 86400000);
  assert.equal(es.drawable({ recent: entry(1000) }, now), null);
  assert.equal(es.drawable(null, now), null);
  assert.equal(es.RECENT_TTL_MS, 600000);
  assert.equal(es.DISCOVER_TTL_MS, 86400000);
});

test("cache: a home load paints from the cache at once, then refreshes only the stale part and repaints only when it changed", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const now = Date.now();
  const cached = {
    lang: "en",
    base: { at: now - 120000, enabled: ["NextUp"], names: { NextUp: "Next Up" } },
    recent: { at: now - 120000, rows: { RecentlyWatchedMovies: [movie("m1", 0)], RecentlyWatchedSeries: [] } },
    discover: { at: now - 1000, nets: es.netsKey(undefined), rows: { [STU]: [{ Id: "st1", Name: "Disney", Type: "Studio", ServerId: "s1", ParentId: null, logo: null }], [NET]: [], [MGEN]: [], [SGEN]: [] } }
  };
  es.writeCache(win.localStorage, "u1", cached);
  const urls = [];
  let release;
  const gate = new Promise((r) => { release = r; });
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = {
    getCurrentUserId: () => "u1",
    getScaledImageUrl: fakeApi.getScaledImageUrl,
    getUrl: (p, q) => { urls.push(p); return p + "?" + new URLSearchParams(q); },
    getJSON: (u) => gate.then(() => u.startsWith("ModularHomeViews/UserSettings") ? { EnabledSections: ["NextUp"] }
      : u.startsWith("ModularHomeViews/Sections") ? { Items: [{ Section: "NextUp", DisplayText: "Next Up" }] }
      : u.includes("IncludeItemTypes=Movie") && u.includes("IsPlayed=true") ? { Items: [movie("m2", 0, { UserData: { Played: true, LastPlayedDate: new Date().toISOString() } })] } : { Items: [] })
  };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("NextUp", 3, 1);
  await new Promise((r) => setTimeout(r, 1500));
  assert.equal(c.querySelector(".RecentlyWatchedMovies .card").getAttribute("data-id"), "m1");
  assert.ok(c.querySelector(".DiscoverStudios .card"));
  assert.ok(!urls.includes("UserViews"), "discover is fresh, not refetched");
  release();
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(c.querySelector(".RecentlyWatchedMovies .card").getAttribute("data-id"), "m2");
  assert.equal(es.readCache(win.localStorage, "u1").recent.rows.RecentlyWatchedMovies[0].Id, "m2");
  win.close();
});

test("fixed slots: a section still loading gets a skeleton row of its card shape instead of the hint, the hint once it answered empty", () => {
  const c = home(section("NextUp", 3, 1));
  const loading = (id) => id !== "NextUp";
  es.render(c, ["NextUp", "HiddenGems", "MyList"], NAMES, "en", loading, { HiddenGems: "Portrait" });
  const gems = c.querySelector('[data-hss-placeholder="HiddenGems"]');
  assert.ok(gems.hasAttribute("data-hss-loading"));
  assert.equal(gems.querySelector("[data-hss-hint]").style.display, "none");
  assert.equal(gems.querySelectorAll(".hssSkeleton .card.overflowPortraitCard .cardPadder-overflowPortrait").length, 6);
  const list = c.querySelector('[data-hss-placeholder="MyList"]');
  assert.equal(list.querySelectorAll(".hssSkeleton .card.overflowBackdropCard .cardPadder-overflowBackdrop").length, 6);
  assert.deepEqual(order(c), ["NextUp", "_HiddenGems", "_MyList"]);
  es.render(c, ["NextUp", "HiddenGems", "MyList"], NAMES, "en", () => false, {});
  assert.equal(gems.hasAttribute("data-hss-loading"), false);
  assert.equal(gems.querySelector(".hssSkeleton"), null);
  assert.equal(gems.querySelector("[data-hss-hint]").style.display, "");
  assert.equal(gems.querySelector("[data-hss-hint]").textContent, "No highly rated unwatched titles right now.");
});

test("fixed slots: the skeleton is idempotent and goes away when the real section arrives", () => {
  const c = home("");
  es.render(c, ["HiddenGems"], NAMES, "en", () => true, {});
  const once = c.innerHTML;
  es.render(c, ["HiddenGems"], NAMES, "en", () => true, {});
  assert.equal(c.innerHTML, once);
  c.insertAdjacentHTML("beforeend", section("HiddenGems", 8, 2));
  es.render(c, ["HiddenGems"], NAMES, "en", () => true, {});
  assert.equal(c.querySelector("[data-hss-placeholder]"), null);
});

test("fixed slots: view modes from the catalogue response", () => {
  assert.deepEqual(es.modesOf({ Items: [{ Section: "HiddenGems", ViewMode: "Portrait" }, { Section: "NextUp", ViewMode: "Landscape" }, { Section: "x" }] }), { HiddenGems: "Portrait", NextUp: "Landscape" });
  assert.deepEqual(es.modesOf(null), {});
});

test("fixed slots: a cached home paints every slot on the first change, before the page settles", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const now = Date.now();
  es.writeCache(win.localStorage, "u1", {
    lang: "en",
    base: { at: now, enabled: ["NextUp", "HiddenGems"], names: { NextUp: "Next Up", HiddenGems: "Hidden Gems" }, modes: {} },
    recent: { at: now, rows: { RecentlyWatchedMovies: [], RecentlyWatchedSeries: [] } },
    discover: { at: now, rows: { [STU]: [], [NET]: [], [MGEN]: [], [SGEN]: [] } }
  });
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getScaledImageUrl: fakeApi.getScaledImageUrl, getUrl: (p, q) => p + "?" + new URLSearchParams(q), getJSON: () => new Promise(() => {}) };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("NextUp", 3, 1);
  await new Promise((r) => setTimeout(r, 50));
  assert.ok(c.querySelector('[data-hss-placeholder="HiddenGems"][data-hss-loading]'));
  assert.ok(c.querySelector('[data-hss-placeholder="DiscoverStudios"]'));
  win.close();
});

function pagedHome(meta) {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const now = Date.now();
  es.writeCache(win.localStorage, "u1", {
    lang: "en",
    base: { at: now, enabled: ["NextUp", "HiddenGems"], names: { NextUp: "Next Up", HiddenGems: "Hidden Gems" }, modes: {} },
    recent: { at: now, rows: { RecentlyWatchedMovies: [], RecentlyWatchedSeries: [] } },
    discover: { at: now, nets: es.netsKey(undefined), rows: { [STU]: [], [NET]: [], [MGEN]: [], [SGEN]: [] } }
  });
  win.HssPageMeta = meta;
  win.ApiClient = { getCurrentUserId: () => "u1", getScaledImageUrl: fakeApi.getScaledImageUrl, getUrl: (p, q) => p + "?" + new URLSearchParams(q), getJSON: () => new Promise(() => {}) };
  es.start(win);
  return win;
}

test("no bottom spinner: page 1 with fewer sections than a page holds tells the plugin there is no next page", async () => {
  const win = pagedHome({ UsePagination: true, Page: 1, ResultsPerPage: 30 });
  win.document.querySelector(".homeSectionsContainer").innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 0, true);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(win.HssPageMeta.Finished, true);
  win.close();
});

test("no bottom spinner: a full first page, a later page or no sections yet leave the plugin's paging alone", async () => {
  const full = pagedHome({ UsePagination: true, Page: 1, ResultsPerPage: 2 });
  full.document.querySelector(".homeSectionsContainer").innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 1);
  const later = pagedHome({ UsePagination: true, Page: 2, ResultsPerPage: 30 });
  later.document.querySelector(".homeSectionsContainer").innerHTML = section("NextUp", 3, 1);
  const empty = pagedHome({ UsePagination: true, Page: 1, ResultsPerPage: 30 });
  empty.document.querySelector(".homeSectionsContainer").innerHTML = '<div id="hssLoadingIndicator" class="verticalSection"></div>';
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(full.HssPageMeta.Finished, undefined);
  assert.equal(later.HssPageMeta.Finished, undefined);
  assert.equal(empty.HssPageMeta.Finished, undefined);
  for (const w of [full, later, empty]) w.close();
});

test("no bottom spinner: a new home load (fresh paging state) is finished again", async () => {
  const win = pagedHome({ UsePagination: true, Page: 1, ResultsPerPage: 30 });
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("NextUp", 3, 1);
  await new Promise((r) => setTimeout(r, 20));
  win.HssPageMeta = { UsePagination: true, Page: 1, ResultsPerPage: 30 };
  c.innerHTML = section("NextUp", 3, 1);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(win.HssPageMeta.Finished, true);
  win.close();
});

test("no late jump: once the plugin listed all its sections, a slot it left out shows its hint at once, no skeleton", async () => {
  const win = pagedHome({ UsePagination: true, Page: 1, ResultsPerPage: 30 });
  const c = win.document.querySelector(".homeSectionsContainer");
  c.innerHTML = section("NextUp", 3, 1);
  await new Promise((r) => setTimeout(r, 50));
  const gems = c.querySelector('[data-hss-placeholder="HiddenGems"]');
  assert.ok(gems);
  assert.equal(gems.hasAttribute("data-hss-loading"), false);
  win.close();
});

test("cache: discover rows reload when the server's studio or network cards changed", () => {
  const now = 10 * 86400000;
  const cards = { studios: [WB, DIS], networks: [{ name: "HBO", ids: ["h"] }] };
  const c = { base: { at: now }, recent: { at: now }, discover: { at: now, nets: es.netsKey(cards) } };
  assert.deepEqual(es.staleParts(c, now, { studios: [WB, DIS], networks: [{ name: "HBO", ids: ["h"] }] }), []);
  assert.deepEqual(es.staleParts(c, now, { studios: [DIS, WB], networks: cards.networks }), ["discover"]);
  assert.deepEqual(es.staleParts(c, now, { studios: [WB, DIS] }), ["discover"]);
  assert.deepEqual(es.staleParts(c, now), ["discover"]);
});

function listHome(tv) {
  const dom = new JSDOM(`<html lang="en"${tv ? ' class="layout-tv"' : ""}><body><div class="homeSectionsContainer"></div></body></html>`, { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const asked = [];
  win.ApiClient = {
    getCurrentUserId: () => "u1",
    getScaledImageUrl: fakeApi.getScaledImageUrl,
    getUrl: (p, q) => { asked.push([p, q]); return p + "?" + new URLSearchParams(q); },
    getJSON: () => Promise.resolve({ Items: [movie("m2", 0, { Name: "Beta" }), movie("m1", 0, { Name: "Alpha" })] })
  };
  es.start(win);
  const c = win.document.querySelector(".homeSectionsContainer");
  es.syncDiscover(c, STU, [{ Id: "st1", Name: "Warner Bros.", Type: "Studio", ServerId: "s1", ParentId: "lib-m", logo: null, items: ["m1", "m2"] }], "Studios", fakeApi);
  return { win, c, asked };
}

test("studio list: a card opens a page with exactly its titles, fetched by id with the user's session, titled with name and count", async () => {
  const { win, c, asked } = listHome(false);
  c.querySelector(".DiscoverStudios .hssOpen").dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 20));
  const page = win.document.querySelector(".hssList");
  assert.ok(page);
  assert.ok(page.classList.contains("focuscontainer"));
  assert.equal(page.querySelector("h2").textContent, "Warner Bros. · 2");
  assert.deepEqual([...page.querySelectorAll(".card")].map((x) => x.getAttribute("data-id")), ["m2", "m1"]);
  const q = asked.find(([p, q]) => p === "Users/u1/Items" && q.Ids)[1];
  assert.deepEqual(q.Ids.split(",").sort(), ["m1", "m2"]);
  assert.equal(q.SortBy, "SortName");
  win.close();
});

test("studio list: Escape (or the TV back key) closes it and gives the focus back to the card, nothing else sees the key", async () => {
  const { win, c } = listHome(true);
  const card = c.querySelector(".DiscoverStudios .card");
  card.focus();
  card.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(win.document.activeElement, win.document.querySelector(".hssList .card"));
  let leaked = false;
  win.document.addEventListener("keydown", () => { leaked = true; });
  win.document.activeElement.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  assert.equal(win.document.querySelector(".hssList"), null);
  assert.equal(leaked, false);
  assert.equal(win.document.activeElement, card);
  card.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 20));
  win.document.activeElement.dispatchEvent(new win.KeyboardEvent("keydown", { keyCode: 10009, bubbles: true, cancelable: true }));
  assert.equal(win.document.querySelector(".hssList"), null);
  win.close();
});

test("studio list: picking a title or the close button closes the page", async () => {
  const { win, c } = listHome(false);
  const open = async () => {
    c.querySelector(".DiscoverStudios .hssOpen").dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
    await new Promise((r) => setTimeout(r, 20));
  };
  await open();
  win.document.querySelector(".hssList .card .cardImageContainer").dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(win.document.querySelector(".hssList"), null);
  await open();
  win.document.querySelector(".hssList .hssListClose").dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  assert.equal(win.document.querySelector(".hssList"), null);
  await open();
  const tv = win.document.createElement("button");
  tv.setAttribute("data-hss-play", "x");
  win.document.querySelector(".hssList .card").appendChild(tv);
  tv.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(win.document.querySelector(".hssList"), "the Play on TV icon of a card (details.js) leaves the list open");
  win.close();
});

test("rows of other injector scripts get their slot after their anchor", () => {
  const extra = es.extraRows({ HssExtraRows: [{ id: "Top10Shows", after: "RecentlyAddedShows" }, { id: "Top10Movies", after: "RecentlyWatchedSeries" }, { id: "bad id", after: "X" }, null] });
  assert.deepEqual(extra.map((r) => r.id), ["Top10Shows", "Top10Movies"]);
  const enabled = es.withExtra(es.withRecent(["NextUp", "RecentlyAddedShows", "BecauseYouWatched"]), extra);
  assert.deepEqual(enabled, ["NextUp", "RecentlyAddedShows", "Top10Shows", "RecentlyWatchedMovies", "RecentlyWatchedSeries", "Top10Movies", "BecauseYouWatched"]);
  assert.deepEqual(es.extraRows({}), []);
});

test("leaving home: Jellyfin's pause() on every .itemsContainer of the tab does not throw on our rows", () => {
  const c = home(section("NextUp", 3, 1));
  c.insertAdjacentHTML("beforeend", '<div class="verticalSection Other"><div class="itemsContainer"></div></div><div class="verticalSection Real"><div is="emby-itemscontainer" class="itemsContainer"></div></div>');
  es.render(c, ["NextUp", "HiddenGems", "MyList"], NAMES, "en", (id) => id !== "NextUp", { HiddenGems: "Portrait" });
  assert.ok(c.querySelector(".hssSkeleton"));
  es.pausable(c);
  for (const el of c.querySelectorAll(".itemsContainer:not([is])")) {
    assert.equal(typeof el.pause, "function");
    el.pause();
    el.resume();
  }
  assert.equal(c.querySelector(".Real .itemsContainer").pause, undefined, "a Jellyfin element keeps its own prototype methods");
});

test("skeleton rows can be paused like Jellyfin's rows", () => {
  const c = home("");
  es.render(c, ["HiddenGems"], NAMES, "en", () => true, {});
  const row = c.querySelector(".hssSkeleton");
  assert.equal(typeof row.pause, "function");
  assert.equal(typeof row.resume, "function");
});

test("a burst of DOM changes (sections arriving, other pages rendering) is handled once per frame, not once per change", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"><div class="verticalSection NextUp" data-page="1"></div></div><div class="other"></div></body></html>', { url: "https://jf.example.com/web/", pretendToBeVisual: true });
  const win = dom.window;
  let calls = 0;
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => { calls++; return "u1"; }, getUrl: (p) => p, getJSON: () => new Promise(() => {}) };
  es.start(win);
  await new Promise((r) => win.requestAnimationFrame(() => r()));
  calls = 0;
  const other = win.document.querySelector(".other");
  for (let i = 0; i < 20; i++) {
    other.appendChild(win.document.createElement("div"));
    await Promise.resolve();
    await Promise.resolve();
  }
  await new Promise((r) => win.requestAnimationFrame(() => r()));
  assert.ok(calls > 0, "the change is still handled");
  assert.ok(calls <= 6, `handled ${calls / 2} times for 20 changes`);
  win.close();
});

test("a filled Top 10 row (popular.js, hssTopScroll, no itemsContainer) counts as filled: no duplicate 'Nothing here yet', it keeps its slot order", () => {
  const top = '<div class="verticalSection hssTopRow Top10Movies" data-hss-client="k"><div class="sectionTitleContainer"><h2>Top 10</h2></div>' +
    '<div class="hssTopScroll focuscontainer-x"><a class="hssTopCard"></a><a class="hssTopCard"></a></div></div>';
  const c = home(section("NextUp", 3, 1) + section("HiddenGems", 6, 2) + top);
  es.render(c, ["NextUp", "Top10Movies", "HiddenGems"], { ...NAMES, Top10Movies: "Top 10" }, "en", () => false, {});
  assert.equal(c.querySelector('[data-hss-placeholder="Top10Movies"]'), null);
  assert.deepEqual(order(c), ["NextUp", "hssTopRow", "HiddenGems"]);
  assert.equal(c.querySelector(".Top10Movies").style.order, "3");
  const empty = home(section("NextUp", 3, 1) + '<div class="verticalSection hssTopRow Top10Movies" data-hss-client="k"><div class="hssTopScroll"></div></div>');
  es.render(empty, ["NextUp", "Top10Movies"], { ...NAMES, Top10Movies: "Top 10" }, "en", () => false, {});
  assert.ok(empty.querySelector('[data-hss-placeholder="Top10Movies"]'), "an empty Top 10 row still gets its placeholder");
});

test("a hidden cached home page (another page on screen) causes no requests and no repaint", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="page hide"><div class="homeSectionsContainer"><div class="verticalSection NextUp" data-page="1"></div></div></div><div class="page other"></div></body></html>', { url: "https://jf.example.com/web/", pretendToBeVisual: true });
  const win = dom.window;
  const urls = [];
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getUrl: (p) => { urls.push(p); return p; }, getJSON: () => Promise.resolve({ Items: [] }) };
  es.start(win);
  const other = win.document.querySelector(".other");
  for (let i = 0; i < 5; i++) {
    other.appendChild(win.document.createElement("div"));
    await new Promise((r) => setTimeout(r, 30));
  }
  await new Promise((r) => setTimeout(r, 1200));
  assert.deepEqual(urls, []);
  assert.equal(win.document.querySelector("[data-hss-placeholder]"), null);
  win.close();
});

test("a failed refresh is not retried on every DOM change (no refetch loop)", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"><div class="verticalSection NextUp" data-page="1"></div></div><div class="other"></div></body></html>', { url: "https://jf.example.com/web/", pretendToBeVisual: true });
  const win = dom.window;
  let calls = 0;
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getUrl: (p) => p, getJSON: () => { calls++; return Promise.reject(new Error("offline")); } };
  es.start(win);
  const other = win.document.querySelector(".other");
  other.appendChild(win.document.createElement("div"));
  await new Promise((r) => setTimeout(r, 100));
  const first = calls;
  assert.ok(first > 0, "the first refresh still runs");
  for (let i = 0; i < 10; i++) {
    other.appendChild(win.document.createElement("div"));
    await new Promise((r) => setTimeout(r, 40));
  }
  assert.equal(calls, first, `refetched ${calls - first} times after a failure`);
  win.close();
});

// Resource timing as the browser reports it: the plugin's section list and section answers, with a controllable clock.
function timedHome(meta, empty) {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const now = Date.now();
  es.writeCache(win.localStorage, "u1", {
    lang: "en",
    base: { at: now, enabled: ["NextUp", "HiddenGems"], names: { NextUp: "Next Up", HiddenGems: "Hidden Gems" }, modes: {} },
    recent: { at: now, rows: { RecentlyWatchedMovies: [], RecentlyWatchedSeries: [] } },
    discover: { at: now, nets: es.netsKey(undefined), rows: { [STU]: [], [NET]: [], [MGEN]: [], [SGEN]: [] } },
    empty
  });
  let clock = 0;
  let notify = null;
  const queued = [];
  Object.defineProperty(win.performance, "now", { value: () => clock, configurable: true });
  win.PerformanceObserver = class {
    constructor(cb) { notify = cb; }
    observe() {}
    takeRecords() { return queued.splice(0); }
  };
  win.HssPageMeta = meta || { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getScaledImageUrl: fakeApi.getScaledImageUrl, getUrl: (p, q) => p + "?" + new URLSearchParams(q), getJSON: () => new Promise(() => {}) };
  es.start(win);
  const entry = (path, start, bytes) => ({ name: "https://jf.example.com" + path, startTime: start, decodedBodySize: bytes });
  return {
    win,
    c: win.document.querySelector(".homeSectionsContainer"),
    at(ms) { clock = ms; },
    list(start) { notify({ getEntries: () => [entry("/HomeScreen/Sections?UserId=u1&Page=1", start, 5000)] }); },
    answer(id, start, bytes) { notify({ getEntries: () => [entry("/HomeScreen/Section/" + id + "?UserId=u1", start, bytes)] }); },
    // An answer the browser has finished but not yet handed to the observer.
    queue(id, start, bytes) { queued.push(entry("/HomeScreen/Section/" + id + "?UserId=u1", start, bytes)); }
  };
}

const EMPTY_ANSWER = 48;
const FULL_ANSWER = 22000;

test("fixed slots: a section the plugin already answered empty shows its hint at once, even when the first draw comes long after the answer", async () => {
  const h = timedHome();
  try {
    h.list(1000);
    h.answer("HiddenGems", 1100, EMPTY_ANSWER);
    h.at(2600);
    h.c.innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 0, true);
    await new Promise((r) => setTimeout(r, 50));
    const gems = h.c.querySelector('[data-hss-placeholder="HiddenGems"]');
    assert.equal(gems.hasAttribute("data-hss-loading"), false, "no 4 s skeleton for a row that is already known to be empty");
    assert.equal(gems.querySelector("[data-hss-hint]").style.display, "");
  } finally {
    h.win.close();
  }
});

test("fixed slots: an answer the observer has not delivered yet still counts", async () => {
  const h = timedHome();
  try {
    h.list(1000);
    h.queue("HiddenGems", 1100, EMPTY_ANSWER);
    h.at(2600);
    h.c.innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 0, true);
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(h.c.querySelector('[data-hss-placeholder="HiddenGems"]').hasAttribute("data-hss-loading"), false);
  } finally {
    h.win.close();
  }
});

test("fixed slots: an answer from an earlier home load does not count for this one", async () => {
  const h = timedHome();
  try {
    h.answer("HiddenGems", 1100, EMPTY_ANSWER);
    h.list(5000);
    h.at(5200);
    h.c.innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 0, true);
    await new Promise((r) => setTimeout(r, 50));
    assert.ok(h.c.querySelector('[data-hss-placeholder="HiddenGems"][data-hss-loading]'));
  } finally {
    h.win.close();
  }
});

test("fixed slots: a section that answered with titles keeps its skeleton until the plugin shows them, no 'Nothing here yet' in between", async () => {
  const h = timedHome();
  try {
    h.list(1000);
    h.answer("HiddenGems", 1100, FULL_ANSWER);
    h.at(1500);
    h.c.innerHTML = section("NextUp", 3, 1) + section("HiddenGems", 8, 0, true);
    await new Promise((r) => setTimeout(r, 50));
    assert.ok(h.c.querySelector('[data-hss-placeholder="HiddenGems"][data-hss-loading]'), "answered, but the plugin still draws it");
    const real = h.c.querySelector(".verticalSection.HiddenGems");
    real.querySelector(".itemsContainer").innerHTML = '<div class="card"></div>';
    real.classList.remove("hide");
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(h.c.querySelector('[data-hss-placeholder="HiddenGems"]'), null);
  } finally {
    h.win.close();
  }
});

test("one first draw: without a cache the layout is drawn as soon as the section list is there, watched and discover rows as skeletons until their data arrives", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  let release;
  const gate = new Promise((r) => { release = r; });
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = {
    getCurrentUserId: () => "u1",
    getScaledImageUrl: fakeApi.getScaledImageUrl,
    getUrl: (p, q) => p + "?" + new URLSearchParams(q),
    getJSON: (u) => u.startsWith("ModularHomeViews/UserSettings") ? Promise.resolve({ EnabledSections: ["NextUp", "HiddenGems"] })
      : u.startsWith("ModularHomeViews/Sections") ? Promise.resolve({ Items: [{ Section: "NextUp", DisplayText: "Next Up" }, { Section: "HiddenGems", DisplayText: "Hidden Gems" }] })
      : gate.then(() => ({ Items: [] }))
  };
  try {
    es.start(win);
    const c = win.document.querySelector(".homeSectionsContainer");
    c.innerHTML = section("NextUp", 3, 1);
    await new Promise((r) => setTimeout(r, 100));
    assert.deepEqual(order(c), ["NextUp", "_HiddenGems", "_RecentlyWatchedMovies", "_RecentlyWatchedSeries", "_DiscoverStudios", "_DiscoverNetworks", "_DiscoverMovieGenres", "_DiscoverSeriesGenres"]);
    assert.ok(c.querySelector('[data-hss-placeholder="RecentlyWatchedMovies"][data-hss-loading]'));
    assert.ok(c.querySelector('[data-hss-placeholder="DiscoverStudios"][data-hss-loading]'));
    release();
    await new Promise((r) => setTimeout(r, 100));
    assert.equal(c.querySelector('[data-hss-placeholder="RecentlyWatchedMovies"]').hasAttribute("data-hss-loading"), false);
    assert.equal(c.querySelector('[data-hss-placeholder="DiscoverStudios"]').hasAttribute("data-hss-loading"), false);
  } finally {
    win.close();
  }
});

test("one first draw: an old cache still draws the layout at once; watched rows older than 10 min wait as skeletons, not as stale cards", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeSectionsContainer"></div></body></html>', { url: "https://jf.example.com/web/" });
  const win = dom.window;
  const now = Date.now();
  es.writeCache(win.localStorage, "u1", {
    lang: "en",
    base: { at: now - 3 * 86400000, enabled: ["NextUp", "HiddenGems"], names: { NextUp: "Next Up", HiddenGems: "Hidden Gems" }, modes: {} },
    recent: { at: now - 601000, rows: { RecentlyWatchedMovies: [movie("m1", 0)], RecentlyWatchedSeries: [] } },
    discover: { at: now - 1000, nets: es.netsKey(undefined), rows: { [STU]: [{ Id: "st1", Name: "Disney", Type: "Studio", ServerId: "s1", ParentId: null, logo: null }], [NET]: [], [MGEN]: [], [SGEN]: [] } }
  });
  win.HssPageMeta = { Page: 1 };
  win.ApiClient = { getCurrentUserId: () => "u1", getScaledImageUrl: fakeApi.getScaledImageUrl, getUrl: (p, q) => p + "?" + new URLSearchParams(q), getJSON: () => new Promise(() => {}) };
  try {
    es.start(win);
    const c = win.document.querySelector(".homeSectionsContainer");
    c.innerHTML = section("NextUp", 3, 1);
    await new Promise((r) => setTimeout(r, 50));
    assert.ok(c.querySelector('[data-hss-placeholder="HiddenGems"]'));
    assert.ok(c.querySelector('[data-hss-placeholder="RecentlyWatchedMovies"][data-hss-loading]'));
    assert.equal(c.querySelector(".RecentlyWatchedMovies .card[data-id]"), null);
    assert.ok(c.querySelector(".DiscoverStudios .card"));
  } finally {
    win.close();
  }
});

test("fixed slots: a section that was empty on the last load shows its hint until it answers, instead of a skeleton that collapses", async () => {
  const h = timedHome(undefined, { HiddenGems: true, NextUp: false });
  try {
    h.list(1000);
    h.at(1200);
    h.c.innerHTML = section("NextUp", 3, 0, true) + section("HiddenGems", 8, 0, true);
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(h.c.querySelector('[data-hss-placeholder="HiddenGems"]').hasAttribute("data-hss-loading"), false);
    assert.ok(h.c.querySelector('[data-hss-placeholder="NextUp"][data-hss-loading]'), "had titles last time: skeleton");
  } finally {
    h.win.close();
  }
});

test("fixed slots: which sections answered empty is remembered per user for the next load", async () => {
  const h = timedHome(undefined, { HiddenGems: true });
  try {
    h.list(1000);
    h.at(1200);
    h.c.innerHTML = section("NextUp", 3, 0, true) + section("HiddenGems", 8, 0, true);
    h.answer("NextUp", 1100, EMPTY_ANSWER);
    h.answer("HiddenGems", 1100, FULL_ANSWER);
    await new Promise((r) => setTimeout(r, 120));
    assert.deepEqual(es.readCache(h.win.localStorage, "u1").empty, { HiddenGems: false, NextUp: true });
  } finally {
    h.win.close();
  }
});

test("emptied row (last card removed): its own heading is hidden, only the placeholder heading shows", () => {
  const c = home(section("ContinueWatching", 2, 0, false) + section("NextUp", 3, 3));
  es.render(c, ["ContinueWatching", "NextUp"], NAMES, "en");
  const real = c.querySelector(".verticalSection.ContinueWatching");
  assert.ok(real.classList.contains("hide"));
  assert.equal(order(c).join(), "_ContinueWatching,NextUp");
});

test("emptied row that fills again (undo) is shown again and loses the placeholder", () => {
  const c = home(section("ContinueWatching", 2, 0, false));
  es.render(c, ["ContinueWatching"], NAMES, "en");
  c.querySelector(".verticalSection.ContinueWatching .itemsContainer").innerHTML = '<div class="card"></div>';
  es.render(c, ["ContinueWatching"], NAMES, "en");
  assert.ok(!c.querySelector(".verticalSection.ContinueWatching").classList.contains("hide"));
  assert.equal(c.querySelector('[data-hss-placeholder="ContinueWatching"]'), null);
});

test("a row the plugin hid itself stays hidden when it fills later: we only undo our own hiding", () => {
  const c = home(section("ContinueWatching", 2, 0, true));
  es.render(c, ["ContinueWatching"], NAMES, "en");
  assert.ok(!c.querySelector(".verticalSection.ContinueWatching").hasAttribute("data-hss-covered"));
});
