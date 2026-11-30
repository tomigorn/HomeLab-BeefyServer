import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { JSDOM } from "jsdom";

const pp = createRequire(import.meta.url)("./popular.js");
const dt = createRequire(import.meta.url)("./details.js");

const OWNED = { k: "movie", id: 121, s: null, r: 1, y: 2003, t: { en: "The Return of the King", de: "Die Rückkehr des Königs" }, p: { en: "/rotk.jpg", de: "/rotk-de.jpg" }, o: true, f: null };
const FOUND = { k: "tv", id: 202, s: 4, r: 2, y: 2023, t: { en: "The Diplomat", de: "Diplomatische Beziehungen" }, p: { en: "/d.jpg", de: "/d-de.jpg" }, o: false, f: "2160p", x: "tokTV", d: "detTVxxxxxxxxxxxxxxxx" };
const HIDDEN = { k: "movie", id: 303, s: null, r: 3, y: 2020, t: { en: "Owned elsewhere", de: "x" }, p: { en: "/x.jpg" }, o: true, f: null };
const NONE = { k: "movie", id: 404, s: null, r: 4, y: 2026, t: { en: "No Release", de: "Kein Release" }, p: { en: "/n.jpg" }, o: false, f: null, n: true, c: "2026-10-21", d: "detNONExxxxxxxxxxxxxx" };
const UNKNOWN = { k: "tv", id: null, s: null, r: 5, y: null, t: { en: "Instadocs", de: "Instadocs" }, p: { en: null, de: null }, o: false, f: null, n: true, c: null, u: true };
const NAMES = { popular: { en: "Top Switzerland", de: "Top Schweiz" }, classics: { en: "Top Classics & gems", de: "Top Klassiker & Geheimtipps" }, intriguing: { en: "Top Intriguing", de: "Top Spannend" } };
const TOP = (tab, kind, items) => ({ id: `tab-${tab}-${kind}-top`, kind, tab, type: "top", name: NAMES[tab], items });
// window.HssPopular: the Top row of every tab (the 6 home rows)
const DATA = { week: "2026-10-18", rows: [TOP("popular", "movie", [OWNED, HIDDEN]), TOP("classics", "movie", []), TOP("intriguing", "movie", []), TOP("popular", "tv", [FOUND]), TOP("classics", "tv", []), TOP("intriguing", "tv", [])] };
// GET hss-popular/tabs: one tab, every title once in items, rows list their keys
function payload(rows) {
  const items = {};
  return {
    updated: "2026-10-21T04:39:00", items,
    rows: rows.map(([id, type, name, ranked, its, logo]) => ({
      id, type, name, ranked, logo: logo || null,
      keys: its.map((it) => { const k = it.id ? it.k + "/" + it.id : "rank/" + it.k + "/" + it.r; const { r, ...rest } = it; items[k] = rest; return k; })
    }))
  };
}
const NETFLIX = { en: "Netflix", de: "Netflix" };
const TABS = {
  "tv/popular": payload([["tab-popular-tv-top", "top", NAMES.popular, true, [FOUND]], ["tab-popular-tv-service-8", "service", NETFLIX, true, [FOUND], "/nf.png"],
    ["tab-popular-tv-genre-comedy", "genre", { en: "Comedy", de: "Komödie" }, false, [FOUND]], ["tab-popular-tv-genre-docs", "genre", { en: "Docs", de: "Doku" }, true, [UNKNOWN]]]),
  "movie/popular": payload([["tab-popular-movie-top", "top", NAMES.popular, true, [OWNED, HIDDEN]], ["tab-popular-movie-service-8", "service", NETFLIX, true, [OWNED], "/nf.png"],
    ["tab-popular-movie-genre-horror", "genre", { en: "Horror", de: "Horror" }, false, [HIDDEN]], ["tab-popular-movie-genre-drama", "genre", { en: "Drama", de: "Drama" }, false, [NONE]]]),
  "tv/classics": payload([["tab-classics-tv-top", "top", NAMES.classics, true, [FOUND]], ["tab-classics-tv-genre-drama", "genre", { en: "Drama", de: "Drama" }, false, [FOUND, OWNED]]])
};
const tabOf = (kind, tab = "popular") => pp.expandTab(TABS[kind + "/" + tab]);
const LIB = pp.libraryMap([
  { Type: "Movie", Id: "jf121", ServerId: "srv", ProviderIds: { Tmdb: "121" } },
  { Type: "Series", Id: "jf999", ServerId: "srv", ProviderIds: { Tmdb: "999" } },
  { Type: "Movie", Id: "nope", ServerId: "srv", ProviderIds: {} }
]);

function doc(html = "") {
  return new JSDOM(`<html><body>${html}</body></html>`, { url: "https://jellyfin.holy-grail.ch/web/" }).window.document;
}

test("library map by TMDB id and type", () => {
  assert.deepEqual(LIB, { "movie/121": { id: "jf121", server: "srv", type: "Movie" }, "tv/999": { id: "jf999", server: "srv", type: "Series" } });
});

test("a row shows titles the user has or that can be requested, nothing else", () => {
  assert.deepEqual(pp.visible([OWNED, FOUND, HIDDEN, NONE, UNKNOWN], LIB).map((e) => [e.item.r, e.jf && e.jf.id]), [[1, "jf121"], [2, null], [4, null], [5, null]]);
});

test("owned card links to the Jellyfin item, big outlined rank, German title", () => {
  const d = doc();
  const card = pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "de", false, null);
  assert.equal(card.tagName, "A");
  assert.equal(card.getAttribute("href"), "#/details?id=jf121&serverId=srv");
  assert.equal(card.querySelector(".hssTopRank").textContent, "1");
  assert.equal(card.querySelector(".hssTopRank").getAttribute("aria-hidden"), "true");
  assert.equal(card.getAttribute("aria-label"), "1. Die Rückkehr des Königs");
  assert.match(card.querySelector(".hssTopPoster").style.backgroundImage, /image\.tmdb\.org\/t\/p\/w342\/rotk-de\.jpg/);
  assert.equal(card.querySelector("button"), null);
  assert.ok(!card.classList.contains("hssTopDim"));
});

