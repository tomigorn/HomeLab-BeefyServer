import { test } from "node:test";
import assert from "node:assert/strict";
import { load, tick, hintOf } from "./fixture.mjs";

const settle = async () => { for (let i = 0; i < 12; i++) await tick(); };
const POSTER = "https://image.tmdb.org/t/p/w300_and_h450_face";
const URL_JF = "https://jellyfin.holy-grail.ch/web/index.html#!/details?id=82b2&context=home&serverId=3d95";
const RS = { canWait: ["movie/30"], unreleased: { "movie/30": "2027-02-01" }, noRelease: {}, searching: {}, fresh: {}, pending: [], queue: { "movie/40": { state: "downloading" } }, imported: [], soFar: [],
  media: { "tv/50": { files: 3, of: 10 }, "tv/51": { files: 41, of: 41 } }, updated: "2026-11-30T01:00:00+01:00" };

// Seerr's list answer: results with posterPath and mediaInfo (none for a title nobody requested).
const LIST = { results: [
  { id: 10, mediaType: "movie", title: "In Library", posterPath: "/lib.jpg", mediaInfo: { tmdbId: 10, mediaType: "movie", status: 5, jellyfinMediaId: "82b2", mediaUrl: URL_JF } },
  { id: 20, mediaType: "movie", title: "Not Requested", posterPath: "/none.jpg" },
  { id: 30, mediaType: "movie", title: "Unreleased", posterPath: "/rel.jpg", mediaInfo: { tmdbId: 30, mediaType: "movie", status: 3 } },
  { id: 40, mediaType: "movie", title: "Downloading", posterPath: "/dl.jpg", mediaInfo: { tmdbId: 40, mediaType: "movie", status: 3 } },
  { id: 41, mediaType: "movie", title: "Searching", posterPath: "/search.jpg", mediaInfo: { tmdbId: 41, mediaType: "movie", status: 3 } },
  { id: 50, mediaType: "tv", name: "Half Series", posterPath: "/half.jpg", mediaInfo: { tmdbId: 50, mediaType: "tv", status: 4, jellyfinMediaId: "aa11", mediaUrl: URL_JF.replace("82b2", "aa11") } },
] };

function fakeXHR(routes) {
  return function (w) {
    w.XMLHttpRequest = class {
      constructor() { this.listeners = {}; }
      open(method, url) { this.method = method; this.url = url; }
      setRequestHeader() {}
      addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
      send() {
        const r = routes[this.url.split("?")[0]];
        this.status = r === undefined ? 404 : 200;
        this.responseText = JSON.stringify(r ?? {});
        setTimeout(() => { this.onload && this.onload(); (this.listeners.load || []).forEach((f) => f()); }, 0);
      }
    };
  };
}

// Seerr's TitleCard (src/components/TitleCard), at rest or hovered (the overlay sits inside the poster box, as live on 2026-11-30); `button` = Seerr's own Request button on hover.
function card(poster, { hover = null, button = false } = {}) {
  const overlay = hover ? `<div class="absolute inset-0 overflow-hidden rounded-xl"><a class="absolute inset-0 h-full w-full cursor-pointer overflow-hidden text-left" href="/${hover}"><div class="flex h-full w-full items-end"><div class="px-2 text-white ${button ? "pb-11" : "pb-2"}"><div class="text-sm font-medium">2026</div><h1 data-testid="title-card-title">T</h1></div></div></a><div class="absolute bottom-0 left-0 right-0 flex justify-between px-2 py-2">${button ? '<button class="w-full"><span>Request</span></button>' : ""}</div></div>` : "";
  return `<li><div class="w-full" data-testid="title-card"><div class="relative rounded-xl" role="link" tabindex="0" style="padding-bottom:150%"><div class="absolute inset-0 h-full w-full overflow-hidden"><img src="${POSTER}${poster}"><div class="absolute left-0 right-0 flex items-center justify-between p-2"><div class="pointer-events-none z-40 self-start rounded-full"><div>Movie</div></div></div>${overlay}</div></div></div></li>`;
}
const SIDEBAR = '<a href="/discover/tv">Series</a>';

