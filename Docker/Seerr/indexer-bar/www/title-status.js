// Title status (README "Title status"): a strip at the bottom of every poster of a requested or downloaded title ("✓ In library", "◐ 3 of 10", "🔍 Searching…"), on hover a full-width bar where Seerr's Request button would be (▶ Play on Jellyfin, or the request state), and on the title page an "In library" marker with a green Play button or a request status button next to Trailer. Data: Seerr's own API answers (read from its XHR calls) and request-state.json; Play opens Jellyfin's web app on a laptop, the Moonfin app on phones and tablets. Anything unknown = Seerr unchanged.
(function () {
  "use strict";
  var STATE_URL = "/_indexer-bar/request-state.json";
  var TTL = 60000;
  var CAP = 1000;
  var POSTER = /\/t\/p\/[^/]+(\/[^/?#]+)$/;
  var LINK = /^\/(movie|tv)\/(\d+)(?:[/?#]|$)/;
  var MONTHS = { en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], de: ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."] };
  var TEXT = {
    en: {
      lib: "✓ In library", part: "◐ {a} of {b}", partLong: "◐ {a} of {b} episodes", partNone: "◐ Partly in library",
      release: "📅 Out {d}", releaseNone: "📅 Not out yet", releaseLong: "📅 Waiting for release", night: "🌙 Tonight", nightLong: "🌙 Downloads tonight",
      coming: "⬇ On its way", approval: "⏳ Waiting for OK", approvalLong: "⏳ Waiting for approval", search: "🔍 Searching…",
      requested: "requested {d}", play: "▶ Play on Jellyfin",
      hint: { lib: "Downloaded, ready to watch in Jellyfin.", part: "Some episodes are in Jellyfin, the rest is on its way.", release: "Not released yet. Downloads as soon as it is out.", releaseDate: "Expected:", night: "Downloads tonight, when power is cheaper.", coming: "Downloading or being imported right now.", approval: "An admin has to approve the request first.", search: "Requested. Looking for a release, downloads as soon as one is found." },
      who: "Requested:"
    },
    de: {
      lib: "✓ In der Bibliothek", part: "◐ {a} von {b}", partLong: "◐ {a} von {b} Episoden", partNone: "◐ Teilweise in der Bibliothek",
      release: "📅 Ab {d}", releaseNone: "📅 Noch nicht erschienen", releaseLong: "📅 Wartet auf Erscheinen", night: "🌙 Heute Nacht", nightLong: "🌙 Lädt heute Nacht",
      coming: "⬇ Unterwegs", approval: "⏳ Wartet auf OK", approvalLong: "⏳ Wartet auf Freigabe", search: "🔍 Wird gesucht…",
      requested: "angefragt {d}", play: "▶ In Jellyfin abspielen",
      hint: { lib: "Heruntergeladen, bereit in Jellyfin.", part: "Ein Teil der Episoden ist in Jellyfin, der Rest kommt.", release: "Noch nicht erschienen. Wird geladen, sobald es draussen ist.", releaseDate: "Erwartet:", night: "Wird heute Nacht geladen, wenn der Strom günstiger ist.", coming: "Wird gerade heruntergeladen oder importiert.", approval: "Ein Admin muss die Anfrage zuerst freigeben.", search: "Angefragt. Sucht ein Release, lädt sobald eines gefunden ist." },
      who: "Angefragt:"
    }
  };
  var state = { media: {}, posters: {}, rs: null, rsAt: 0, rsLoading: false };

  function has(o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); }
  function inList(l, k) { return Array.isArray(l) && l.indexOf(k) >= 0; }
  function fill(t, map) { return t.replace(/\{(\w+)\}/g, function (_, k) { return map[k] === undefined ? "" : String(map[k]); }); }

  function lang(doc) {
    var nl = typeof window !== "undefined" && window.hgNightLabel;
    if (nl && nl.lang) { try { return nl.lang() === "de" ? "de" : "en"; } catch (e) { /* own detection */ } }
    var tv = doc.querySelector('a[href="/discover/tv"]');
    return tv && /\bSerien\b/.test(tv.textContent) ? "de" : "en";
  }

  // "1 Feb", with the year when it is not this year; from YYYY-MM-DD or a full ISO time (local day)
  function day(iso, l) {
    var y, m, d, p = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
    if (p) { y = Number(p[1]); m = Number(p[2]) - 1; d = Number(p[3]); } else {
      var t = new Date(iso || "");
      if (isNaN(t.getTime())) return "";
      y = t.getFullYear(); m = t.getMonth(); d = t.getDate();
    }
    return d + (l === "de" ? ". " : " ") + MONTHS[l][m] + (y !== new Date().getFullYear() ? " " + y : "");
  }

  // kind: lib, part, release, night, coming, approval, search; null = Seerr unchanged (not requested, declined, deleted, unknown)
  function statusOf(key, rec, rs) {
    if (!rec) return null;
    var st = rec.status, files = rs && rs.media && rs.media[key];
    if (st === 4 || st === 5) {
      if (/^tv\//.test(key) && files && files.files > 0 && files.of > files.files) return { kind: "part", a: files.files, b: files.of };
      return st === 5 ? { kind: "lib" } : { kind: "part" };
    }
    if (st === 2 || (st === 3 && rs && inList(rs.pending, key))) return { kind: "approval" };
    if (st !== 3) return null;
    if (rs && has(rs.queue, key) && rs.queue[key] && rs.queue[key].state !== "problem") return { kind: "coming" };
    if (rs && has(rs.unreleased, key)) return { kind: "release", date: rs.unreleased[key] };
    if (rs && inList(rs.canWait, key)) return { kind: "night" };
    return { kind: "search" };
  }

  function short(s, l) {
    var t = TEXT[l];
    if (s.kind === "part") return s.a ? fill(t.part, s) : t.partNone;
    if (s.kind === "release") return s.date ? fill(t.release, { d: day(s.date, l) }) : t.releaseNone;
    return t[s.kind];
  }

  function long(s, l) {
    var t = TEXT[l];
    if (s.kind === "part") return s.a ? fill(t.partLong, s) : t.partNone;
    if (s.kind === "release") return t.releaseLong + (s.date ? " · " + day(s.date, l) : "");
    if (s.kind === "night") return t.nightLong;
    if (s.kind === "approval") return t.approvalLong;
    return t[s.kind];
  }

  function phone(nav) {
    var ua = (nav && nav.userAgent) || "";
    return /iPhone|iPad|iPod|Android/i.test(ua) || (/Macintosh/.test(ua) && Number(nav.maxTouchPoints) > 1);
  }

  // Moonfin's deep link (Moonfin-Core deep_link_service.dart): moonfin://item?id=<item>&serverId=<server>
  function playUrl(rec, nav) {
    if (!rec || !rec.mediaUrl) return null;
    var server = /[?&]serverId=([0-9a-f]+)/i.exec(rec.mediaUrl);
    if (phone(nav) && rec.jellyfinMediaId && server) return "moonfin://item?id=" + encodeURIComponent(rec.jellyfinMediaId) + "&serverId=" + server[1];
    return rec.mediaUrl;
  }

  function nav() { return typeof navigator !== "undefined" ? navigator : null; }

  function el(doc, tag, attrs, text) {
    var e = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function tip(node, content) {
    var t = typeof window !== "undefined" && window.hgTip;
    if (t && t.set) { try { t.set(node, content); } catch (e) { /* no hint */ } }
  }

  // ---- data ----
  function remember(json) {
    var now = Date.now();
    (function walk(o, depth) {
      if (!o || typeof o !== "object" || depth > 6) return;
      if (Array.isArray(o)) { for (var i = 0; i < o.length && i < 500; i++) walk(o[i], depth + 1); return; }
      var info = o.mediaInfo && typeof o.mediaInfo === "object" ? o.mediaInfo : null;
      var type = info ? info.mediaType : o.mediaType, id = info ? info.tmdbId : o.id;
      if ((type === "movie" || type === "tv") && id && (info || o.posterPath) && (o.title || o.name)) {
        var key = type + "/" + id, prev = state.media[key] || {};
        var rec = { status: info ? info.status : null, mediaUrl: info ? info.mediaUrl || null : null, jellyfinMediaId: info ? info.jellyfinMediaId || null : null, requests: prev.requests || null, at: now };
        if (info && Array.isArray(info.requests) && (info.requests.length || !Array.isArray(prev.requests))) {
          rec.requests = info.requests.filter(function (r) { return r && r.status !== 3 && r.createdAt; }).map(function (r) { return { at: r.createdAt, by: (r.requestedBy && (r.requestedBy.displayName || r.requestedBy.username)) || "" }; });
        }
        state.media[key] = rec;
        if (o.posterPath) state.posters[o.posterPath] = key;
      }
      for (var k in o) if (has(o, k) && k !== "mediaInfo" && k !== "credits" && k !== "relatedVideos") walk(o[k], depth + 1);
    })(json, 0);
    prune();
  }

  function prune() {
    var keys = Object.keys(state.media);
    if (keys.length <= CAP) return;
    keys.sort(function (a, b) { return state.media[a].at - state.media[b].at; });
    for (var i = 0; i < keys.length - CAP; i++) delete state.media[keys[i]];
    for (var p in state.posters) if (!state.media[state.posters[p]]) delete state.posters[p];
  }

  function loadState() {
    if (state.rsLoading || (state.rsAt && Date.now() - state.rsAt < TTL)) return;
    if (typeof window !== "undefined" && /^\/(login|setup|resetpassword)(\/|$)/.test(window.location.pathname)) return;
    state.rsLoading = true;
    var x = new XMLHttpRequest();
    x.__hgSkip = true;
    x.open("GET", STATE_URL);
    x.withCredentials = true;
    var done = function (data) { state.rs = data; state.rsAt = Date.now(); state.rsLoading = false; schedule(); };
    x.onload = function () {
      var d = null;
      try { d = x.status === 200 ? JSON.parse(x.responseText) : null; } catch (e) { d = null; }
      done(d && typeof d === "object" ? d : null);
    };
    x.onerror = function () { done(null); };
    x.send();
  }

  function hookXHR(XHR) {
    if (!XHR || !XHR.prototype || XHR.prototype.__hgTs) return;
    var open = XHR.prototype.open, send = XHR.prototype.send;
    XHR.prototype.__hgTs = true;
    XHR.prototype.open = function (method, url) {
      this.__hgTsUrl = String(method).toUpperCase() === "GET" ? String(url) : null;
      return open.apply(this, arguments);
    };
    XHR.prototype.send = function () {
      var self = this;
      if (!this.__hgSkip && this.__hgTsUrl && /^(https?:\/\/[^/]+)?\/api\/v1\//.test(this.__hgTsUrl) && this.addEventListener) {
        this.addEventListener("load", function () {
          try {
            if (self.status !== 200) return;
            remember(self.responseType === "json" ? self.response : JSON.parse(self.responseText));
            schedule();
          } catch (e) { /* not JSON */ }
        });
      }
      return send.apply(this, arguments);
    };
  }

  // ---- posters ----
  function cardKey(box) {
    var a = box.querySelector(".absolute.inset-0.rounded-xl > a[href]");
    var m = a && LINK.exec(a.getAttribute("href") || "");
    var img = box.querySelector("img"), pm = img && POSTER.exec(img.getAttribute("src") || "");
    if (m) {
      var key = m[1] + "/" + m[2];
      if (pm && state.media[key] && !state.posters[pm[1]]) state.posters[pm[1]] = key;
      return key;
    }
    return pm ? state.posters[pm[1]] || null : null;
  }

  function cards(doc, l) {
    var boxes = doc.querySelectorAll('[data-testid="title-card"] [role="link"]');
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i], key = cardKey(box), rec = key ? state.media[key] : null, s = statusOf(key, rec, state.rs);
      strip(doc, box, s, l);
      hover(doc, box, key, rec, s, l);
    }
  }

  function strip(doc, box, s, l) {
    var holder = box.firstElementChild, cur = box.querySelector("[data-hg-ts-strip]");
    var text = s ? short(s, l) : null;
    if (cur && (!text || cur.textContent !== text || cur.getAttribute("data-hg-ts-strip") !== s.kind || cur.parentNode !== holder)) { cur.parentNode.removeChild(cur); cur = null; }
    if (!text || cur || !holder) return;
    holder.appendChild(el(doc, "div", { "data-hg-ts-strip": s.kind, "class": "hg-ts-strip" }, text));
  }

  function hover(doc, box, key, rec, s, l) {
    var overlay = box.querySelector(".absolute.inset-0.rounded-xl");
    var bottom = overlay && overlay.querySelector(":scope > .absolute.bottom-0");
    if (!bottom) return;
    var cur = bottom.querySelector("[data-hg-ts-hover]"), sig = s ? s.kind + "|" + long(s, l) + "|" + (rec && rec.mediaUrl) : "";
    if (cur && cur.getAttribute("data-hg-ts-sig") !== sig) { cur.parentNode.removeChild(cur); cur = null; }
    var pad = overlay.querySelector(".px-2.text-white");
    if (!s || cur || (!cur && bottom.children.length)) { if (pad && !bottom.querySelector("[data-hg-ts-hover]")) pad.removeAttribute("data-hg-ts-pad"); return; }
    var wrap = el(doc, "div", { "data-hg-ts-hover": s.kind, "data-hg-ts-sig": sig, "class": "hg-ts-hover" });
    var url = (s.kind === "lib" || s.kind === "part") ? playUrl(rec, nav()) : null;
    if (url) {
      wrap.appendChild(el(doc, "div", { "data-hg-ts-caption": "", "class": "hg-ts-caption" }, long(s, l)));
      wrap.appendChild(playLink(doc, url, l, "hg-ts-bar hg-ts-play"));
    } else {
      wrap.appendChild(el(doc, "div", { "data-hg-ts-bar": s.kind, "class": "hg-ts-bar hg-ts-state" }, long(s, l)));
    }
    bottom.appendChild(wrap);
    if (pad) pad.setAttribute("data-hg-ts-pad", url ? "play" : "bar");
  }

  function playLink(doc, url, l, cls) {
    var app = /^moonfin:/.test(url);
    var a = el(doc, "a", { href: url, "data-hg-ts-play": "", "class": cls }, TEXT[l].play);
    if (!app) { a.setAttribute("target", "_blank"); a.setAttribute("rel", "noopener noreferrer"); }
    return a;
  }

  // ---- title page ----
  function pageKey() {
    if (typeof window === "undefined") return null;
    var m = /^\/(movie|tv)\/(\d+)\/?$/.exec(window.location.pathname);
    return m ? m[1] + "/" + m[2] : null;
  }

  function firstRequest(rec) {
    var r = (rec && rec.requests) || [];
    return r.slice().sort(function (a, b) { return Date.parse(a.at) - Date.parse(b.at); });
  }

  function hintFor(s, rec, l) {
    var t = TEXT[l], rows = [t.hint[s.kind]];
    if (s.kind === "release" && s.date) rows.push([t.hint.releaseDate, day(s.date, l)]);
    var reqs = firstRequest(rec);
    if (reqs.length) rows.push(t.who);
    reqs.forEach(function (r) { rows.push(day(r.at, l) + (r.by ? " · " + r.by : "")); });
    return { title: long(s, l).replace(/ · .*$/, ""), rows: rows };
  }

  function detail(doc, l) {
    var key = pageKey(), actions = doc.querySelector(".media-header .media-actions");
    var olds = doc.querySelectorAll("[data-hg-ts-detail]");
    if (!key || !actions) { for (var o = 0; o < olds.length; o++) olds[o].parentNode.removeChild(olds[o]); return; }
    var rec = state.media[key], s = statusOf(key, rec, state.rs);
    var lib = s && (s.kind === "lib" || s.kind === "part");
    var text = !s ? null : lib ? long(s, l) : (function () {
      var r = firstRequest(rec)[0];
      return long(s, l).replace(/ · .*$/, "") + (r ? " · " + fill(TEXT[l].requested, { d: day(r.at, l) }) : "");
    })();
    var cur = actions.querySelector(":scope > [data-hg-ts-detail]");
    for (var i = 0; i < olds.length; i++) if (olds[i] !== cur) olds[i].parentNode.removeChild(olds[i]);
    if (cur && (!text || cur.textContent !== text || cur.getAttribute("data-hg-ts-detail") !== s.kind)) { cur.parentNode.removeChild(cur); cur = null; }
    // Seerr's Jellyfin links (status pill, Play button, logo in the facts panel); on phones and tablets they open the Moonfin app instead, the web URL kept in data-hg-ts-web
    var links = [], all = rec && rec.mediaUrl ? doc.querySelectorAll(".media-header a[href], .media-page a[href]") : [];
    for (var k = 0; k < all.length; k++) if (all[k].getAttribute("href") === rec.mediaUrl || all[k].getAttribute("data-hg-ts-web") === rec.mediaUrl) links.push(all[k]);
    var app = links.length ? playUrl(rec, nav()) : null;
    if (app && /^moonfin:/.test(app)) links.forEach(function (a) {
      if (a.getAttribute("href") === app) return;
      a.setAttribute("data-hg-ts-web", rec.mediaUrl);
      a.setAttribute("href", app);
      a.removeAttribute("target");
    });
    var play = links.filter(function (a) { return actions.contains(a); })[0];
    var group = play && play.parentElement && play.parentElement.closest(".inline-flex");
    var groups = actions.querySelectorAll("[data-hg-ts-play-group]");
    for (var g = 0; g < groups.length; g++) if (!lib || groups[g] !== group) groups[g].removeAttribute("data-hg-ts-play-group");
    if (lib && group && !group.hasAttribute("data-hg-ts-play-group")) group.setAttribute("data-hg-ts-play-group", "");
    if (!text || cur) return;
    var b = el(doc, "span", { "data-hg-ts-detail": s.kind, "class": "hg-ts-detail " + (lib ? "hg-ts-detail-lib" : "hg-ts-detail-req"), role: "status", tabindex: "0" }, text);
    tip(b, hintFor(s, rec, l));
    if (lib && group) {
      var outer = group.parentNode === actions ? group : group.closest(".media-actions > *");
      actions.insertBefore(b, outer);
    } else actions.appendChild(b);
  }

  function style(doc) {
    if (doc.getElementById("hg-ts-style")) return;
    var s = doc.createElement("style");
    s.id = "hg-ts-style";
    s.textContent = ".hg-ts-strip{position:absolute;left:0;right:0;bottom:0;z-index:30;padding:.2rem .5rem;font-size:.72rem;line-height:1rem;font-weight:600;background:rgba(17,24,39,.82);border-top:2px solid;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;pointer-events:none}" +
      "[role=link]:has(.rounded-xl>a[href]) .hg-ts-strip{display:none}" +
      "[data-hg-ts-strip=lib]{border-color:#22c55e;color:#bbf7d0}[data-hg-ts-strip=part]{border-color:#38bdf8;color:#bae6fd}[data-hg-ts-strip=release]{border-color:#fbbf24;color:#fde68a}[data-hg-ts-strip=night],[data-hg-ts-strip=search],[data-hg-ts-strip=coming],[data-hg-ts-strip=approval]{border-color:#818cf8;color:#c7d2fe}" +
      ".hg-ts-hover{width:100%;display:flex;flex-direction:column;gap:.25rem}.hg-ts-caption{font-size:.72rem;line-height:1rem;font-weight:600;color:#86efac;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      ".hg-ts-bar{display:flex;align-items:center;justify-content:center;height:1.75rem;width:100%;box-sizing:border-box;padding:0 .5rem;border-radius:.375rem;border:1px solid;font-size:.75rem;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      ".hg-ts-play{background:rgba(22,163,74,.9);border-color:#22c55e;color:#fff !important;text-decoration:none !important}.hg-ts-play:hover{background:#16a34a}" +
      ".hg-ts-state{display:block;height:auto;min-height:1.75rem;padding:.3rem .5rem;line-height:1rem;white-space:normal;text-align:center;background:rgba(17,24,39,.75);border-color:#818cf8;color:#c7d2fe;pointer-events:none}[data-hg-ts-bar=release]{border-color:#fbbf24;color:#fde68a}" +
      "[data-hg-ts-pad=bar]{padding-bottom:3.75rem !important}[data-hg-ts-pad=play]{padding-bottom:4rem !important}" +
      ".hg-ts-detail{display:inline-flex;align-items:center;padding:.5rem 1rem;border-radius:.375rem;border:1px solid;font-size:.875rem;line-height:1.25rem;font-weight:500;white-space:nowrap;cursor:default;margin-left:.5rem}" +
      ".hg-ts-detail-req{background:rgba(79,70,229,.3);border-color:#818cf8;color:#e0e7ff}.hg-ts-detail-req[data-hg-ts-detail=release]{background:rgba(180,83,9,.3);border-color:#fbbf24;color:#fef3c7}" +
      ".hg-ts-detail-lib{background:rgba(22,163,74,.2);border-color:#22c55e;color:#bbf7d0;margin:0 .5rem 0 0}" +
      "[data-hg-ts-play-group]>a,[data-hg-ts-play-group]>span>button{background:rgba(22,163,74,.9) !important;border-color:#22c55e !important;color:#fff !important}[data-hg-ts-play-group]>a:hover,[data-hg-ts-play-group]>span>button:hover{background:#16a34a !important}" +
      "@media (max-width:639px){.hg-ts-detail{margin:.5rem 0 0;white-space:normal}.hg-ts-detail-lib{margin:0 .5rem 0 0}}";
    (doc.head || doc.documentElement).appendChild(s);
  }

  var timer = null;
  function schedule() {
    if (timer || typeof setTimeout === "undefined") return;
    timer = setTimeout(function () { timer = null; run(); }, 0);
  }

  function run() {
    if (typeof document === "undefined") return;
    try {
      loadState();
      var l = lang(document);
      style(document);
      cards(document, l);
      detail(document, l);
    } catch (e) { /* never break Seerr */ }
  }

  function ours(node) {
    return node.nodeType !== 1 || node.hasAttribute("data-hg-ts-strip") || node.hasAttribute("data-hg-ts-hover") || node.hasAttribute("data-hg-ts-detail") || node.id === "hg-ts-style" || node.id === "hg-tip";
  }

  var api = { statusOf: statusOf, playUrl: playUrl, remember: remember, run: run, day: day, state: state };
  if (typeof window === "undefined") return;
  window.hgTitleStatus = api;
  try {
    hookXHR(window.XMLHttpRequest);
    if (!window.MutationObserver || !document.body) return;
    run();
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var added = records[i].addedNodes;
        for (var n = 0; n < added.length; n++) if (!ours(added[n])) { schedule(); return; }
      }
    }).observe(document.body, { childList: true, subtree: true });
  } catch (e) { /* never break Seerr */ }
})();