test("requestable card is dimmed and has the two buttons with the entry id", () => {
  const d = doc();
  const card = pp.card(d, { item: FOUND, jf: null }, "en", false, null);
  assert.ok(card.classList.contains("hssTopDim"));
  const b = [...card.querySelectorAll("button[data-hss-x]")];
  assert.deepEqual(b.map((x) => [x.getAttribute("data-hss-x"), x.getAttribute("data-hss-mode")]), [["tokTV", "night"], ["tokTV", "now"]]);
  assert.equal(b[0].querySelector(".hssBtnMain").textContent, "🌙 Download tonight");
  assert.equal(b[1].querySelector(".hssBtnMain").textContent, "⚡ Download now");
  assert.equal(b[0].querySelector(".hssBtnSub").textContent, "lower electricity cost");
  assert.equal(b[1].querySelector(".hssBtnSub").textContent, "daytime electricity price");
  const bde = [...pp.card(d, { item: FOUND, jf: null }, "de", false, null).querySelectorAll("button[data-hss-x]")];
  assert.deepEqual(bde.map((x) => [x.querySelector(".hssBtnMain").textContent, x.querySelector(".hssBtnSub").textContent]), [["🌙 Heute Nacht laden", "günstigerer Strom"], ["⚡ Jetzt laden", "Tagesstrompreis"]]);
  assert.equal(b[0].getAttribute("title"), "Download tonight (lower electricity cost)");
  assert.match(pp.CSS, /\.hssBtnSub \{[^}]*display: none/);
  assert.match(pp.CSS, /@container hssAct \(min-width: 150px\) \{ \.hssBtnSub \{ display: block/);
  assert.equal(card.querySelector(".hssTopBadge").textContent, "2160p");
  assert.match(card.querySelector(".hssTopBadge").getAttribute("title"), /available/);
  assert.match(card.querySelector(".hssTopSeason").textContent, /S4/);
});

test("card state: requested shows the badge, limit reached disables the buttons", () => {
  const d = doc();
  const c1 = pp.card(d, { item: FOUND, jf: null }, "en", false, { entries: { tokTV: { state: "requested", badge: "night" } }, left: 5 });
  assert.equal(c1.querySelector(".hssTopBtn"), null);
  assert.match(c1.querySelector(".hssTopState").textContent, /🌙/);
  const c2 = pp.card(d, { item: FOUND, jf: null }, "de", false, { entries: { tokTV: { state: "requestable" } }, left: 0, limit: 10, days: 7 });
  assert.ok([...c2.querySelectorAll(".hssTopBtn")].every((b) => b.disabled));
  assert.match(c2.querySelector(".hssTopHint").textContent, /10.*7/);
  const c3 = pp.card(d, { item: FOUND, jf: null }, "en", false, { entries: { tokTV: { state: "owned" } }, left: 3 });
  assert.equal(c3.querySelector(".hssTopBtn"), null);
});

test("no release yet: greyed out, badge with the check date, buttons disabled and without an entry id", () => {
  const d = doc();
  const c = pp.card(d, { item: NONE, jf: null }, "en", false, { entries: {}, left: 5 });
  assert.ok(c.classList.contains("hssTopNone"));
  assert.equal(c.querySelector(".hssTopBanner").textContent, "Not able to download");
  assert.equal(c.querySelector(".hssTopBadge"), null, "the banner replaces the old chip");
  assert.ok(c.querySelector(".hssTopPoster .hssTopBanner"));
  assert.match(c.querySelector(".hssTopHint").textContent, /checked 21 Oct · rechecked daily/);
  const b = [...c.querySelectorAll(".hssTopBtn")];
  assert.equal(b.length, 2);
  assert.ok(b.every((x) => x.disabled && !x.hasAttribute("data-hss-x")));
  const de = pp.card(d, { item: NONE, jf: null }, "de", false, null);
  assert.equal(de.querySelector(".hssTopBanner").textContent, "Nicht herunterladbar");
  assert.equal(de.querySelector(".hssTopBadge"), null);
  assert.match(de.querySelector(".hssTopHint").textContent, /geprüft 21\. Okt\. · täglich neu geprüft/);
  const u = pp.card(d, { item: UNKNOWN, jf: null }, "en", false, null);
  assert.match(u.querySelector(".hssTopHint").textContent, /not identified/);
  assert.equal(u.querySelector(".hssTopNoPoster").textContent, "Instadocs");
});

test("two-digit ranks get their own width so the poster does not hide the 0", () => {
  const d = doc();
  assert.ok(pp.card(d, { item: { ...OWNED, r: 10 }, jf: LIB["movie/121"] }, "en", false, null).querySelector(".hssTopRank").classList.contains("hssTopRank-2"));
  assert.ok(!pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null).querySelector(".hssTopRank").classList.contains("hssTopRank-2"));
});

test("posters are as wide as Jellyfin's own portrait cards (Hidden Gems), from 700 px up; below that the row keeps its default and scrolls", () => {
  assert.equal(pp.fitPoster(1920), 200);
  assert.equal(pp.fitPoster(1280), 198);
  assert.equal(pp.fitPoster(1600), 186);
  assert.equal(pp.fitPoster(2560), 238);
  assert.equal(pp.fitPoster(800), 148);
  assert.equal(pp.fitPoster(699), null);
  assert.equal(pp.fitPoster(0), null);
});

test("poster paths are checked before they reach CSS", () => {
  assert.equal(pp.posterUrl({ p: { en: "/a b\").jpg" } }, "en"), null);
  assert.equal(pp.posterUrl({ p: { en: "/ok_1-2.jpg" } }, "en"), "https://image.tmdb.org/t/p/w342/ok_1-2.jpg");
  assert.equal(pp.posterUrl({ p: null }, "en"), null);
});

test("home rows: Top 10 sections built inside the home container, empty ones removed", () => {
  const d = doc('<div class="homeSectionsContainer"><div class="verticalSection RecentlyAddedShows" data-page="1" style="order: 4"></div><div class="verticalSection hssEmptySection" data-hss-placeholder="RecentlyWatchedSeries" style="order: 4"></div></div>');
  const c = d.querySelector(".homeSectionsContainer");
  pp.syncHome(c, DATA, LIB, "en", null);
  const shows = c.querySelector(".verticalSection.TopShows[data-hss-client]");
  assert.equal(shows.querySelector("h2").textContent, "Top Switzerland: Series");
  assert.equal(shows.querySelectorAll(".hssTopScroll > .hssTopCard").length, 1);
  assert.equal(c.querySelectorAll(".itemsContainer").length, 0, "Jellyfin calls pause() on every .itemsContainer of the home tab");
  assert.equal(c.querySelectorAll(".verticalSection.TopMovies .hssTopCard").length, 1);
  const key = shows.getAttribute("data-hss-client");
  pp.syncHome(c, DATA, LIB, "en", null);
  assert.equal(c.querySelector(".verticalSection.TopShows"), shows, "unchanged data keeps the element");
  assert.equal(shows.getAttribute("data-hss-client"), key);
  pp.syncHome(c, { rows: [] }, LIB, "de", null);
  assert.equal(c.querySelector(".verticalSection.TopShows"), null);
});

test("home rows: a Top 10 row waits for its slot instead of landing at the top of the home", () => {
  const d = doc('<div class="homeSectionsContainer"><div class="verticalSection RecentlyAddedShows" data-page="1" style="order: 4"></div></div>');
  const c = d.querySelector(".homeSectionsContainer");
  pp.syncHome(c, DATA, LIB, "en", null);
  assert.equal(c.querySelector(".verticalSection.TopMovies"), null, "its anchor (Recently Watched TV Series) is not there yet");
  assert.ok(c.querySelector(".verticalSection.TopShows[data-hss-client]"));
  c.insertAdjacentHTML("beforeend", '<div class="verticalSection hssEmptySection" data-hss-placeholder="RecentlyWatchedSeries" style="order: 4"></div><div class="verticalSection hssEmptySection" data-hss-placeholder="TopMovies" style="order: 4"></div>');
  pp.syncHome(c, DATA, LIB, "en", null);
  const movies = c.querySelector(".verticalSection.TopMovies[data-hss-client]");
  assert.equal(movies.nextElementSibling, c.querySelector('[data-hss-placeholder="TopMovies"]'), "built in the slot the home layout keeps for it");
  assert.equal(movies.style.order, "4");
});

test("extra rows are registered for the home layout only when there is data", () => {
  assert.deepEqual(pp.extraRows(DATA).map((r) => [r.id, r.after, r.name.de]), [["TopShows", "RecentlyAddedShows", "Top Schweiz: Serien"], ["TopMovies", "RecentlyWatchedSeries", "Top Schweiz: Filme"]]);
  assert.deepEqual(pp.extraRows({ rows: [TOP("popular", "movie", [OWNED])] }).map((r) => r.id), ["TopMovies"]);
  assert.deepEqual(pp.extraRows(undefined), []);
});

test("nav entries in the top bar and the drawer: movies then shows (the library order), once each", () => {
  const d = doc('<div class="MuiStack-root"><a href="#/">Holy Grail</a><a class="MuiButton-root x" href="#/movies?topParentId=2&amp;collectionType=movies">Movies</a><a class="MuiButton-root x" href="#/tv?topParentId=1&amp;collectionType=tvshows"><span class="MuiButton-startIcon"><svg><path d="M0"></path></svg></span>Shows</a></div>' +
    '<div class="mainDrawer"><div class="customMenuOptions"></div></div>');
  pp.navLinks(d, "de");
  pp.navLinks(d, "de");
  assert.equal(d.querySelectorAll(".hssPopularNav").length, 4);
  const bar = [...d.querySelectorAll(".MuiStack-root .hssPopularNav")];
  assert.deepEqual(bar.map((a) => [a.textContent, a.getAttribute("data-hss-kind")]), [["Beliebte Filme", "movie"], ["Beliebte Serien", "tv"]]);
  assert.equal(bar[0].className, "MuiButton-root x hssPopularNav");
  assert.equal(bar[0].previousElementSibling.textContent, "Shows");
  assert.equal(bar[1].previousElementSibling, bar[0]);
  const drawer = [...d.querySelectorAll(".customMenuOptions .hssPopularNav")];
  assert.match(drawer[0].className, /navMenuOption/);
  assert.deepEqual(drawer.map((a) => [a.textContent, a.getAttribute("data-hss-kind")]), [["Beliebte Filme", "movie"], ["Beliebte Serien", "tv"]]);
});

test("nav: a missing entry of one kind is added next to the other, a stale entry without a kind is removed", () => {
  const d = doc('<div class="mainDrawer"><div class="customMenuOptions"><a class="navMenuOption hssPopularNav" href="#/home"><span class="navMenuOptionText">Currently popular</span></a></div></div>');
  pp.navLinks(d, "en");
  assert.deepEqual([...d.querySelectorAll(".hssPopularNav")].map((a) => a.getAttribute("data-hss-kind")), ["movie", "tv"]);
  d.querySelector('.hssPopularNav[data-hss-kind="movie"]').remove();
  pp.navLinks(d, "en");
  assert.deepEqual([...d.querySelectorAll(".hssPopularNav")].map((a) => a.textContent), ["Popular movies", "Popular shows"]);
});

test("nav: a language change relabels both entries everywhere", () => {
  const d = doc('<div class="MuiStack-root"><a class="MuiButton-root" href="#/tv?topParentId=1&amp;collectionType=tvshows">Shows</a></div><div class="mainDrawer"><div class="customMenuOptions"></div></div>' +
    '<div class="skinHeader"><div class="headerRight"><button class="headerSearchButton"></button></div></div>');
  d.documentElement.classList.add("layout-tv");
  pp.navLinks(d, "en");
  pp.navLinks(d, "de");
  const labels = (kind) => [...d.querySelectorAll(`.hssPopularNav[data-hss-kind="${kind}"]`)].map((a) => a.tagName === "BUTTON" ? a.getAttribute("aria-label") + "|" + a.getAttribute("title") : a.textContent);
  assert.deepEqual(labels("movie"), ["Beliebte Filme", "Beliebte Filme", "Beliebte Filme|Beliebte Filme"]);
  assert.deepEqual(labels("tv"), ["Beliebte Serien", "Beliebte Serien", "Beliebte Serien|Beliebte Serien"]);
});

const PLACES = '<div class="MuiStack-root"><a class="MuiButton-root" href="#/tv?topParentId=1&amp;collectionType=tvshows">Shows</a></div><div class="mainDrawer"><div class="customMenuOptions"><a class="navMenuOption navMenuOption-selected" href="#/home">Home</a></div></div>' +
  '<div class="MuiDrawer-paper"><ul><li><a class="MuiListItemButton-root Mui-selected" aria-current="page" href="#/home">Home</a></li><li><a class="MuiListItemButton-root" href="#/home?tab=1"><span class="MuiListItemText-primary">Favourites</span></a></li></ul></div>' +
  '<div class="skinHeader"><div class="headerRight"><button class="headerSearchButton"></button></div></div>';

test("nav: an open page marks its own entries selected in every place (TV button excepted), the other kind not", () => {
  const d = doc(PLACES);
  d.documentElement.classList.add("layout-tv");
  pp.navLinks(d, "en", "movie");
  const on = (kind) => [...d.querySelectorAll(`.hssPopularNav[data-hss-kind="${kind}"]`)].map((e) =>
    [e.closest(".MuiStack-root") ? "bar" : e.closest(".customMenuOptions") ? "drawer" : e.closest(".MuiDrawer-paper") ? "mui" : "tv", e.classList.contains("Mui-selected"), e.classList.contains("navMenuOption-selected"), e.getAttribute("aria-current")]);
  assert.deepEqual(on("movie"), [["bar", true, false, "page"], ["drawer", false, true, "page"], ["mui", true, false, "page"], ["tv", false, false, null]]);
  assert.deepEqual(on("tv"), [["bar", false, false, null], ["drawer", false, false, null], ["mui", false, false, null], ["tv", false, false, null]]);
  assert.ok(d.body.classList.contains("hssPopularOpen"));
  pp.navLinks(d, "en", "tv");
  assert.deepEqual(on("movie").map((x) => x.slice(1)), [[false, false, null], [false, false, null], [false, false, null], [false, false, null]]);
  assert.deepEqual(on("tv").map((x) => x[3]), ["page", "page", "page", null]);
  pp.navLinks(d, "en", null);
  assert.equal(d.querySelectorAll(".hssPopularNav.Mui-selected, .hssPopularNav.navMenuOption-selected, .hssPopularNav[aria-current]").length, 0);
  assert.ok(!d.body.classList.contains("hssPopularOpen"));
  assert.ok(d.querySelector('.MuiDrawer-paper a[href="#/home"]').classList.contains("Mui-selected"), "Jellyfin's own state is left alone");
  assert.equal(d.querySelector('.MuiDrawer-paper a[href="#/home"]').getAttribute("aria-current"), "page");
});

test("nav: while a page is open, the entry Jellyfin marks selected (Home) loses its look by CSS on the body class, which survives React re-renders", () => {
  const rule = (sel) => pp.CSS.split("\n").find((l) => l.startsWith(sel)) || "";
  assert.match(rule("body.hssPopularOpen .MuiDrawer-paper .Mui-selected:not(.hssPopularNav)"), /background-color: transparent !important/);
  assert.match(rule("body.hssPopularOpen .MuiStack-root > .Mui-selected:not(.hssPopularNav)"), /background-color: transparent !important/);
  assert.match(rule("body.hssPopularOpen .navMenuOption-selected:not(.hssPopularNav)"), /background: transparent !important/);
});

test("phone layout: an entry in the app drawer after Favourites", () => {
  const d = doc('<div class="MuiDrawer-root"><div class="MuiDrawer-paper"><ul><li class="it"><a class="MuiListItemButton-root" href="#/home"><span class="MuiListItemText-primary">Home</span></a></li>' +
    '<li class="it"><a class="MuiListItemButton-root Mui-selected" href="#/home?tab=1"><svg><path d="M1"></path></svg><span class="MuiListItemText-primary">Favourites</span></a></li></ul></div></div>');
  pp.navLinks(d, "de");
  pp.navLinks(d, "de");
  const items = d.querySelectorAll(".MuiDrawer-paper .hssPopularNav");
  assert.equal(items.length, 2);
  assert.deepEqual([...items].map((a) => [a.querySelector(".MuiListItemText-primary").textContent, a.getAttribute("data-hss-kind")]), [["Beliebte Filme", "movie"], ["Beliebte Serien", "tv"]]);
  assert.equal(items[0].getAttribute("href"), "#/home");
  assert.ok(!items[0].classList.contains("Mui-selected"));
  assert.equal(items[0].querySelector("path").getAttribute("d").slice(0, 4), "M16 ");
  assert.equal(items[0].closest("li").previousElementSibling.textContent, "Favourites");
  assert.equal(items[1].closest("li").previousElementSibling, items[0].closest("li"));
});

test("TV layout: a header button next to search (TV has no drawer button)", () => {
  const d = doc('<div class="skinHeader"><div class="headerRight"><button class="headerSearchButton"></button></div></div>');
  pp.navLinks(d, "en");
  assert.equal(d.querySelector(".headerRight .hssPopularNav"), null);
  d.documentElement.classList.add("layout-tv");
  pp.navLinks(d, "en");
  pp.navLinks(d, "en");
  const b = d.querySelectorAll(".headerRight .hssPopularNav");
  assert.equal(b.length, 2);
  assert.deepEqual([...b].map((x) => [x.tagName, x.getAttribute("data-hss-kind"), x.getAttribute("title"), x.getAttribute("aria-label"), x.querySelector(".material-icons").className]),
    [["BUTTON", "movie", "Popular movies", "Popular movies", "material-icons movie"], ["BUTTON", "tv", "Popular shows", "Popular shows", "material-icons live_tv"]]);
  assert.equal(b[1].nextElementSibling.className, "headerSearchButton");
});

test("the shows page: tab Popular with its Top, service and genre rows that have something to show", () => {
  const d = doc();
  const page = pp.buildPage(d, DATA, LIB, "en", false, null, "tv", "popular", tabOf("tv"));
  assert.deepEqual([...page.querySelectorAll(".hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-popular-tv-top", "tab-popular-tv-service-8", "tab-popular-tv-genre-comedy", "tab-popular-tv-genre-docs"]);
  assert.deepEqual([...page.querySelectorAll(".hssTopRow h2")].map((h) => h.textContent), ["Top Switzerland", "Netflix", "Comedy", "Docs"]);
  assert.match(page.querySelector(".hssTopRow img.hssTopLogo").getAttribute("src"), /w92\/nf\.png$/);
  assert.equal(page.querySelector("h1").textContent, "Popular shows");
  assert.equal(page.getAttribute("data-hss-kind"), "tv");
  assert.equal(page.getAttribute("data-hss-tab"), "popular");
  assert.match(page.querySelector(".hssPopularSource").textContent, /Netflix.*TMDB.*JustWatch/);
});

test("the movies page: only the film rows; German title", () => {
  const d = doc();
  const page = pp.buildPage(d, DATA, LIB, "de", false, null, "movie", "popular", tabOf("movie"));
  assert.deepEqual([...page.querySelectorAll(".hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-popular-movie-top", "tab-popular-movie-service-8", "tab-popular-movie-genre-drama"]);
  assert.equal(page.querySelector("h1").textContent, "Beliebte Filme");
  assert.equal(page.querySelectorAll(".hssTopCard").length, 3);
});

test("tabs: Popular, Classics & gems, Intriguing (German too), the open one selected; while a tab loads its Top row shows from the injected data", () => {
  const d = doc();
  const page = pp.buildPage(d, DATA, LIB, "en", false, null, "tv", "popular", null);
  const tabs = [...page.querySelectorAll('.hssPopularTabs[role="tablist"] button.hssPopularTab')];
  assert.deepEqual(tabs.map((b) => [b.getAttribute("data-hss-tab"), b.textContent, b.getAttribute("aria-selected")]), [["popular", "Popular", "true"], ["classics", "Classics & gems", "false"], ["intriguing", "Intriguing", "false"]]);
  assert.deepEqual([...page.querySelectorAll(".hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-popular-tv-top"]);
  assert.ok(page.querySelector(".hssPopularLoading"));
  const de = pp.buildPage(d, DATA, LIB, "de", false, null, "movie", "intriguing", false);
  assert.deepEqual([...de.querySelectorAll(".hssPopularTab")].map((b) => b.textContent), ["Beliebt", "Klassiker & Geheimtipps", "Spannend"]);
  assert.equal(de.querySelector('.hssPopularTab[aria-selected="true"]').getAttribute("data-hss-tab"), "intriguing");
  assert.match(de.querySelector(".hssPopularLoading").textContent, /nicht geladen/);
  assert.match(de.querySelector(".hssPopularSource").textContent, /IMDb/);
});

test("rank numbers only on the Top and service rows; genre and region rows are plain posters", () => {
  const d = doc();
  const page = pp.buildPage(d, DATA, LIB, "en", false, null, "tv", "classics", tabOf("tv", "classics"));
  const [top, genre] = page.querySelectorAll(".hssTopRow");
  assert.equal(top.querySelector(".hssTopRank").textContent, "1");
  assert.equal(genre.querySelectorAll(".hssTopRank").length, 0);
  assert.ok([...genre.querySelectorAll(".hssTopCard")].every((c) => c.classList.contains("hssTopNoRank")));
  assert.equal(genre.querySelector("a.hssTopCard").getAttribute("aria-label"), "The Return of the King");
});

test("expandTab: rows with their titles in order, rank only where the row is ranked, unknown keys skipped", () => {
  const t = pp.expandTab({ rows: [{ id: "a", ranked: true, keys: ["movie/121", "gone"] }, { id: "b", ranked: false, keys: ["movie/121"] }], items: { "movie/121": { k: "movie", id: 121 } } });
  assert.deepEqual(t.map((r) => [r.id, r.items.map((i) => [i.id, i.r])]), [["a", [[121, 1]]], ["b", [[121, null]]]]);
  assert.deepEqual(pp.expandTab(null), null);
});

test("request posts only the entry id and mode with the user's token", async () => {
  const calls = [];
  const win = { fetch: async (url, opts) => { calls.push([url, opts]); return { status: 200, json: async () => ({ ok: true, state: "requested", left: 9 }) }; } };
  const api = { accessToken: () => "T".repeat(32), getUrl: (p) => "https://jellyfin.holy-grail.ch/" + p };
  const r = await pp.request(win, api, "tokTV", "now");
  assert.deepEqual(r, { status: 200, body: { ok: true, state: "requested", left: 9 } });
  assert.equal(calls[0][0], "https://jellyfin.holy-grail.ch/hss-popular/request");
  assert.equal(calls[0][1].method, "POST");
  assert.equal(calls[0][1].headers["Content-Type"], "application/json");
  assert.equal(calls[0][1].headers["X-Emby-Token"], "T".repeat(32));
  assert.deepEqual(JSON.parse(calls[0][1].body), { id: "tokTV", mode: "now" });
});

test("fitting the rows measures every row before it changes any (one layout, not one per row)", () => {
  const d = doc('<div class="page"><div class="hssTopScroll"></div><div class="hssTopScroll"></div><div class="hssTopScroll"></div></div>');
  const win = d.defaultView;
  const log = [];
  Object.defineProperty(win, "innerWidth", { value: 1920, configurable: true });
  win.getComputedStyle = () => { log.push("read"); return { paddingLeft: "0", paddingRight: "0", columnGap: "14" }; };
  for (const l of d.querySelectorAll(".hssTopScroll")) {
    Object.defineProperty(l, "clientWidth", { get: () => { log.push("read"); return 1800; } });
    const set = l.style.setProperty.bind(l.style);
    l.style.setProperty = (k, v) => { log.push("write"); set(k, v); };
  }
  pp.fitAll(d.querySelector(".page"));
  assert.equal(log.filter((x) => x === "write").length, 3);
  assert.equal(log.lastIndexOf("read") < log.indexOf("write"), true, log.join(","));
  assert.equal(d.querySelector(".hssTopScroll").style.getPropertyValue("--hss-p"), "200px");
});

test("the page header has a Code for TV button (both pages, both languages)", () => {
  const d = doc();
  for (const kind of ["movie", "tv"]) {
    const b = pp.buildPage(d, DATA, LIB, "en", false, null, kind, "popular", null).querySelector(".hssPopularHead button.hssTvCodeBtn");
    assert.ok(b);
    assert.equal(b.getAttribute("type"), "button");
    assert.equal(b.textContent, "Code for TV");
  }
  assert.equal(pp.buildPage(d, DATA, LIB, "de", false, null, "tv", "popular", null).querySelector(".hssTvCodeBtn").textContent, "Code für TV");
});

test("tvCode posts an empty body with the user's own token, never a user id", async () => {
  const calls = [];
  const win = { fetch: async (url, opts) => { calls.push([url, opts]); return { status: 200, json: async () => ({ code: "ABCDEFGHJK", expires: "2099-10-30T10:10:00+00:00", minutes: 10, user: "jane" }) }; } };
  const api = { accessToken: () => "T".repeat(32), getUrl: (p) => "https://jellyfin.holy-grail.ch/" + p, getCurrentUserId: () => "u1" };
  const r = await pp.tvCode(win, api);
  assert.deepEqual(r, { status: 200, body: { code: "ABCDEFGHJK", expires: "2099-10-30T10:10:00+00:00", minutes: 10, user: "jane" } });
  assert.equal(calls[0][0], "https://jellyfin.holy-grail.ch/hss-popular/tv-code");
  assert.equal(calls[0][1].method, "POST");
  assert.equal(calls[0][1].headers["Content-Type"], "application/json");
  assert.equal(calls[0][1].headers["X-Emby-Token"], "T".repeat(32));
  assert.equal(calls[0][1].body, "{}");
});

test("Code for TV shows the code, the username and how to use it; again replaces it; limit and errors say so", async () => {
  const s = started();
  const answers = [
    { status: 200, body: { code: "ABCDEFGHJK", expires: "2099-10-30T10:10:00+00:00", minutes: 10, user: "jane" } },
    { status: 200, body: { code: "MNPQRSTUVW", expires: "2099-10-30T10:11:00+00:00", minutes: 10, user: "jane" } },
    { status: 429, body: { error: "limit" } },
    { status: 500, body: {} }
  ];
  const posts = [];
  const states = s.win.fetch;
  s.win.fetch = (url, opts) => {
    if (String(url) !== "hss-popular/tv-code") return states(url, opts);
    posts.push(opts);
    const a = answers.shift();
    return Promise.resolve({ status: a.status, json: () => Promise.resolve(a.body) });
  };
  s.click(s.d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await s.tick();
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  let box = s.d.querySelectorAll(".hssPopularPage .hssTvCode");
  assert.equal(box.length, 1);
  assert.equal(box[0].querySelector(".hssTvCodeValue").textContent, "ABCDEFGHJK");
  assert.match(box[0].textContent, /jane/);
  assert.match(box[0].textContent, /password/);
  assert.match(box[0].textContent, /10 min/);
  assert.equal(box[0].getAttribute("role"), "status");
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  box = s.d.querySelectorAll(".hssPopularPage .hssTvCode");
  assert.equal(box.length, 1);
  assert.equal(box[0].querySelector(".hssTvCodeValue").textContent, "MNPQRSTUVW");
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  box = s.d.querySelector(".hssPopularPage .hssTvCode");
  assert.equal(box.querySelector(".hssTvCodeValue"), null);
  assert.match(box.textContent, /5 codes per hour/);
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  assert.match(s.d.querySelector(".hssPopularPage .hssTvCode").textContent, /failed/i);
  assert.equal(posts.length, 4);
  s.win.close();
});

test("the code turns into an expired note when it runs out", async () => {
  const s = started();
  const states = s.win.fetch;
  const expires = new Date(Date.now() + 80).toISOString();
  s.win.fetch = (url, opts) => String(url) === "hss-popular/tv-code"
    ? Promise.resolve({ status: 200, json: () => Promise.resolve({ code: "ABCDEFGHJK", expires, minutes: 10, user: "jane" }) })
    : states(url, opts);
  s.click(s.d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await s.tick();
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  assert.equal(s.d.querySelector(".hssPopularPage .hssTvCodeValue").textContent, "ABCDEFGHJK");
  await new Promise((r) => setTimeout(r, 200));
  const box = s.d.querySelector(".hssPopularPage .hssTvCode");
  assert.equal(box.querySelector(".hssTvCodeValue"), null);
  assert.doesNotMatch(box.textContent, /ABCDEFGHJK/);
  assert.match(box.textContent, /expired/i);
  s.win.close();
});

test("the code box survives a repaint of the page", async () => {
  const s = started();
  const states = s.win.fetch;
  s.win.fetch = (url, opts) => String(url) === "hss-popular/tv-code"
    ? Promise.resolve({ status: 200, json: () => Promise.resolve({ code: "ABCDEFGHJK", expires: "2099-10-30T10:10:00+00:00", minutes: 10, user: "jane" }) })
    : states(url, opts);
  s.click(s.d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await s.tick();
  s.click(s.d.querySelector(".hssTvCodeBtn"));
  await s.tick();
  const before = s.d.querySelector(".hssPopularPage");
  s.click(s.d.querySelector('.hssTopBtn[data-hss-mode="night"]'));
  await s.tick();
  await s.tick();
  assert.notEqual(s.d.querySelector(".hssPopularPage"), before, "the page was rebuilt");
  assert.equal(s.d.querySelector(".hssPopularPage .hssTvCodeValue").textContent, "ABCDEFGHJK");
  s.win.close();
});

function started(data = DATA) {
  const dom = new JSDOM('<html lang="en"><body><header><a class="logo" href="#/">Holy Grail</a><a class="hssPopularNav" data-hss-kind="movie" href="#/home">Popular movies</a><a class="hssPopularNav" data-hss-kind="tv" href="#/home">Popular shows</a></header>' +
    '<div class="MuiDrawer-paper"><ul><li><a class="MuiListItemButton-root Mui-selected" href="#/home">Home</a></li><li><a class="MuiListItemButton-root" href="#/home?tab=1"><span class="MuiListItemText-primary">Favourites</span></a></li></ul></div></body></html>', { url: "https://jellyfin.holy-grail.ch/web/#/home" });
  const win = dom.window;
  let stateCalls = 0;
  win.HssPopular = data;
  win.ApiClient = {
    getCurrentUserId: () => "u1", accessToken: () => "tok", getUrl: (p) => p,
    getJSON: () => Promise.resolve({ Items: [{ Type: "Movie", Id: "jf121", ServerId: "srv", ProviderIds: { Tmdb: "121" } }] })
  };
  const tabCalls = [];
  win.fetch = (url) => {
    const m = /tabs\?kind=(\w+)&tab=(\w+)/.exec(url);
    if (m) { tabCalls.push(m[1] + "/" + m[2]); return Promise.resolve({ status: TABS[m[1] + "/" + m[2]] ? 200 : 404, json: () => Promise.resolve(TABS[m[1] + "/" + m[2]] || {}) }); }
    stateCalls++;
    return Promise.resolve({ status: 200, json: () => Promise.resolve({ entries: {}, left: 5, limit: 5, days: 7 }) });
  };
  win.document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href]");
    if (a && !e.defaultPrevented) { e.preventDefault(); win.history.pushState({}, "", "#/home"); }
  });
  pp.start(win);
  const tick = () => new Promise((r) => setTimeout(r, 20));
  const click = (el) => el.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
  return { win, d: win.document, tick, click, calls: () => stateCalls, tabCalls };
}

test("each nav entry opens its own page; the other entry switches to the other kind", async () => {
  const { win, d, tick, click } = started();
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  assert.equal(d.querySelector(".hssPopularPage h1").textContent, "Popular shows");
  assert.deepEqual([...d.querySelectorAll(".hssPopularPage .hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-popular-tv-top", "tab-popular-tv-service-8", "tab-popular-tv-genre-comedy", "tab-popular-tv-genre-docs"]);
  assert.equal(d.querySelector('.MuiDrawer-paper .hssPopularNav[data-hss-kind="tv"]').getAttribute("aria-current"), "page");
  assert.ok(d.body.classList.contains("hssPopularOpen"));
  click(d.querySelector('.hssPopularNav[data-hss-kind="movie"]'));
  await tick();
  await tick();
  assert.ok(d.querySelector('.MuiDrawer-paper .hssPopularNav[data-hss-kind="movie"]').classList.contains("Mui-selected"));
  assert.ok(!d.querySelector('.MuiDrawer-paper .hssPopularNav[data-hss-kind="tv"]').classList.contains("Mui-selected"));
  click(d.querySelector("a.logo"));
  await tick();
  assert.equal(d.querySelectorAll(".hssPopularNav.Mui-selected, .hssPopularNav[aria-current]").length, 0, "closed: no stale highlight");
  assert.ok(!d.body.classList.contains("hssPopularOpen"));
  click(d.querySelector('.hssPopularNav[data-hss-kind="movie"]'));
  await tick();
  assert.equal(d.querySelectorAll(".hssPopularPage").length, 1);
  assert.equal(d.querySelector(".hssPopularPage h1").textContent, "Popular movies");
  assert.deepEqual([...d.querySelectorAll(".hssPopularPage .hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-popular-movie-top", "tab-popular-movie-service-8", "tab-popular-movie-genre-drama"]);
  win.close();
});

test("the logo (or any nav link) closes the page even when the route stays the same", async () => {
  const { win, d, tick, click } = started();
  click(d.querySelector(".hssPopularNav"));
  await tick();
  assert.ok(d.querySelector(".hssPopularPage"));
  click(d.querySelector("a.logo"));
  await tick();
  assert.equal(d.querySelector(".hssPopularPage"), null);
  win.close();
});

test("reopening within the state TTL builds the page once, no second rebuild", async () => {
  const { win, d, tick, click } = started();
  click(d.querySelector(".hssPopularNav"));
  await tick();
  let built = 0;
  new win.MutationObserver((rs) => rs.forEach((r) => r.addedNodes.forEach((n) => { if (n.classList && n.classList.contains("hssPopularPage")) built++; }))).observe(d.body, { childList: true });
  click(d.querySelector(".hssPopularNav"));
  await tick();
  assert.equal(built, 1, "unchanged request states keep the page");
  win.close();
});

test("no release yet: a red diagonal banner over the poster, kept red (grey only underneath)", () => {
  const d = doc();
  const c = pp.card(d, { item: NONE, jf: null }, "en", false, null);
  assert.ok(c.classList.contains("hssTopNone"));
  assert.ok(c.querySelector(".hssTopPoster"));
  const css = pp.CSS;
  const rule = (sel) => (css.split("\n").find((l) => l.startsWith(sel + " {")) || "");
  assert.equal(rule(".hssTopNone .hssTopPoster::after"), "", "the thin line is gone");
  assert.match(rule(".hssTopBanner"), /rotate\(-30deg\)/);
  assert.match(rule(".hssTopBanner"), /background: #d32f2f/);
  assert.match(rule(".hssTopBanner"), /font-size: calc\(var\(--hss-p\) \* 0\.09\)/);
  assert.match(rule(".hssTopBanner"), /width: 1[5-9]\d%/);
  assert.match(rule(".hssTopNone .hssTopPoster::before"), /filter: grayscale\(1\)/);
  assert.match(rule(".hssTopNone .hssTopPoster::before"), /background: inherit/);
  assert.doesNotMatch(css, /\.hssTopNone[^{]*\.hssTopPoster \{[^}]*filter: grayscale/, "a filter on the poster itself would grey the red line too");
  assert.match(rule(".hssTopNone .hssTopPoster > *"), /z-index: 2/);
  assert.doesNotMatch(rule(".hssTopNone .hssTopPoster > *"), /position/, "badge, season and title stay absolutely placed");
  const owned = pp.card(d, { item: FOUND, jf: null }, "en", false, null);
  assert.equal(owned.classList.contains("hssTopNone"), false);
});

test("every title not in the library carries the TV poster's bottom band: amber edge, dark fill, white circle with arrow, Not downloaded yet; owned titles never", () => {
  const d = doc();
  for (const item of [FOUND, NONE, UNKNOWN]) {
    const c = pp.card(d, { item, jf: null }, "en", false, null);
    const band = c.querySelector(".hssTopPoster > .hssTopBand");
    assert.ok(band, item.t.en);
    assert.ok(band.querySelector(".hssTopBandIcon"));
    assert.equal(band.querySelector(".hssTopBandText").textContent, "Not downloaded yet");
    assert.equal(band.getAttribute("aria-hidden"), "true");
  }
  assert.equal(pp.card(d, { item: FOUND, jf: null }, "de", false, null).querySelector(".hssTopBandText").textContent, "Noch nicht heruntergeladen");
  assert.equal(pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null).querySelector(".hssTopBand"), null);
  const rule = (sel) => (pp.CSS.split("\n").find((l) => l.startsWith(sel + " {")) || "");
  assert.match(rule(".hssTopBand"), /position: absolute; left: 0; right: 0; bottom: 0/);
  assert.match(rule(".hssTopBand"), /height: calc\(var\(--hss-p\) \* 0\.2133\)/, "128 of 900 px like the TV poster");
  assert.match(rule(".hssTopBand"), /border-top: calc\(var\(--hss-p\) \* 0\.0133\) solid #ffb703/);
  assert.match(rule(".hssTopBand"), /background: rgba\(8, 8, 12, 0\.88\)/);
  assert.match(rule(".hssTopBandIcon"), /border-radius: 50%; background: #fff/);
  assert.match(rule(".hssTopBandText"), /white-space: nowrap/);
  assert.match(rule(".hssTopBandText"), /calc\(var\(--hss-p\) \* 0\.07\)/, "fits a plain sans (no narrow font in the browser)");
  assert.ok(pp.card(d, { item: FOUND, jf: null }, "de", false, null).querySelector(".hssTopBand").classList.contains("hssTopBandLong"));
  assert.match(rule(".hssTopBandLong .hssTopBandText"), /font-size: calc\(var\(--hss-p\) \* 0\.052\)/);
});

test("the source has no characters outside the BMP: the injector config drops them (🌙 became ' Tonight'), escapes survive", async () => {
  const fs = await import("node:fs");
  const src = fs.readFileSync(new URL("./popular.js", import.meta.url), "utf8");
  assert.equal(/[\u{10000}-\u{10FFFF}]/u.test(src), false);
  const d = doc();
  const c = pp.card(d, { item: FOUND, jf: null }, "en", false, { entries: {}, left: 5 });
  assert.equal(c.querySelector(".hssTopBtn-night .hssBtnMain").textContent, "🌙 Download tonight");
});

test("phone/tablet (no fitted width): the default poster width is not in em, the rank's big font would multiply it (cards 520 px wide on a 390 px phone)", () => {
  const def = /\.hssTopScroll \{[^}]*--hss-p: ([^;]+);/.exec(pp.CSS);
  assert.ok(def);
  assert.doesNotMatch(def[1], /\d(em|%)$/);
  assert.match(def[1], /^\d+(\.\d+)?(rem|px)$/);
});

test("TV layout: icon-only request buttons side by side (labels were cut to 'To…'), the full hint stays in aria-label/title", () => {
  const d = doc();
  const c = pp.card(d, { item: FOUND, jf: null }, "en", true, { entries: {}, left: 5 });
  const night = c.querySelector(".hssTopBtn-night"), now = c.querySelector(".hssTopBtn-now");
  assert.equal(night.textContent, "🌙");
  assert.equal(now.textContent, "⚡");
  assert.ok(night.classList.contains("hssTopBtn-icon"));
  assert.equal(night.getAttribute("aria-label"), "The Diplomat: Download tonight (lower electricity cost)");
  assert.equal(night.getAttribute("title"), "Download tonight (lower electricity cost)");
  const off = pp.card(d, { item: NONE, jf: null }, "de", true, null);
  assert.equal(off.querySelector(".hssTopBtn-night").textContent, "🌙");
  const desk = pp.card(d, { item: FOUND, jf: null }, "de", false, { entries: {}, left: 5 });
  assert.equal(desk.querySelector(".hssTopBtn-night .hssBtnMain").textContent, "🌙 Heute Nacht laden");
  assert.equal(desk.querySelector(".hssTopBtn-now .hssBtnMain").textContent, "⚡ Jetzt laden");
  const rule = pp.CSS.split("\n").find((l) => l.startsWith(".hssTopBtn-icon {")) || "";
  assert.match(rule, /flex: 1 1 0/);
});

test("TV layout: a row with request buttons explains the icons next to its title (no hover tooltips on a TV)", () => {
  const d = doc();
  const sec = d.createElement("div");
  sec.innerHTML = '<div class="sectionTitleContainer"><h2></h2></div><div class="hssTopScroll"></div>';
  pp.fillRow(sec, [{ item: FOUND, jf: null }], "en", true, { entries: {}, left: 5 });
  const lg = sec.querySelector(".sectionTitleContainer .hssTopLegend");
  assert.ok(lg);
  assert.equal(lg.textContent, "🌙 Download tonight (lower electricity cost) · ⚡ Download now (daytime electricity price)");
  pp.fillRow(sec, [{ item: FOUND, jf: null }], "en", true, { entries: {}, left: 5 });
  assert.equal(sec.querySelectorAll(".hssTopLegend").length, 1);
  pp.fillRow(sec, [{ item: OWNED, jf: { id: "x", server: "s" } }], "en", true, null);
  assert.equal(sec.querySelector(".hssTopLegend"), null, "no buttons, no legend");
  pp.fillRow(sec, [{ item: FOUND, jf: null }], "en", false, { entries: {}, left: 5 });
  assert.equal(sec.querySelector(".hssTopLegend"), null, "desktop keeps its labels");
});

test("a page opened again at the same width gets its poster size before it is attached (no measuring layout); another width is measured", () => {
  const d = doc('<div class="page"><div class="hssTopScroll"></div><div class="hssTopScroll"></div></div>');
  const page = d.querySelector(".page");
  assert.equal(pp.prefit(page, null, 1920), false);
  assert.equal(pp.prefit(page, { width: 1280, p: 150 }, 1920), false);
  assert.equal(page.querySelector(".hssTopScroll").style.getPropertyValue("--hss-p"), "");
  assert.equal(pp.prefit(page, { width: 1920, p: 150 }, 1920), true);
  for (const l of page.querySelectorAll(".hssTopScroll")) assert.equal(l.style.getPropertyValue("--hss-p"), "150px");
  assert.equal(pp.prefit(page, { width: 1920, p: null }, 1920), true);
  assert.equal(page.querySelector(".hssTopScroll").style.getPropertyValue("--hss-p"), "", "too narrow to fit: the rows scroll");
});

test("fitAll answers the size it set, so the page can remember it", () => {
  const d = doc('<div class="page"><div class="hssTopScroll"></div></div>');
  const win = d.defaultView;
  Object.defineProperty(win, "innerWidth", { value: 1920, configurable: true });
  win.getComputedStyle = () => ({ paddingLeft: "0", paddingRight: "0", columnGap: "14" });
  Object.defineProperty(d.querySelector(".hssTopScroll"), "clientWidth", { get: () => 1800 });
  const p = pp.fitAll(d.querySelector(".page"));
  assert.equal(p, 200);
  assert.equal(pp.fitAll(doc('<div class="page"></div>').querySelector(".page")), undefined);
});

test("daily cap used up for everyone: buttons disabled with an honest hint (no silent no-op)", () => {
  const d = doc();
  const c = pp.card(d, { item: FOUND, jf: null }, "en", false, { entries: { tokTV: { state: "requestable" } }, left: 4, limit: 10, days: 7, dailyFull: true });
  assert.ok([...c.querySelectorAll(".hssTopBtn")].every((b) => b.disabled));
  assert.match(c.querySelector(".hssTopHint").textContent, /today/i);
  const de = pp.card(d, { item: FOUND, jf: null }, "de", false, { entries: {}, left: 4, limit: 10, days: 7, dailyFull: true });
  assert.match(de.querySelector(".hssTopHint").textContent, /heute/i);
});

test("a double tap while the first library load is in flight opens one page, not two", async () => {
  const { win, d, tick, click } = started();
  let release;
  const gate = new Promise((r) => { release = r; });
  win.ApiClient.getJSON = () => gate.then(() => ({ Items: [] }));
  click(d.querySelector(".hssPopularNav"));
  click(d.querySelector(".hssPopularNav"));
  release();
  await tick();
  await tick();
  assert.equal(d.querySelectorAll(".hssPopularPage").length, 1);
  win.close();
});

test("closing while the first library load is in flight leaves no page behind", async () => {
  const { win, d, tick, click } = started();
  let release;
  const gate = new Promise((r) => { release = r; });
  win.ApiClient.getJSON = () => gate.then(() => ({ Items: [] }));
  click(d.querySelector(".hssPopularNav"));
  click(d.querySelector("a.logo"));
  release();
  await tick();
  await tick();
  assert.equal(d.querySelectorAll(".hssPopularPage").length, 0);
  win.close();
});

test("cards not in the library open the details overlay: the poster is a button with the title's key, owned cards keep their link", () => {
  const d = doc();
  const found = pp.card(d, { item: FOUND, jf: null }, "en", false, null);
  const open = found.querySelector(".hssTopPoster");
  assert.equal(open.tagName, "BUTTON");
  assert.ok(open.classList.contains("hssTopOpen"));
  assert.equal(open.getAttribute("type"), "button");
  assert.equal(open.getAttribute("data-hss-key"), "tv/202");
  assert.equal(open.getAttribute("aria-label"), "The Diplomat: details");
  assert.equal(pp.card(d, { item: NONE, jf: null }, "en", false, null).querySelector(".hssTopOpen").getAttribute("data-hss-key"), "movie/404");
  assert.equal(pp.card(d, { item: UNKNOWN, jf: null }, "en", false, null).querySelector(".hssTopOpen").getAttribute("data-hss-key"), "rank/tv/5");
  const owned = pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null);
  assert.equal(owned.querySelector(".hssTopOpen"), null);
  assert.equal(owned.querySelector(".hssTopPoster").tagName, "DIV");
  assert.match(pp.CSS, /button\.hssTopPoster \{[^}]*border: 0/);
});

const INFO = { k: "tv", id: 202, t: { en: "The Diplomat" }, o: { en: "A diplomat." }, y: 2023, g: { en: ["Drama"] }, rt: 50, ns: 4, cert: null, p: { en: "/d.jpg" }, b: "/db.jpg", imdb: "tt1", sc: {}, cast: [], v: [] };

function withDetails(states) {
  const s = started();
  const posts = [];
  let st = states || { entries: { tokTV: { state: "requestable" } }, left: 5, limit: 10, days: 7 };
  const tabs = s.win.fetch;
  s.win.fetch = (url, opts) => {
    if (String(url).startsWith("hss-popular/tabs")) return tabs(url, opts);
    if (String(url).startsWith("hss-popular/details")) return Promise.resolve({ status: String(url).includes("detTV") ? 200 : 404, json: () => Promise.resolve({ details: INFO }) });
    if (opts && opts.method === "POST") {
      posts.push(JSON.parse(opts.body));
      st = { entries: { tokTV: { state: "requested", badge: "night" } }, left: 4, limit: 10, days: 7 };
      return Promise.resolve({ status: 200, json: () => Promise.resolve({ ok: true }) });
    }
    return Promise.resolve({ status: 200, json: () => Promise.resolve(st) });
  };
  s.win.ApiClient.getUrl = (p, q) => p + (q ? "?" + new URLSearchParams(q) : "");
  dt.start(s.win);
  s.key = (k, code) => s.win.dispatchEvent(new s.win.KeyboardEvent("keydown", { key: k, keyCode: code, bubbles: true, cancelable: true }));
  s.posts = posts;
  return s;
}

test("popular page: a card opens the overlay on top with the same request buttons; Back closes only the overlay, then the page", async () => {
  const { win, d, tick, click, key } = withDetails();
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  const card = d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="tv/202"]');
  card.focus();
  click(card);
  await tick();
  await tick();
  const o = d.querySelector(".hssDetails");
  assert.ok(o);
  assert.equal(o.querySelector("h1").textContent, "The Diplomat");
  assert.equal(o.querySelector(".hssDetailsOverview").textContent, "A diplomat.");
  assert.deepEqual([...o.querySelectorAll(".hssDetailsActions button[data-hss-x]")].map((b) => [b.getAttribute("data-hss-x"), b.getAttribute("data-hss-mode"), b.querySelector(".hssBtnMain").textContent, b.querySelector(".hssBtnSub").textContent]), [["tokTV", "night", "\uD83C\uDF19 Download tonight", "lower electricity cost"], ["tokTV", "now", "⚡ Download now", "daytime electricity price"]]);
  const ode = pp.actionsFor(d, FOUND, "de", false, null, true);
  assert.deepEqual([...ode.querySelectorAll("button")].map((b) => [b.querySelector(".hssBtnMain").textContent, b.querySelector(".hssBtnSub").textContent]), [["🌙 Heute Nacht herunterladen", "günstigerer Strom"], ["⚡ Jetzt herunterladen", "Tagesstrompreis"]]);
  assert.ok(d.querySelector(".hssPopularPage"), "the page stays below");
  key("Escape", 27);
  assert.equal(d.querySelector(".hssDetails"), null);
  assert.ok(d.querySelector(".hssPopularPage"), "only the top layer closed");
  assert.equal(d.activeElement.getAttribute("data-hss-key"), "tv/202");
  key("Escape", 27);
  assert.equal(d.querySelector(".hssPopularPage"), null);
  win.close();
});

test("overlay buttons request like the card's and the overlay then shows the new state", async () => {
  const { win, d, tick, click, posts } = withDetails();
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  click(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="tv/202"]'));
  await tick();
  click(d.querySelector('.hssDetails .hssTopBtn[data-hss-mode="night"]'));
  await tick();
  await tick();
  assert.deepEqual(posts, [{ id: "tokTV", mode: "night" }]);
  assert.equal(d.querySelector(".hssDetails .hssTopState").textContent, "\uD83C\uDF19 Tonight");
  assert.equal(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="tv/202"]').closest(".hssTopCard").querySelector(".hssTopState").textContent, "\uD83C\uDF19 Tonight");
  win.close();
});

test("no release and unidentified titles open the overlay too: disabled buttons, or only the name", async () => {
  const { win, d, tick, click } = withDetails();
  click(d.querySelector('.hssPopularNav[data-hss-kind="movie"]'));
  await tick();
  await tick();
  click(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="movie/404"]'));
  await tick();
  let o = d.querySelector(".hssDetails");
  assert.equal(o.querySelector("h1").textContent, "No Release");
  assert.ok([...o.querySelectorAll(".hssDetailsActions button")].every((b) => b.disabled));
  assert.match(o.querySelector(".hssDetailsActions .hssTopHint").textContent, /checked 21 Oct/);
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  await tick();
  click(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="rank/tv/1"]'));
  await tick();
  o = d.querySelector(".hssDetails");
  assert.equal(o.querySelector("h1").textContent, "Instadocs");
  assert.match(o.querySelector(".hssDetailsActions .hssTopHint").textContent, /not identified/);
  win.close();
});

test("a link in the overlay (IMDb, TMDB) does not close the page below", async () => {
  const { win, d, tick, click } = withDetails();
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  click(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="tv/202"]'));
  await tick();
  await tick();
  d.querySelector(".hssDetails .hssDetailsLink").addEventListener("click", (e) => e.preventDefault());
  click(d.querySelector(".hssDetails .hssDetailsLink"));
  await tick();
  assert.ok(d.querySelector(".hssPopularPage"));
  assert.ok(d.querySelector(".hssDetails"));
  win.close();
});

test("a nav link closes page and overlay alike (route change pattern)", async () => {
  const { win, d, tick, click } = withDetails();
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  click(d.querySelector('.hssPopularPage .hssTopOpen[data-hss-key="tv/202"]'));
  await tick();
  win.HssDetails.close(false);
  click(d.querySelector("a.logo"));
  await tick();
  assert.equal(d.querySelector(".hssPopularPage"), null);
  win.close();
});

test("rank digits: opaque page-colour fill under a doubled outer stroke, so overlapping glyph contours draw no inner lines", () => {
  const rule = pp.CSS.split("\n").find((l) => l.startsWith(".hssTopRank {")) || "";
  assert.match(rule, /paint-order: stroke fill/);
  assert.match(rule, /(^|[ ;])color: var\(--hss-rank-bg, #101010\)/);
  assert.match(rule, /-webkit-text-stroke: 0\.06em/);
  assert.doesNotMatch(rule, /color: transparent/);
  assert.match(rule, /z-index: 0/);
  assert.match(pp.CSS, /\.hssTopPoster \{[^}]*z-index: 1/);
  assert.match(pp.CSS, /\.hssTopRank-2 \{[^}]*font-size/);
});

test("hideTrending hides library tile, placeholders and the automatic lists; the household's own lists stay (owner 2026-11-16)", () => {
  const d = doc('<div class="card" data-id="lib1"></div><div class="listItem" data-id="set1"></div><div class="card" data-id="own1"></div><div class="card" data-id="ph1"></div><div class="card" data-id="real1"></div>');
  const hide = { lib: "lib1", sets: ["set1", "own1"], user: ["own1"], items: ["ph1"] };
  assert.equal(pp.hideTrending(d, hide), 3);
  assert.deepEqual([...d.querySelectorAll(".hssTrendingHidden")].map((e) => e.getAttribute("data-id")), ["lib1", "set1", "ph1"]);
  assert.equal(pp.hideTrending(d, hide), 0);
  assert.match(pp.CSS, /\.hssTrendingHidden \{ display: none !important; \}/);
});

test("hideTrending without the own-list ids hides every list (older data entry)", () => {
  const d = doc('<div class="card" data-id="set1"></div><div class="card" data-id="own1"></div>');
  assert.equal(pp.hideTrending(d, { lib: [], sets: ["set1", "own1"], items: [] }), 2);
});

test("hideTrending on an own list's page shows its placeholders (band and download flow like the TV); on an automatic list's page and elsewhere they stay hidden", () => {
  const d = doc('<div class="card" data-id="lib1"></div><div class="card" data-id="ph1"></div><div class="card" data-id="real1"></div>');
  const hide = { lib: "lib1", sets: ["set1", "own1"], user: ["own1"], items: ["ph1"] };
  const ph = () => d.querySelector('[data-id="ph1"]').classList.contains("hssTrendingHidden");
  assert.equal(pp.hideTrending(d, hide), 2);
  assert.equal(ph(), true);
  d.defaultView.location.hash = "#/details?id=own1&serverId=srv";
  pp.hideTrending(d, hide);
  assert.equal(ph(), false, "on the own list's page");
  assert.ok(d.querySelector('[data-id="lib1"]').classList.contains("hssTrendingHidden"), "library tile stays hidden");
  d.defaultView.location.hash = "#/details?id=set1&serverId=srv";
  pp.hideTrending(d, hide);
  assert.equal(ph(), true, "on an automatic list's page");
  d.defaultView.location.hash = "#/details?id=real1&serverId=srv";
  pp.hideTrending(d, hide);
  assert.equal(ph(), true, "on any other page");
  d.defaultView.location.hash = "#/details?id=own10";
  pp.hideTrending(d, hide);
  assert.equal(ph(), true, "the id must match exactly");
});

test("hideTrending hides both trending libraries when lib is a list", () => {
  const d = doc('<div class="card" data-id="lib1"></div><div class="card" data-id="lib2"></div><div class="card" data-id="ep1"></div><div class="card" data-id="real1"></div>');
  assert.equal(pp.hideTrending(d, { lib: ["lib1", "lib2"], sets: [], items: ["ep1"] }), 3);
  assert.deepEqual([...d.querySelectorAll(".hssTrendingHidden")].map((e) => e.getAttribute("data-id")), ["lib1", "lib2", "ep1"]);
});

test("hideTrending without data does nothing", () => {
  const d = doc('<div class="card" data-id="lib1"></div>');
  assert.equal(pp.hideTrending(d, undefined), 0);
  assert.equal(pp.hideTrending(d, {}), 0);
  assert.equal(d.querySelectorAll(".hssTrendingHidden").length, 0);
});

test("owned card: the subtle TV icon of native cards in the poster (hover overlay on desktop, own tap target on phones), not in the TV layout, never on titles not in the library", () => {
  const d = doc();
  d.defaultView.HssPlayTv = dt.playTv;
  const card = pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null);
  assert.equal(card.querySelector(".hssPlayTv"), null, "no big blue button");
  assert.equal(card.querySelector(".hssTopActions"), null);
  const b = card.querySelector(".hssTopPoster > .hssCardTvOverlay > .cardOverlayButton-br > .hssCardTv.cardOverlayButton-hover");
  assert.ok(b);
  assert.ok(b.querySelector(".material-icons.tv"));
  assert.equal(b.getAttribute("data-hss-play"), "jf121");
  assert.equal(b.getAttribute("data-hss-play-type"), "Movie");
  assert.equal(b.getAttribute("aria-label"), "The Return of the King: Play on TV");
  assert.equal(b.getAttribute("title"), "Play on TV");
  assert.match(dt.CSS, /\.hssCardTvOverlay \.cardOverlayButton-hover \{ opacity: 1; \}/, "Jellyfin hides hover buttons outside .card:hover");
  assert.equal(pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", true, null).querySelector("[data-hss-play]"), null);
  assert.equal(pp.card(d, { item: FOUND, jf: null }, "en", false, null).querySelector("[data-hss-play]"), null);
  const show = pp.card(d, { item: { ...FOUND, id: 999 }, jf: LIB["tv/999"] }, "de", false, null).querySelector("[data-hss-play]");
  assert.equal(show.getAttribute("data-hss-play-type"), "Series");
  assert.equal(show.getAttribute("title"), "Auf TV abspielen");
  const phone = doc();
  phone.defaultView.HssPlayTv = dt.playTv;
  phone.defaultView.matchMedia = (q) => ({ matches: !/hover: hover/.test(q), media: q });
  const t = pp.card(phone, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null).querySelector(".hssTopPoster > .hssCardTv.hssCardTvTouch");
  assert.ok(t, "phone: small round icon in the poster");
  assert.equal(t.getAttribute("data-hss-play"), "jf121");
  assert.equal(t.closest(".hssCardTvOverlay"), null);
  const bare = doc();
  assert.equal(pp.card(bare, { item: OWNED, jf: LIB["movie/121"] }, "en", false, null).querySelector("[data-hss-play]"), null, "without details.js: no icon");
});

test("popular page: the TV icon opens the TV picker and keeps the page open", async () => {
  const { win, d, tick, click } = withDetails();
  const fetch = win.fetch;
  win.fetch = (u, o) => String(u).startsWith("Sessions") ? Promise.resolve({ status: 200, json: () => Promise.resolve([]) }) : fetch(u, o);
  try {
    click(d.querySelector('.hssPopularNav[data-hss-kind="movie"]'));
    await tick();
    await tick();
    const b = d.querySelector('.hssPopularPage .hssCardTv[data-hss-play="jf121"]');
    assert.ok(b);
    click(b);
    await tick();
    assert.ok(d.querySelector(".hssPopularPage"), "page still open");
    assert.ok(d.querySelector(".hssPlayMenu"), "picker open");
  } finally {
    win.close();
  }
});

test("a row repaints once the Play on TV helper is there", () => {
  const d = doc('<div class="sec"><div class="sectionTitleContainer"></div><div class="hssTopScroll"></div></div>');
  const sec = d.querySelector(".sec");
  const entries = [{ item: OWNED, jf: LIB["movie/121"] }];
  pp.fillRow(sec, entries, "en", false, null);
  assert.equal(sec.querySelector("[data-hss-play]"), null);
  d.defaultView.HssPlayTv = dt.playTv;
  assert.notEqual(pp.rowKey(entries, "en", null, d), pp.rowKey(entries, "en", null, doc()));
});

const SUGGEST_A = { k: "tv", id: 501, s: 2, r: 1, y: 2025, t: { en: "Severance", de: "Severance" }, p: { en: "/sev.jpg" }, o: false, f: "1080p", x: "tokSev", d: "detSEVxxxxxxxxxxxxxxx" };
const SUGGEST_B = { k: "tv", id: 999, s: 1, r: 1, y: 2024, t: { en: "Owned Horror", de: "Eigener Horror" }, p: { en: "/oh.jpg" }, o: true, f: null };
const DATA_S = { ...DATA, rows: DATA.rows.map((r) => r.id === "tab-classics-tv-top" ? { ...r, items: [SUGGEST_A] } : r.id === "tab-intriguing-tv-top" ? { ...r, items: [SUGGEST_B, SUGGEST_A] } : r) };

test("home: Top Classics & gems and Top Intriguing right after Top Switzerland, names per language", () => {
  assert.deepEqual(pp.extraRows(DATA_S).map((r) => [r.id, r.after, r.name.de]), [
    ["TopShows", "RecentlyAddedShows", "Top Schweiz: Serien"],
    ["ClassicsShows", "TopShows", "Top Klassiker & Geheimtipps: Serien"],
    ["IntriguingShows", "ClassicsShows", "Top Spannend: Serien"],
    ["TopMovies", "RecentlyWatchedSeries", "Top Schweiz: Filme"]
  ]);
  assert.deepEqual(pp.extraRows(DATA).map((r) => r.id), ["TopShows", "TopMovies"], "no lists published: no slots");
});

test("home: without Top Switzerland they follow Recently Added Shows; a hidden one leaves no slot and the next takes its place", () => {
  const noTop = { ...DATA_S, rows: DATA_S.rows.map((r) => r.id === "tab-popular-tv-top" ? { ...r, items: [] } : r) };
  assert.deepEqual(pp.extraRows(noTop).map((r) => [r.id, r.after]), [["ClassicsShows", "RecentlyAddedShows"], ["IntriguingShows", "ClassicsShows"], ["TopMovies", "RecentlyWatchedSeries"]]);
  assert.deepEqual(pp.extraRows(DATA_S, ["ClassicsShows"]).map((r) => [r.id, r.after]), [["TopShows", "RecentlyAddedShows"], ["IntriguingShows", "TopShows"], ["TopMovies", "RecentlyWatchedSeries"]]);
  assert.deepEqual(pp.extraRows(DATA_S, ["ClassicsShows", "IntriguingShows"]).map((r) => r.id), ["TopShows", "TopMovies"]);
  assert.deepEqual(pp.extraRows(DATA_S, ["TopShows"]).map((r) => r.id), ["TopShows", "ClassicsShows", "IntriguingShows", "TopMovies"], "Top 10 cannot be hidden");
});

test("home: the Top cards after Top Switzerland, missing titles dimmed with 🌙 / ⚡ and the band, owned the real item; hidden = removed", () => {
  const d = doc('<div class="homeSectionsContainer"><div class="verticalSection RecentlyAddedShows" data-page="1" style="order: 4"></div><div class="verticalSection hssEmptySection" data-hss-placeholder="RecentlyWatchedSeries" style="order: 4"></div></div>');
  const c = d.querySelector(".homeSectionsContainer");
  pp.syncHome(c, DATA_S, LIB, "en", null);
  const ids = [...c.querySelectorAll(".verticalSection")].map((s) => s.classList.contains("hssTopRow") ? [...s.classList].find((k) => /^(Top|Classics|Intriguing)(Shows|Movies)$/.test(k)) : s.getAttribute("data-hss-placeholder") || "RecentlyAddedShows");
  assert.deepEqual(ids, ["RecentlyAddedShows", "TopShows", "ClassicsShows", "IntriguingShows", "RecentlyWatchedSeries", "TopMovies"]);
  const intr = c.querySelector(".verticalSection.ClassicsShows[data-hss-client]");
  assert.equal(intr.querySelector("h2").textContent, "Top Classics & gems: Series");
  const card = intr.querySelector(".hssTopCard");
  assert.ok(card.classList.contains("hssTopDim"));
  assert.deepEqual([...card.querySelectorAll("button[data-hss-x]")].map((b) => b.getAttribute("data-hss-mode")), ["night", "now"]);
  assert.ok(card.querySelector(".hssTopBand"));
  assert.equal(card.querySelector(".hssTopSeason").textContent, "S2", "the latest aired season, like every series row");
  const horror = c.querySelector(".verticalSection.IntriguingShows[data-hss-client]");
  assert.equal(horror.querySelector("h2").textContent, "Top Intriguing: Series");
  assert.equal(horror.querySelector("a.hssTopCard").getAttribute("href"), "#/details?id=jf999&serverId=srv");
  pp.syncHome(c, DATA_S, LIB, "de", null, ["IntriguingShows"]);
  assert.equal(c.querySelector(".verticalSection.IntriguingShows"), null);
  assert.equal(c.querySelector(".verticalSection.ClassicsShows h2").textContent, "Top Klassiker & Geheimtipps: Serien");
});

test("Settings → Home: a ticked box per Classics & gems / Intriguing row (on by default), German labels, built once; unticking reports the hidden rows", () => {
  const d = doc('<div class="homeScreenSettingsContainer"><div class="selectContainer"></div></div>');
  const changes = [];
  pp.homeSettings(d, DATA_S, "en", [], (h) => changes.push(h));
  pp.homeSettings(d, DATA_S, "en", [], (h) => changes.push(h));
  const box = d.querySelectorAll(".hssHomeRowsSettings");
  assert.equal(box.length, 1);
  assert.equal(box[0].parentNode.firstElementChild, box[0], "first in the home settings");
  const inputs = [...box[0].querySelectorAll("input[type=checkbox]")];
  assert.deepEqual(inputs.map((i) => [i.getAttribute("data-hss-row"), i.checked]), [["ClassicsShows", true], ["IntriguingShows", true]]);
  assert.deepEqual([...box[0].querySelectorAll("label")].map((l) => l.textContent), ["Top Classics & gems: Series", "Top Intriguing: Series"]);
  inputs[1].checked = false;
  inputs[1].dispatchEvent(new d.defaultView.Event("change", { bubbles: true }));
  assert.deepEqual(changes, [["IntriguingShows"]]);
  const de = doc('<div class="homeScreenSettingsContainer"></div>');
  pp.homeSettings(de, DATA_S, "de", ["ClassicsShows"], () => {});
  assert.deepEqual([...de.querySelectorAll(".hssHomeRowsSettings input")].map((i) => i.checked), [false, true]);
  assert.match(de.querySelector(".hssHomeRowsSettings h2").textContent, /Startseite/);
  assert.equal(pp.homeSettings(doc(), DATA_S, "en", [], () => {}), null, "not on the settings page: nothing");
});

test("hidden rows are the user's own display preferences (every browser and phone of the account), only known row ids", async () => {
  const saved = [];
  const api = {
    getCurrentUserId: () => "u1",
    getDisplayPreferences: (id, uid, client) => { saved.push(["get", id, uid, client]); return Promise.resolve({ Id: id, CustomPrefs: { hiddenRows: "IntriguingShows,TopShows,<x>", other: "1" } }); },
    updateDisplayPreferences: (id, obj, uid, client) => { saved.push(["set", id, uid, client, obj.CustomPrefs]); return Promise.resolve(); }
  };
  assert.deepEqual(await pp.loadHidden(api), ["IntriguingShows"]);
  await pp.saveHidden(api, ["ClassicsShows", "IntriguingShows"]);
  assert.deepEqual(saved[0], ["get", "hss-home", "u1", "hss"]);
  assert.deepEqual(saved.at(-1), ["set", "hss-home", "u1", "hss", { hiddenRows: "ClassicsShows,IntriguingShows", other: "1" }]);
  const failing = { getCurrentUserId: () => "u1", getDisplayPreferences: () => Promise.reject(new Error("404")) };
  assert.deepEqual(await pp.loadHidden(failing), [], "no preference stored: every row on");
});

test("started: a row the user hid is not on their home; ticking it again in Settings brings it back", async () => {
  const dom = new JSDOM('<html lang="en"><body><div class="homeScreenSettingsContainer"></div></body></html>', { url: "https://jellyfin.holy-grail.ch/web/#/mypreferenceshome" });
  const win = dom.window;
  let prefs = { hiddenRows: "IntriguingShows" };
  win.HssPopular = DATA_S;
  win.ApiClient = {
    getCurrentUserId: () => "u1", accessToken: () => "tok", getUrl: (p) => p,
    getJSON: () => Promise.resolve({ Items: [] }),
    getDisplayPreferences: () => Promise.resolve({ Id: "hss-home", CustomPrefs: { ...prefs } }),
    updateDisplayPreferences: (id, obj) => { prefs = obj.CustomPrefs; return Promise.resolve(); }
  };
  win.fetch = () => Promise.resolve({ status: 200, json: () => Promise.resolve({ entries: {}, left: 5, limit: 5, days: 7 }) });
  pp.start(win);
  const tick = () => new Promise((r) => setTimeout(r, 20));
  try {
    await tick();
    await tick();
    assert.deepEqual(win.HssExtraRows.map((r) => r.id), ["TopShows", "ClassicsShows", "TopMovies"]);
    const horror = win.document.querySelector('.hssHomeRowsSettings input[data-hss-row="IntriguingShows"]');
    assert.equal(horror.checked, false);
    horror.checked = true;
    horror.dispatchEvent(new win.Event("change", { bubbles: true }));
    await tick();
    assert.equal(prefs.hiddenRows, "");
    assert.deepEqual(win.HssExtraRows.map((r) => r.id), ["TopShows", "ClassicsShows", "IntriguingShows", "TopMovies"]);
  } finally {
    win.close();
  }
});

test("Settings → Home: the checkboxes are parsed markup (is=emby-checkbox), not createElement options, which Jellyfin's polyfill breaks on", () => {
  const d = doc('<div class="homeScreenSettingsContainer"></div>');
  const create = d.createElement.bind(d);
  d.createElement = (tag, opts) => { if (opts !== undefined) throw new TypeError("t.toLowerCase is not a function"); return create(tag); };
  const box = pp.homeSettings(d, DATA_S, "en", [], () => {});
  assert.deepEqual([...box.querySelectorAll('input[is="emby-checkbox"].emby-checkbox')].map((i) => i.getAttribute("data-hss-row")), ["ClassicsShows", "IntriguingShows"]);
  assert.deepEqual([...box.querySelectorAll(".checkboxLabel")].map((s) => s.textContent), ["Top Classics & gems: Series", "Top Intriguing: Series"]);
});

// Season choice (owner 2026-11-30): a series card offers its seasons, a season over 30 episodes in parts of 25; each season or part is 1 of the 10.
const SERIES = Object.assign({}, FOUND, { ss: [[1, 10], [2, 10], [3, 61]] });
const SEASON_STATES = { entries: { tokTV: { state: "requestable", badge: null, requested: 2, seasons: { "1": { state: "owned", badge: null }, "2": { state: "requested", badge: "night" } }, chunks: { "3:0": { state: "queued" }, "3:1": { state: "failed" } } } }, left: 5, limit: 10, days: 7 };

function rows(p) {
  return [...p.querySelectorAll(".hssSeasonRow")].map((r) => {
    const box = r.querySelector("input[type=checkbox]");
    return [r.querySelector(".hssSeasonName").textContent, r.querySelector(".hssSeasonState") ? r.querySelector(".hssSeasonState").textContent : null, box ? box.disabled : null];
  });
}

test("series card: the buttons open the season choice, the card says how many are on their way; films and old data request at once", () => {
  const d = doc();
  const a = pp.actionsFor(d, SERIES, "en", false, SEASON_STATES, false);
  assert.deepEqual([...a.querySelectorAll("button")].map((b) => [b.getAttribute("data-hss-mode"), b.hasAttribute("data-hss-pick")]), [["night", true], ["now", true]]);
  assert.equal(a.querySelector(".hssTopHint").textContent, "✓ 2 requested");
  assert.ok(!pp.actionsFor(d, FOUND, "en", false, null, false).querySelector("[data-hss-pick]"));
  assert.ok(!pp.actionsFor(d, Object.assign({}, FOUND, { k: "movie", ss: undefined }), "en", false, null, false).querySelector("[data-hss-pick]"));
});

test("season choice: owned and requested seasons shown with their state, a big season in parts of 25 with the last one shorter", () => {
  const p = pp.seasonPicker(doc(), SERIES, "night", "en", SEASON_STATES);
  assert.equal(p.getAttribute("role"), "dialog");
  assert.equal(p.querySelector("h2").textContent, "The Diplomat: which seasons?");
  assert.deepEqual(rows(p), [
    ["Season 1 · 10 episodes", "✓ In the library", null],
    ["Season 2 · 10 episodes", "🌙 Tonight", null],
    ["Episodes 1–25", "⏳ Queued", null],
    ["Episodes 26–50", "⚠️ Failed, ask again", false],
    ["Episodes 51–61", null, false]
  ]);
  assert.equal(p.querySelector(".hssSeasonGroup").textContent, "Season 3 · 61 episodes, in parts of 25");
  assert.equal(p.querySelector(".hssSeasonsHint").textContent, "Each season or part counts as 1 of your requests (5 left).");
  const go = p.querySelector(".hssSeasonsGo");
  assert.ok(go.disabled);
  assert.equal(go.textContent, "🌙 Download tonight");
});

test("season choice in German, limit: no more boxes than requests left", () => {
  const st = JSON.parse(JSON.stringify(SEASON_STATES));
  st.left = 1;
  st.entries.tokTV.seasons = {};
  st.entries.tokTV.chunks = {};
  const d = doc();
  const p = pp.seasonPicker(d, SERIES, "now", "de", st);
  assert.equal(p.querySelector("h2").textContent, "Diplomatische Beziehungen: welche Staffeln?");
  assert.deepEqual(rows(p).map((r) => r[0]), ["Staffel 1 · 10 Folgen", "Staffel 2 · 10 Folgen", "Folgen 1–25", "Folgen 26–50", "Folgen 51–61"]);
  const boxes = [...p.querySelectorAll("input[type=checkbox]")];
  boxes[1].checked = true;
  boxes[1].dispatchEvent(new d.defaultView.Event("change", { bubbles: true }));
  assert.deepEqual(boxes.map((b) => b.disabled), [true, false, true, true, true]);
  assert.equal(p.querySelector(".hssSeasonsGo").textContent, "⚡ Jetzt herunterladen: 1");
  assert.ok(!p.querySelector(".hssSeasonsGo").disabled);
  assert.deepEqual(pp.pickedSeasons(p), [{ season: 2 }]);
});

function startedSeasons(states, data) {
  const s = started(data);
  const posts = [];
  let st = states;
  s.win.fetch = (url, opts) => {
    if (opts && opts.method === "POST") {
      posts.push(JSON.parse(opts.body));
      return Promise.resolve({ status: 200, json: () => Promise.resolve({ ok: true, state: "queued", left: 3 }) });
    }
    return Promise.resolve({ status: 200, json: () => Promise.resolve(st) });
  };
  s.posts = posts;
  s.key = (k, code) => s.win.dispatchEvent(new s.win.KeyboardEvent("keydown", { key: k, keyCode: code, bubbles: true, cancelable: true }));
  return s;
}

test("popular page: pick two parts of a big season, one request each (season + part), then the choice closes; Escape closes only the choice", async () => {
  const data = JSON.parse(JSON.stringify(DATA));
  data.rows[3].items = [SERIES];
  const s = startedSeasons(SEASON_STATES, data);
  const { win, d, tick, click, posts, key } = s;
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  click(d.querySelector('.hssPopularPage [data-hss-row="tab-popular-tv-top"] .hssTopBtn[data-hss-mode="now"]'));
  await tick();
  assert.ok(d.querySelector(".hssSeasons"));
  key("Escape", 27);
  assert.equal(d.querySelector(".hssSeasons"), null);
  assert.ok(d.querySelector(".hssPopularPage"), "the page stays");
  click(d.querySelector('.hssPopularPage [data-hss-row="tab-popular-tv-top"] .hssTopBtn[data-hss-mode="now"]'));
  await tick();
  const boxes = [...d.querySelectorAll(".hssSeasons input[type=checkbox]")];
  for (const b of boxes) { b.checked = true; b.dispatchEvent(new win.Event("change", { bubbles: true })); }
  assert.equal(d.querySelector(".hssSeasonsGo").textContent, "⚡ Download now: 2");
  click(d.querySelector(".hssSeasonsGo"));
  await tick();
  await tick();
  assert.deepEqual(posts, [{ id: "tokTV", mode: "now", season: 3, chunk: 1 }, { id: "tokTV", mode: "now", season: 3, chunk: 2 }]);
  assert.equal(d.querySelector(".hssSeasons"), null);
  assert.ok(d.querySelector(".hssPopularPage"));
  click(d.querySelector('.hssPopularPage [data-hss-row="tab-popular-tv-top"] .hssTopBtn[data-hss-mode="night"]'));
  await tick();
  click(d.querySelector(".hssSeasonsCancel"));
  assert.equal(d.querySelector(".hssSeasons"), null);
  win.close();
});

test("request sends season and part only when given", async () => {
  const calls = [];
  const win = { fetch: async (url, opts) => { calls.push(JSON.parse(opts.body)); return { status: 200, json: async () => ({}) }; } };
  const api = { accessToken: () => "T".repeat(32), getUrl: (p) => p };
  await pp.request(win, api, "tokTV", "night", { season: 2 });
  await pp.request(win, api, "tokTV", "night", { season: 3, chunk: 0 });
  await pp.request(win, api, "tokTV", "night");
  assert.deepEqual(calls, [{ id: "tokTV", mode: "night", season: 2 }, { id: "tokTV", mode: "night", season: 3, chunk: 0 }, { id: "tokTV", mode: "night" }]);
});

test("the old suggestion flag (whole series) is gone: every series card shows its season badge", () => {
  const card = pp.card(doc(), { item: Object.assign({}, FOUND, { a: true }), jf: null }, "en", false, null);
  assert.match(card.querySelector(".hssTopSeason").textContent, /S4/);
});

test("season choice: title and button row stay put, only the season list scrolls (long seasons: the button was below the fold)", () => {
  const p = pp.seasonPicker(doc(), SERIES, "night", "en", SEASON_STATES);
  const box = p.querySelector(".hssSeasonsBox");
  assert.deepEqual([...box.children].map((c) => c.tagName === "H2" ? "h2" : c.className), ["h2", "hssSeasonList", "hssSeasonsHint", "hssSeasonsActions"]);
  assert.match(pp.CSS, /\.hssSeasonsBox \{[^}]*display: flex;[^}]*flex-direction: column;[^}]*max-height: 100%;[^}]*overflow: hidden;/);
  assert.match(pp.CSS, /\.hssSeasonList \{[^}]*flex: 1 1 auto;[^}]*min-height: 0;[^}]*overflow-y: auto;/);
  assert.match(pp.CSS, /\.hssSeasonsBox h2, \.hssSeasonsHint, \.hssSeasonsActions \{[^}]*flex: 0 0 auto;/);
  assert.doesNotMatch(pp.CSS, /\.hssSeasonsBox \{[^}]*overflow-y: auto/);
  const go = p.querySelector(".hssSeasonsGo");
  assert.ok(!go.hasAttribute("tabindex") && go.tagName === "BUTTON", "the button stays in the focus order (keyboard, TV)");
});

// D4 (owner 2026-11-30): a series already in the library offers the seasons it lacks; m = its "More seasons" entry (no x: not requestable as a whole)
const OWNSERIES = { k: "tv", id: 999, s: 21, r: 1, y: 1999, t: { en: "One Piece", de: "One Piece" }, p: { en: "/op.jpg" }, o: true, f: null, m: "tokOWN", ss: [[1, 61], [2, 16], [3, 14], [21, 197]] };
const MORE_STATES = { entries: { tokOWN: { state: "requestable", badge: null, requested: 2, seasons: { "2": { state: "requested", badge: "night" } },
  chunks: { "1:0": { state: "owned" }, "1:1": { state: "owned" }, "1:2": { state: "owned" }, "21:0": { state: "queued" }, "21:1": { state: "failed" } } } }, left: 5, limit: 10, days: 7 };

test("owned series with seasons to ask: the card keeps its link and gets a More seasons button; fully owned, nothing left or states unknown: none", () => {
  const d = doc();
  const c = pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "en", false, MORE_STATES);
  assert.equal(c.tagName, "A");
  assert.equal(c.getAttribute("href"), "#/details?id=jf999&serverId=srv");
  const b = c.querySelector(".hssTopBtn");
  assert.equal(b.textContent, "＋ More seasons");
  assert.deepEqual([b.getAttribute("data-hss-x"), b.getAttribute("data-hss-mode"), b.hasAttribute("data-hss-pick")], ["tokOWN", "more", true]);
  assert.equal(pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "de", false, MORE_STATES).querySelector(".hssTopBtn").textContent, "＋ Weitere Staffeln");
  const st = (state) => ({ ...MORE_STATES, entries: { tokOWN: { ...MORE_STATES.entries.tokOWN, state } } });
  assert.equal(pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "en", false, st("owned")).querySelector(".hssTopBtn"), null, "fully owned");
  assert.equal(pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "en", false, st("requested")).querySelector(".hssTopBtn"), null, "the rest is on its way");
  assert.equal(pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "en", false, null).querySelector(".hssTopBtn"), null, "states not loaded yet");
  assert.equal(pp.card(d, { item: OWNED, jf: LIB["movie/121"] }, "en", false, MORE_STATES).querySelector(".hssTopBtn"), null, "films never");
  const full = pp.card(d, { item: OWNSERIES, jf: LIB["tv/999"] }, "en", false, { ...MORE_STATES, left: 0 }).querySelector(".hssTopBtn");
  assert.ok(full.disabled, "limit reached");
  assert.match(pp.CSS, /\.hssTopBtn-more \{[^}]*white-space: normal;/, "phone: the label wraps instead of being cut off");
  assert.notEqual(pp.rowKey([{ item: OWNSERIES, jf: LIB["tv/999"] }], "en", MORE_STATES), pp.rowKey([{ item: OWNSERIES, jf: LIB["tv/999"] }], "en", st("owned")), "a new state repaints the row");
});