async function page(body, url = "https://requests.example.com/discover/movies", extra = {}, before) {
  const w = load("title-status.js", SIDEBAR + `<ul>${body}</ul>`, (win) => { fakeXHR({ "/_indexer-bar/request-state.json": RS, ...extra })(win); if (before) before(win); }, url);
  w.hgTitleStatus.remember(LIST);
  w.hgTitleStatus.run();
  await settle();
  return w;
}
const strip = (w, poster) => w.document.querySelector(`img[src="${POSTER}${poster}"]`).closest('[role="link"]').querySelector("[data-hg-ts-strip]");

test("status of a title: library, episodes, release date, night, on its way, approval, searching, nothing", () => {
  const w = load("title-status.js", SIDEBAR, null, "https://requests.example.com/");
  const s = (key, rec, rs = RS) => { const r = w.hgTitleStatus.statusOf(key, rec, rs); return r && r.kind; };
  assert.equal(s("movie/10", { status: 5 }), "lib");
  assert.equal(s("tv/50", { status: 4 }), "part");
  assert.equal(s("tv/51", { status: 5 }), "lib");
  assert.equal(s("tv/52", { status: 4 }), "part");
  assert.equal(s("movie/30", { status: 3 }), "release");
  assert.equal(s("movie/31", { status: 3 }, { ...RS, canWait: ["movie/31"] }), "night");
  assert.equal(s("movie/40", { status: 3 }), "coming");
  assert.equal(s("movie/42", { status: 2 }), "approval");
  assert.equal(s("movie/43", { status: 3 }, { ...RS, pending: ["movie/43"] }), "approval");
  assert.equal(s("movie/41", { status: 3 }), "search");
  assert.equal(s("movie/41", { status: 3 }, null), "search");
  for (const st of [undefined, null, 1, 6, 7]) assert.equal(s("movie/20", { status: st }), null);
  assert.equal(w.hgTitleStatus.statusOf("movie/20", null, RS), null);
});

test("posters at rest: a strip with the short status on every requested or downloaded title, none on the others", async () => {
  const w = await page(["/lib.jpg", "/none.jpg", "/rel.jpg", "/dl.jpg", "/search.jpg", "/half.jpg"].map((p) => card(p)).join(""));
  assert.equal(strip(w, "/lib.jpg").textContent, "✓ In library");
  assert.equal(strip(w, "/none.jpg"), null);
  assert.equal(strip(w, "/rel.jpg").textContent, "📅 Out 1 Feb 2027");
  assert.equal(strip(w, "/dl.jpg").textContent, "⬇ On its way");
  assert.equal(strip(w, "/search.jpg").textContent, "🔍 Searching…");
  assert.equal(strip(w, "/half.jpg").textContent, "◐ 3 of 10");
  assert.equal(strip(w, "/lib.jpg").getAttribute("data-hg-ts-strip"), "lib");
  assert.equal(w.document.querySelectorAll("[data-hg-ts-strip]").length, 5);
});

test("strip in German when Seerr is German", async () => {
  const w = load("title-status.js", '<a href="/discover/tv">Serien</a><ul>' + card("/lib.jpg") + card("/half.jpg") + card("/rel.jpg") + "</ul>", fakeXHR({ "/_indexer-bar/request-state.json": RS }), "https://requests.example.com/");
  w.hgTitleStatus.remember(LIST);
  w.hgTitleStatus.run();
  await settle();
  assert.equal(strip(w, "/lib.jpg").textContent, "✓ In der Bibliothek");
  assert.equal(strip(w, "/half.jpg").textContent, "◐ 3 von 10");
  assert.equal(strip(w, "/rel.jpg").textContent, "📅 Ab 1. Feb. 2027");
});

test("hover, downloaded: caption and a full-width Play on Jellyfin link where Request would be", async () => {
  const w = await page(card("/lib.jpg", { hover: "movie/10" }));
  const bar = w.document.querySelector("[data-hg-ts-hover]");
  assert.ok(bar);
  assert.equal(bar.querySelector("[data-hg-ts-caption]").textContent, "✓ In library");
  const a = bar.querySelector("a[data-hg-ts-play]");
  assert.equal(a.textContent, "▶ Play on Jellyfin");
  assert.equal(a.getAttribute("href"), URL_JF);
  assert.equal(a.getAttribute("target"), "_blank");
  assert.equal(a.getAttribute("rel"), "noopener noreferrer");
  assert.ok(w.document.querySelector(".px-2.text-white").hasAttribute("data-hg-ts-pad"));
});

test("hover, requested: a status bar, not a link, with the longer wording", async () => {
  const w = await page(card("/rel.jpg", { hover: "movie/30" }) + card("/search.jpg", { hover: "movie/41" }));
  const bars = w.document.querySelectorAll("[data-hg-ts-hover]");
  assert.equal(bars.length, 2);
  assert.equal(bars[0].querySelector("[data-hg-ts-bar]").textContent, "📅 Waiting for release · 1 Feb 2027");
  assert.equal(bars[1].querySelector("[data-hg-ts-bar]").textContent, "🔍 Searching…");
  assert.equal(bars[0].querySelector("a"), null);
});

test("hover, series in progress: episodes caption and Play", async () => {
  const w = await page(card("/half.jpg", { hover: "tv/50" }));
  const bar = w.document.querySelector("[data-hg-ts-hover]");
  assert.equal(bar.querySelector("[data-hg-ts-caption]").textContent, "◐ 3 of 10 episodes");
  assert.ok(bar.querySelector("a[data-hg-ts-play]"));
});

test("hover: Seerr's own Request button stays alone, a title nobody requested gets nothing", async () => {
  const w = await page(card("/none.jpg", { hover: "movie/20", button: true }));
  assert.equal(w.document.querySelector("[data-hg-ts-hover]"), null);
  assert.equal(w.document.querySelectorAll("button").length, 1);
});

test("a card learns its title from the hover link when the list answer had no poster", async () => {
  const w = load("title-status.js", SIDEBAR + "<ul>" + card("/other.jpg", { hover: "movie/10" }) + "</ul>", fakeXHR({ "/_indexer-bar/request-state.json": RS }), "https://requests.example.com/");
  w.hgTitleStatus.remember({ results: [{ id: 10, mediaType: "movie", title: "X", mediaInfo: { tmdbId: 10, mediaType: "movie", status: 5, mediaUrl: URL_JF, jellyfinMediaId: "82b2" } }] });
  w.hgTitleStatus.run();
  await settle();
  assert.equal(strip(w, "/other.jpg").textContent, "✓ In library");
});