test("More seasons choice: only seasons and parts not in the library and not asked yet (a failed part again), tonight and now", () => {
  const d = doc();
  const p = pp.seasonPicker(d, OWNSERIES, "more", "en", MORE_STATES);
  assert.equal(p.querySelector("h2").textContent, "One Piece: which seasons?");
  assert.equal(p.getAttribute("data-hss-x"), "tokOWN");
  assert.deepEqual(rows(p), [
    ["Season 3 · 14 episodes", null, false],
    ["Episodes 26–50", "⚠️ Failed, ask again", false],
    ["Episodes 51–75", null, false], ["Episodes 76–100", null, false], ["Episodes 101–125", null, false],
    ["Episodes 126–150", null, false], ["Episodes 151–175", null, false], ["Episodes 176–197", null, false]
  ]);
  assert.deepEqual([...p.querySelectorAll(".hssSeasonGroup")].map((g) => g.textContent), ["Season 21 · 197 episodes, in parts of 25"]);
  const go = [...p.querySelectorAll(".hssSeasonsGo")];
  assert.deepEqual(go.map((b) => [b.getAttribute("data-hss-mode"), b.textContent, b.disabled]), [["night", "🌙 Download tonight", true], ["now", "⚡ Download now", true]]);
  const boxes = [...p.querySelectorAll("input[type=checkbox]")];
  boxes[0].checked = true;
  boxes[2].checked = true;
  boxes[0].dispatchEvent(new d.defaultView.Event("change", { bubbles: true }));
  assert.deepEqual(go.map((b) => [b.textContent, b.disabled]), [["🌙 Download tonight: 2", false], ["⚡ Download now: 2", false]]);
  assert.deepEqual(pp.pickedSeasons(p), [{ season: 3 }, { season: 21, chunk: 2 }]);
});