test("phones and tablets play in the Moonfin app, laptops in Jellyfin's web app", () => {
  const w = load("title-status.js", SIDEBAR, null, "https://requests.example.com/");
  const ts = w.hgTitleStatus;
  const rec = { jellyfinMediaId: "82b2", mediaUrl: URL_JF };
  const iphone = { userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", maxTouchPoints: 5 };
  const ipadDesktop = { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", maxTouchPoints: 5 };
  const android = { userAgent: "Mozilla/5.0 (Linux; Android 14; Pixel 8)", maxTouchPoints: 5 };
  const mac = { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", maxTouchPoints: 0 };
  const win = { userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", maxTouchPoints: 0 };
  for (const n of [iphone, ipadDesktop, android]) assert.equal(ts.playUrl(rec, n), "moonfin://item?id=82b2&serverId=3d95");
  for (const n of [mac, win]) assert.equal(ts.playUrl(rec, n), URL_JF);
  assert.equal(ts.playUrl({ mediaUrl: URL_JF }, iphone), URL_JF);
  assert.equal(ts.playUrl({}, mac), null);
});

const HEADER = (actions) => `<div class="media-header"><div class="media-title"><div class="media-status"></div><h1 data-testid="media-title">T</h1></div><div class="media-actions"><button class="mr-2">☆</button>${actions}</div></div>`;
const TRAILER = '<div class="z-20"><div class="relative z-10 inline-flex"><a class="relative z-10 inline-flex h-full items-center rounded-md" href="https://www.youtube.com/watch?v=x" target="_blank"><span>Watch Trailer</span></a></div></div>';
const PLAY = `<div class="z-20"><div class="relative z-10 inline-flex"><a class="relative z-10 inline-flex h-full items-center rounded-l-md" href="${URL_JF}" target="_blank"><span>Play on Jellyfin</span></a><span class="relative -ml-px block"><button class="relative z-10 inline-flex h-full items-center rounded-r-md" aria-label="Expand">v</button></span></div></div>`;
const REQUEST = '<div class="relative z-10 inline-flex"><button class="bg-indigo-600/80 ml-2"><span>Request</span></button></div>';

async function detail(key, actions, info, before) {
  const [type, id] = key.split("/");
  const w = load("title-status.js", SIDEBAR + HEADER(actions), (win) => { fakeXHR({ "/_indexer-bar/request-state.json": RS })(win); if (before) before(win); }, `https://requests.example.com/${key}`);
  w.hgTitleStatus.remember({ id: Number(id), mediaType: type, title: "T", posterPath: "/p.jpg", mediaInfo: { tmdbId: Number(id), mediaType: type, ...info } });
  w.hgTitleStatus.run();
  await settle();
  return w;
}

test("title page, requested: a status button next to Trailer with the request date and who asked in its hint", async () => {
  const w = await detail("movie/41", TRAILER, { status: 3, requests: [
    { status: 2, createdAt: "2026-11-15T20:26:03.000Z", requestedBy: { displayName: "Sam" } },
    { status: 3, createdAt: "2026-11-01T10:00:00.000Z", requestedBy: { displayName: "Declined Person" } },
    { status: 2, createdAt: "2026-11-20T10:00:00.000Z", requestedBy: { displayName: "Jane" } }] });
  const b = w.document.querySelector(".media-actions [data-hg-ts-detail]");
  assert.ok(b);
  assert.equal(b.textContent, "🔍 Searching… · requested 15 Nov");
  assert.equal(b.getAttribute("data-hg-ts-detail"), "search");
  assert.equal(b.previousElementSibling.textContent, "Watch Trailer");
  const h = hintOf(w, b);
  assert.equal(h.title, "🔍 Searching…");
  assert.match(h.text, /15 Nov · Sam/);
  assert.match(h.text, /20 Nov · Jane/);
  assert.doesNotMatch(h.text, /Declined/);
});

test("title page, unreleased: waiting for release with the date", async () => {
  const w = await detail("movie/30", TRAILER, { status: 3, requests: [{ status: 2, createdAt: "2026-11-15T20:26:03.000Z", requestedBy: { displayName: "A" } }] });
  assert.equal(w.document.querySelector("[data-hg-ts-detail]").textContent, "📅 Waiting for release · requested 15 Nov");
  assert.match(hintOf(w, w.document.querySelector("[data-hg-ts-detail]")).text, /1 Feb 2027/);
});

test("title page, downloaded: an In library marker and Seerr's Play on Jellyfin turned into the green main button", async () => {
  const w = await detail("movie/10", PLAY, { status: 5, jellyfinMediaId: "82b2", mediaUrl: URL_JF, requests: [] });
  const m = w.document.querySelector("[data-hg-ts-detail]");
  assert.equal(m.textContent, "✓ In library");
  assert.equal(m.getAttribute("data-hg-ts-detail"), "lib");
  const group = w.document.querySelector('[aria-label="Expand"]').closest("span").parentElement;
  assert.ok(group.hasAttribute("data-hg-ts-play-group"));
  assert.equal(w.document.querySelectorAll("[data-hg-ts-play-group]").length, 1);
  assert.ok(group.querySelector(`a[href="${URL_JF}"]`));
  assert.equal(m.nextElementSibling.querySelector("[data-hg-ts-play-group]"), group);
  assert.equal(w.document.querySelector(`a[href="${URL_JF}"]`).getAttribute("href"), URL_JF);
});

// As live on 2026-11-30 (canary, /movie/1514026): Seerr's "Available" pill in .media-status and the Play split button both link to mediaInfo.mediaUrl; the detail answer carries jellyfinMediaId.
const STATUS_PILL = `<a href="${URL_JF}" target="_blank" rel="noopener noreferrer" class="px-2 inline-flex rounded-full"><div><span>Available</span></div></a>`;
// Jellyfin logo link in the facts panel, as live (.media-page .media-facts .media-fact)
const FACT_LOGO = `<div class="media-page"><div class="media-overview"><div class="media-overview-right"><div class="media-facts"><div class="media-fact"><div class="flex w-full items-center justify-center"><a href="${URL_JF}" class="w-12 opacity-50" target="_blank" rel="noreferrer">JF</a></div></div></div></div></div></div>`;
const iphone = (win) => {
  Object.defineProperty(win.navigator, "userAgent", { value: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)" });
  Object.defineProperty(win.navigator, "maxTouchPoints", { value: 5 });
};

test("title page on a phone: every Jellyfin link of the page points to the Moonfin app", async () => {
  const w = await detail("movie/10", PLAY, { status: 5, jellyfinMediaId: "82b2", mediaUrl: URL_JF, requests: [] }, iphone);
  w.document.querySelector(".media-status").innerHTML = STATUS_PILL;
  w.document.body.insertAdjacentHTML("beforeend", FACT_LOGO);
  w.hgTitleStatus.run();
  await settle();
  const links = [...w.document.querySelectorAll("a")].filter((a) => !/youtube|discover/.test(a.getAttribute("href")));
  assert.equal(links.length, 3);
  for (const a of links) {
    assert.equal(a.getAttribute("href"), "moonfin://item?id=82b2&serverId=3d95");
    assert.equal(a.hasAttribute("target"), false);
  }
  assert.equal(w.document.querySelectorAll(`a[href="${URL_JF}"]`).length, 0);
});

test("title page on a laptop: Jellyfin links stay on the web app", async () => {
  const w = await detail("movie/10", PLAY, { status: 5, jellyfinMediaId: "82b2", mediaUrl: URL_JF, requests: [] });
  w.document.querySelector(".media-status").innerHTML = STATUS_PILL;
  w.hgTitleStatus.run();
  await settle();
  assert.equal(w.document.querySelectorAll(`.media-header a[href="${URL_JF}"][target="_blank"]`).length, 2);
});

test("title page, not requested: Seerr unchanged", async () => {
  const w = await detail("movie/20", TRAILER + REQUEST, {});
  assert.equal(w.document.querySelector("[data-hg-ts-detail]"), null);
});

test("run twice: one strip, one bar, one detail button", async () => {
  const w = await page(card("/lib.jpg", { hover: "movie/10" }) + card("/rel.jpg"));
  w.hgTitleStatus.run();
  w.hgTitleStatus.run();
  await settle();
  assert.equal(w.document.querySelectorAll("[data-hg-ts-strip]").length, 2);
  assert.equal(w.document.querySelectorAll("[data-hg-ts-hover]").length, 1);
});

test("Seerr's list answers are read from its own XHR calls", async () => {
  const w = load("title-status.js", SIDEBAR + "<ul>" + card("/lib.jpg") + "</ul>", fakeXHR({ "/_indexer-bar/request-state.json": RS, "/api/v1/discover/movies": LIST }), "https://requests.example.com/");
  const x = new w.XMLHttpRequest();
  x.open("GET", "/api/v1/discover/movies?page=1");
  x.send();
  await settle();
  w.hgTitleStatus.run();
  await settle();
  assert.equal(strip(w, "/lib.jpg").textContent, "✓ In library");
});