test("popular page: More seasons on an owned series sends exactly the ticked seasons in the chosen mode, the card link stays closed", async () => {
  const data = JSON.parse(JSON.stringify(DATA));
  data.rows[3].items = [OWNSERIES];
  const s = startedSeasons(MORE_STATES, data);
  const { win, d, tick, click, posts } = s;
  win.ApiClient.getJSON = () => Promise.resolve({ Items: [{ Type: "Series", Id: "jf999", ServerId: "srv", ProviderIds: { Tmdb: "999" } }] });
  click(d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await tick();
  await tick();
  const more = d.querySelector('.hssPopularPage [data-hss-row="tab-popular-tv-top"] a.hssTopCard .hssTopBtn[data-hss-mode="more"]');
  assert.ok(more, "the owned card has the button");
  const at = win.location.href;
  click(more);
  await tick();
  assert.equal(win.location.href, at, "the card link did not open");
  assert.ok(d.querySelector(".hssSeasons"));
  const boxes = [...d.querySelectorAll(".hssSeasons input[type=checkbox]")];
  for (const i of [0, 7]) { boxes[i].checked = true; boxes[i].dispatchEvent(new win.Event("change", { bubbles: true })); }
  click(d.querySelector('.hssSeasonsGo[data-hss-mode="now"]'));
  await tick();
  await tick();
  assert.deepEqual(posts, [{ id: "tokOWN", mode: "now", season: 3 }, { id: "tokOWN", mode: "now", season: 21, chunk: 7 }]);
  assert.equal(d.querySelector(".hssSeasons"), null);
  assert.ok(d.querySelector(".hssPopularPage"));
  win.close();
});

test("a tab is loaded from the backend when opened, once; switching tabs keeps the page and its kind; a failed load says so", async () => {
  const s = started();
  s.click(s.d.querySelector('.hssPopularNav[data-hss-kind="tv"]'));
  await s.tick();
  await s.tick();
  assert.deepEqual(s.tabCalls, ["tv/popular"]);
  s.click(s.d.querySelector('.hssPopularTab[data-hss-tab="classics"]'));
  await s.tick();
  await s.tick();
  assert.deepEqual([...s.d.querySelectorAll(".hssPopularPage .hssTopRow")].map((r) => r.getAttribute("data-hss-row")), ["tab-classics-tv-top", "tab-classics-tv-genre-drama"]);
  assert.equal(s.d.querySelector('.hssPopularTab[aria-selected="true"]').getAttribute("data-hss-tab"), "classics");
  assert.equal(s.d.querySelectorAll(".hssPopularPage").length, 1);
  s.click(s.d.querySelector('.hssPopularTab[data-hss-tab="popular"]'));
  await s.tick();
  assert.deepEqual(s.tabCalls, ["tv/popular", "tv/classics"]);
  assert.equal(s.d.querySelectorAll(".hssPopularPage .hssTopRow").length, 4);
  s.click(s.d.querySelector('.hssPopularTab[data-hss-tab="intriguing"]'));
  await s.tick();
  await s.tick();
  assert.match(s.d.querySelector(".hssPopularLoading").textContent, /could not be loaded/);
  assert.equal(s.d.querySelector(".hssPopularPage").getAttribute("data-hss-kind"), "tv");
  s.win.close();
});

test("not checked yet: no red banner (nothing says it cannot be downloaded), only the hint", () => {
  const d = doc();
  const c = pp.card(d, { item: { ...NONE, c: null }, jf: null }, "en", false, null);
  assert.equal(c.querySelector(".hssTopBanner"), null);
  assert.ok(!c.classList.contains("hssTopNone"));
  assert.equal(c.querySelector(".hssTopHint").textContent, "not checked yet");
  assert.equal(pp.card(d, { item: { ...NONE, c: null }, jf: null }, "de", false, null).querySelector(".hssTopHint").textContent, "noch nicht geprüft");
});
