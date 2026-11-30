(function () {
  // Pages "Popular movies" / "Popular shows" with the tabs Popular, Classics & gems, Intriguing, their nav entries and the 6 home rows (the Top row of every tab; Jellyfin README "Popular movies and shows").
  // Data: window.HssPopular from scripts/popular.py (the 6 Top rows), a tab's rows from GET hss-popular/tabs; the user's own library and requests through their own session.
  var API = "hss-popular/";
  var TMDB_IMG = "https://image.tmdb.org/t/p/";
  // row: a Top row of data.rows; hide: each person can hide it (Settings → Home).
  var HOME = [
    { id: "TopShows", row: "tab-popular-tv-top", kind: "tv", after: "RecentlyAddedShows" },
    { id: "ClassicsShows", row: "tab-classics-tv-top", kind: "tv", after: "TopShows", hide: true },
    { id: "IntriguingShows", row: "tab-intriguing-tv-top", kind: "tv", after: "ClassicsShows", hide: true },
    { id: "TopMovies", row: "tab-popular-movie-top", kind: "movie", after: "RecentlyWatchedSeries" },
    { id: "ClassicsMovies", row: "tab-classics-movie-top", kind: "movie", after: "TopMovies", hide: true },
    { id: "IntriguingMovies", row: "tab-intriguing-movie-top", kind: "movie", after: "ClassicsMovies", hide: true }
  ];
  var TABS = ["popular", "classics", "intriguing"];
  var PREFS_ID = "hss-home";
  var PREFS_CLIENT = "hss";
  // Nav order follows the library order (Movies, Shows).
  var NAV = [
    { kind: "movie", label: "pageMovies", icon: "movie" },
    { kind: "tv", label: "pageShows", icon: "live_tv" }
  ];
  var TEXT = {
    en: {
      TopShows: "Top Switzerland: Series", TopMovies: "Top Switzerland: Movies", ClassicsShows: "Top Classics & gems: Series", ClassicsMovies: "Top Classics & gems: Movies",
      IntriguingShows: "Top Intriguing: Series", IntriguingMovies: "Top Intriguing: Movies", pageMovies: "Popular movies", pageShows: "Popular shows", close: "Close",
      tabPopular: "Popular", tabClassics: "Classics & gems", tabIntriguing: "Intriguing", loading: "Loading…", loadFailed: "The list could not be loaded. Close the page and open it again.",
      tonight: "\uD83C\uDF19 Download tonight", now: "⚡ Download now", tonightSub: "lower electricity cost", nowSub: "daytime electricity price", tonightHint: "Download tonight (lower electricity cost)", nowHint: "Download now (daytime electricity price)",
      limit: "Limit reached: {n} requests per {d} days", left: "{n} requests left this week", failed: "Request failed", season: "S",
      dailyFull: "Today's requests for everyone are used up, again tomorrow",
      night: "\uD83C\uDF19 Tonight", searching: "\uD83D\uDD0D Searching", unreleased: "\uD83D\uDCC5 Not released yet", downloading: "⬇️ Downloading", requested: "✓ Requested", declined: "Declined",
      empty: "Nothing on the list right now.", found: "available",
      details: "details", seasonLong: "Season {n}",
      tvCode: "Code for TV", tvHint: "On the TV in Moonfin, Settings, Requests sign-in (Jellyfin account): username {u}, password = this code. Valid {m} min (until {t}), once.", tvLimit: "Limit reached: 5 codes per hour", tvExpired: "Code expired: get a new one", tvFailed: "Code request failed",
      none: "Not able to download", notYet: "Not downloaded yet", checked: "checked {d} · rechecked daily", unchecked: "not checked yet", unknown: "Title not identified",
      source: "Sources: Netflix Top 10 Switzerland (weekly), TMDB popularity, where to stream in Switzerland by JustWatch (via TMDB).",
      sourceRated: "Sources: IMDb ratings and votes (via MDBList), TMDB, where to stream in Switzerland by JustWatch (via TMDB). Ordered by weighted IMDb rating; genre and region rows shuffled weekly.",
      settingsTitle: "Suggestion rows on the home", settingsHint: "Untick a row to hide it from your home, on the website and in the Jellyfin apps. Moonfin has its own home row settings.",
      pickTitle: "{t}: which seasons?", seasonRow: "Season {n} · {e} episodes", seasonParts: "Season {n} · {e} episodes, in parts of 25", part: "Episodes {a}–{b}",
      owned: "✓ In the library", queued: "⏳ Queued", partFailed: "⚠️ Failed, ask again", onWay: "✓ {n} requested", cancel: "Cancel", more: "＋ More seasons", moreHint: "Ask for seasons not in the library yet",
      pickHint: "Each season or part counts as 1 of your requests ({n} left).", pickHintFree: "Each season or part counts as 1 request."
    },
    de: {
      TopShows: "Top Schweiz: Serien", TopMovies: "Top Schweiz: Filme", ClassicsShows: "Top Klassiker & Geheimtipps: Serien", ClassicsMovies: "Top Klassiker & Geheimtipps: Filme",
      IntriguingShows: "Top Spannend: Serien", IntriguingMovies: "Top Spannend: Filme", pageMovies: "Beliebte Filme", pageShows: "Beliebte Serien", close: "Schliessen",
      tabPopular: "Beliebt", tabClassics: "Klassiker & Geheimtipps", tabIntriguing: "Spannend", loading: "Lädt…", loadFailed: "Die Liste konnte nicht geladen werden. Seite schliessen und wieder öffnen.",
      tonight: "\uD83C\uDF19 Heute Nacht herunterladen", now: "⚡ Jetzt herunterladen", tonightCard: "\uD83C\uDF19 Heute Nacht laden", nowCard: "⚡ Jetzt laden", tonightSub: "günstigerer Strom", nowSub: "Tagesstrompreis", tonightHint: "Heute Nacht herunterladen (günstigerer Strom)", nowHint: "Jetzt herunterladen (Tagesstrompreis)",
      limit: "Limite erreicht: {n} Anfragen pro {d} Tage", left: "Noch {n} Anfragen diese Woche", failed: "Anfrage fehlgeschlagen", season: "S",
      dailyFull: "Die Anfragen für heute sind für alle aufgebraucht, morgen wieder",
      night: "\uD83C\uDF19 Heute Nacht", searching: "\uD83D\uDD0D Wird gesucht", unreleased: "\uD83D\uDCC5 Noch nicht erschienen", downloading: "⬇️ Lädt herunter", requested: "✓ Angefragt", declined: "Abgelehnt",
      empty: "Gerade nichts auf der Liste.", found: "verfügbar",
      details: "Details", seasonLong: "Staffel {n}",
      tvCode: "Code für TV", tvHint: "Auf dem TV in Moonfin, Einstellungen, Requests-Anmeldung (Jellyfin-Konto): Benutzername {u}, Passwort = dieser Code. Gültig {m} Min. (bis {t}), einmal.", tvLimit: "Limite erreicht: 5 Codes pro Stunde", tvExpired: "Code abgelaufen: neuen anfordern", tvFailed: "Code-Anfrage fehlgeschlagen",
      none: "Nicht herunterladbar", notYet: "Noch nicht heruntergeladen", checked: "geprüft {d} · täglich neu geprüft", unchecked: "noch nicht geprüft", unknown: "Titel nicht erkannt",
      source: "Quellen: Netflix Top 10 Schweiz (wöchentlich), TMDB-Beliebtheit, Streaming-Angebot in der Schweiz von JustWatch (über TMDB).",
      sourceRated: "Quellen: IMDb-Bewertungen und -Stimmen (über MDBList), TMDB, Streaming-Angebot in der Schweiz von JustWatch (über TMDB). Sortiert nach gewichteter IMDb-Bewertung; Genre- und Regionen-Reihen wöchentlich gemischt.",
      settingsTitle: "Vorschlagsreihen auf der Startseite", settingsHint: "Reihe abwählen, um sie auf deiner Startseite auszublenden, auf der Website und in den Jellyfin-Apps. Moonfin hat eigene Einstellungen für die Startseiten-Reihen.",
      pickTitle: "{t}: welche Staffeln?", seasonRow: "Staffel {n} · {e} Folgen", seasonParts: "Staffel {n} · {e} Folgen, in Teilen zu 25", part: "Folgen {a}–{b}",
      owned: "✓ In der Bibliothek", queued: "⏳ In der Warteschlange", partFailed: "⚠️ Fehlgeschlagen, erneut anfragen", onWay: "✓ {n} angefragt", cancel: "Abbrechen", more: "＋ Weitere Staffeln", moreHint: "Staffeln anfragen, die noch nicht in der Bibliothek sind",
      pickHint: "Jede Staffel und jeder Teil zählt als 1 deiner Anfragen (noch {n}).", pickHintFree: "Jede Staffel und jeder Teil zählt als 1 Anfrage."
    }
  };
  var ICON = { night: "\uD83C\uDF19", now: "\u26A1", more: "＋" };
  // Same rule as the backend (popular/app.py): a season over CHUNK_OVER episodes only in parts of CHUNK_SIZE.
  var CHUNK_OVER = 30;
  var CHUNK_SIZE = 25;
  var TRENDING_PATH = "M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z";

  function langOf(lang) {
    return String(lang || "").toLowerCase().indexOf("de") === 0 ? "de" : "en";
  }

  function tr(lang, key, vars) {
    var s = TEXT[langOf(lang)][key] || TEXT.en[key] || key;
    for (var k in vars || {}) s = s.split("{" + k + "}").join(String(vars[k]));
    return s;
  }

  function titleOf(item, lang) {
    var t = item.t || {};
    return (langOf(lang) === "de" && t.de) || t.en || t.de || "";
  }

  function posterUrl(item, lang) {
    var p = item.p || {};
    var path = (langOf(lang) === "de" && p.de) || p.en;
    return typeof path === "string" && /^\/[A-Za-z0-9_.-]+$/.test(path) ? TMDB_IMG + "w342" + path : null;
  }

  function libraryMap(items) {
    var out = {};
    for (var i = 0; i < (items || []).length; i++) {
      var it = items[i];
      var tmdb = it && it.ProviderIds && it.ProviderIds.Tmdb;
      if (!tmdb || (it.Type !== "Movie" && it.Type !== "Series")) continue;
      out[(it.Type === "Movie" ? "movie/" : "tv/") + tmdb] = { id: it.Id, server: it.ServerId || "", type: it.Type };
    }
    return out;
  }

  // Every rank: the user's own titles, requestable ones and those without a release yet; owned but not in this user's library view = hidden.
  function visible(items, lib) {
    var out = [];
    for (var i = 0; i < (items || []).length; i++) {
      var it = items[i];
      var jf = it.id ? (lib || {})[it.k + "/" + it.id] || null : null;
      if (jf || (it.f && it.x) || (it.n && !it.o)) out.push({ item: it, jf: jf });
    }
    return out;
  }

  function dayOf(iso, lang) {
    var d = new Date(iso + "T12:00:00");
    return isNaN(d.getTime()) ? iso : d.toLocaleDateString(langOf(lang) === "de" ? "de-CH" : "en-GB", { day: "numeric", month: "short" });
  }

  function el(doc, tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // TV: icon only, the labels do not fit the poster width there; fillRow adds a legend.
  // Cards use the short "...Card" text where there is one (de); the second line shows only on posters >= 150 px (CSS), always in the overlay.
  function reqButton(doc, lang, mode, tv, overlay) {
    var k = mode === "night" ? "tonight" : "now";
    var b = el(doc, "button", "hssTopBtn hssTopBtn-" + mode + (tv ? " hssTopBtn-icon" : ""), tv ? ICON[mode] : null);
    if (!tv) {
      b.appendChild(el(doc, "span", "hssBtnMain", tr(lang, overlay ? k : (TEXT[langOf(lang)][k + "Card"] ? k + "Card" : k))));
      b.appendChild(el(doc, "span", "hssBtnSub", tr(lang, k + "Sub")));
    }
    b.setAttribute("type", "button");
    return b;
  }

  // Opener of the details overlay: stable per title, so the focus finds the card again after a repaint.
  function detailKey(it) {
    return it.id ? it.k + "/" + it.id : "rank/" + it.k + "/" + it.r;
  }

  // The request part of a card, also shown in the details overlay (tv: icon-only buttons).
  function actionsFor(doc, it, lang, tv, states, overlay) {
    var name = titleOf(it, lang);
    var actions = el(doc, "div", "hssTopActions");
    if (!it.x) {
      ["night", "now"].forEach(function (mode) {
        var off = reqButton(doc, lang, mode, tv, overlay);
        off.disabled = true;
        actions.appendChild(off);
      });
      actions.appendChild(el(doc, "div", "hssTopHint", it.u ? tr(lang, "unknown") : it.c ? tr(lang, "checked", { d: dayOf(it.c, lang) }) : tr(lang, "unchecked")));
      return actions;
    }
    var st = states && states.entries ? states.entries[it.x] : null;
    if (st && st.state !== "requestable") {
      var label = st.state === "requested" ? tr(lang, st.badge || "requested") : st.state === "declined" ? tr(lang, "declined") : tr(lang, "requested");
      actions.appendChild(el(doc, "div", "hssTopState", label));
      return actions;
    }
    var full = states && typeof states.left === "number" && states.left <= 0;
    var capped = !full && !!(states && states.dailyFull);
    var pick = it.k === "tv" && Array.isArray(it.ss) && it.ss.length > 0;
    ["night", "now"].forEach(function (mode) {
      var b = reqButton(doc, lang, mode, tv, overlay);
      b.setAttribute("data-hss-x", it.x);
      b.setAttribute("data-hss-mode", mode);
      if (pick) {
        b.setAttribute("data-hss-pick", "1");
        b.hssItem = it;
      }
      b.setAttribute("title", tr(lang, mode === "night" ? "tonightHint" : "nowHint"));
      b.setAttribute("aria-label", name + ": " + tr(lang, mode === "night" ? "tonightHint" : "nowHint"));
      if (full || capped) b.disabled = true;
      actions.appendChild(b);
    });
    if (full) actions.appendChild(el(doc, "div", "hssTopHint", tr(lang, "limit", { n: states.limit, d: states.days })));
    else if (capped) actions.appendChild(el(doc, "div", "hssTopHint", tr(lang, "dailyFull")));
    else if (st && st.requested > 0) actions.appendChild(el(doc, "div", "hssTopHint", tr(lang, "onWay", { n: st.requested })));
    return actions;
  }

  // "More seasons" of a series in the library (entry it.m): only while a season or part is left to ask; opens the season choice with both modes.
  function moreActions(doc, it, lang, tv, states) {
    var st = it.m && it.k === "tv" && Array.isArray(it.ss) && states && states.entries ? states.entries[it.m] : null;
    if (!st || st.state !== "requestable") return null;
    var actions = el(doc, "div", "hssTopActions");
    var b = el(doc, "button", "hssTopBtn hssTopBtn-more" + (tv ? " hssTopBtn-icon" : ""), tv ? ICON.more : tr(lang, "more"));
    b.type = "button";
    b.setAttribute("data-hss-x", it.m);
    b.setAttribute("data-hss-mode", "more");
    b.setAttribute("data-hss-pick", "1");
    b.setAttribute("title", tr(lang, "moreHint"));
    b.setAttribute("aria-label", titleOf(it, lang) + ": " + tr(lang, "moreHint"));
    b.hssItem = it;
    b.disabled = (typeof states.left === "number" && states.left <= 0) || !!states.dailyFull;
    actions.appendChild(b);
    return actions;
  }

  // Season choice of a series card: each offered season, a big one in parts; owned / requested / queued ones show their state instead of a box.
  // mode "more" (series in the library): only what is left to ask, a button per mode.
  function seasonPicker(doc, it, mode, lang, states) {
    var x = it.x || it.m;
    var more = mode === "more";
    var st = (states && states.entries && states.entries[x]) || {};
    var seasons = st.seasons || {}, chunks = st.chunks || {};
    var left = states && typeof states.left === "number" ? states.left : null;
    var title = tr(lang, "pickTitle", { t: titleOf(it, lang) });
    var root = el(doc, "div", "hssSeasons");
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-modal", "true");
    root.setAttribute("aria-label", title);
    root.setAttribute("data-hss-x", x);
    root.setAttribute("data-hss-mode", mode);
    var box = root.appendChild(el(doc, "div", "hssSeasonsBox focuscontainer"));
    box.appendChild(el(doc, "h2", null, title));
    var list = box.appendChild(el(doc, "div", "hssSeasonList"));
    function stateText(s) {
      if (!s) return null;
      if (s.state === "owned") return tr(lang, "owned");
      if (s.state === "queued") return tr(lang, "queued");
      if (s.state === "failed") return tr(lang, "partFailed");
      if (s.state === "declined") return tr(lang, "declined");
      return tr(lang, s.badge || "requested");
    }
    function open(s) {
      return !s || s.state === "failed";
    }
    function row(name, s, season, chunk) {
      if (more && !open(s)) return;
      var r = list.appendChild(el(doc, "label", "hssSeasonRow"));
      if (open(s)) {
        var b = r.appendChild(el(doc, "input"));
        b.type = "checkbox";
        b.setAttribute("data-season", String(season));
        if (chunk != null) b.setAttribute("data-chunk", String(chunk));
      }
      r.appendChild(el(doc, "span", "hssSeasonName", name));
      if (s) r.appendChild(el(doc, "span", "hssSeasonState", stateText(s)));
    }
    it.ss.forEach(function (pair) {
      var n = pair[0], eps = pair[1];
      if (eps <= CHUNK_OVER) {
        row(tr(lang, "seasonRow", { n: n, e: eps }), seasons[String(n)], n, null);
        return;
      }
      var parts = [];
      for (var j = 0; j * CHUNK_SIZE < eps; j++) parts.push(chunks[n + ":" + j]);
      if (!more || parts.some(open)) list.appendChild(el(doc, "div", "hssSeasonGroup", tr(lang, "seasonParts", { n: n, e: eps })));
      for (var i = 0; i * CHUNK_SIZE < eps; i++) row(tr(lang, "part", { a: i * CHUNK_SIZE + 1, b: Math.min(eps, (i + 1) * CHUNK_SIZE) }), chunks[n + ":" + i], n, i);
    });
    box.appendChild(el(doc, "div", "hssSeasonsHint", left === null ? tr(lang, "pickHintFree") : tr(lang, "pickHint", { n: left })));
    var actions = box.appendChild(el(doc, "div", "hssSeasonsActions"));
    var gos = (more ? ["night", "now"] : [mode]).map(function (m) {
      var go = actions.appendChild(el(doc, "button", "hssSeasonsGo"));
      go.type = "button";
      go.setAttribute("data-hss-mode", m);
      return go;
    });
    actions.appendChild(el(doc, "button", "hssSeasonsCancel", tr(lang, "cancel"))).type = "button";
    function update() {
      var boxes = [].slice.call(list.querySelectorAll("input[type=checkbox]"));
      var n = boxes.filter(function (b) { return b.checked; }).length;
      boxes.forEach(function (b) { b.disabled = !b.checked && left !== null && n >= left; });
      gos.forEach(function (go) {
        var label = tr(lang, go.getAttribute("data-hss-mode") === "night" ? "tonight" : "now");
        go.textContent = n ? label + ": " + n : label;
        go.disabled = n === 0;
      });
    }
    root.addEventListener("change", update);
    update();
    return root;
  }

  // The checked seasons / parts of a season choice, as request extras.
  function pickedSeasons(root) {
    return [].slice.call(root.querySelectorAll("input[type=checkbox]")).filter(function (b) { return b.checked; }).map(function (b) {
      var x = { season: Number(b.getAttribute("data-season")) };
      if (b.hasAttribute("data-chunk")) x.chunk = Number(b.getAttribute("data-chunk"));
      return x;
    });
  }

  // states: answer of GET hss-popular/state ({entries: {id: {state, badge}}, left, limit, days}) or null while unknown.
  function card(doc, entry, lang, tv, states) {
    var it = entry.item;
    var name = titleOf(it, lang);
    var c;
    if (entry.jf) {
      c = el(doc, "a", "hssTopCard");
      c.setAttribute("href", "#/details?id=" + encodeURIComponent(entry.jf.id) + "&serverId=" + encodeURIComponent(entry.jf.server));
    } else {
      c = el(doc, "div", "hssTopCard hssTopDim" + (it.x || !checkedNone(it) ? "" : " hssTopNone"));
    }
    var ranked = it.r != null;
    c.setAttribute("aria-label", ranked ? it.r + ". " + name : name);
    c.setAttribute("title", name + (it.y ? " (" + it.y + ")" : ""));
    if (ranked) {
      var rank = el(doc, "div", String(it.r).length > 1 ? "hssTopRank hssTopRank-2" : "hssTopRank", String(it.r));
      rank.setAttribute("aria-hidden", "true");
      c.appendChild(rank);
    } else {
      c.classList.add("hssTopNoRank");
    }
    var poster;
    if (entry.jf) {
      poster = el(doc, "div", "hssTopPoster");
    } else {
      poster = el(doc, "button", "hssTopPoster hssTopOpen");
      poster.setAttribute("type", "button");
      poster.setAttribute("data-hss-key", detailKey(it));
      poster.setAttribute("aria-label", name + ": " + tr(lang, "details"));
      poster.hssItem = it;
    }
    var url = posterUrl(it, lang);
    if (url) poster.style.backgroundImage = 'url("' + url + '")';
    else poster.appendChild(el(doc, "div", "hssTopNoPoster", name));
    if (it.k === "tv" && it.s) poster.appendChild(el(doc, "div", "hssTopSeason", tr(lang, "season") + it.s));
    c.appendChild(poster);
    if (entry.jf) {
      // Play on TV (details.js, window.HssPlayTv): the native card icon; its click handler keeps the card link from opening.
      var P = (doc.defaultView || {}).HssPlayTv;
      var pb = !tv && P && P.cardIcon && P.cardIcon(doc, { id: entry.jf.id, type: entry.jf.type || (it.k === "tv" ? "Series" : "Movie"), name: name }, lang);
      if (pb) poster.appendChild(pb);
      var more = moreActions(doc, it, lang, tv, states);
      if (more) c.appendChild(more);
      return c;
    }
    if (!it.x) {
      if (checkedNone(it)) poster.appendChild(el(doc, "div", "hssTopBanner", tr(lang, "none")));
    } else {
      var res = el(doc, "div", "hssTopBadge", it.f);
      res.setAttribute("title", it.f + " " + tr(lang, "found"));
      poster.appendChild(res);
    }
    poster.appendChild(band(doc, lang));
    c.appendChild(actionsFor(doc, it, lang, tv, states));
    return c;
  }

  // Checked without a suitable release (or not identified); a title not checked yet is only dimmed.
  function checkedNone(it) {
    return !it.x && (!!it.c || !!it.u);
  }

  // The bottom band of the TV placeholder poster (trending_art.py band), drawn over the TMDB poster.
  function band(doc, lang) {
    var text = tr(lang, "notYet");
    var b = el(doc, "div", text.length > 20 ? "hssTopBand hssTopBandLong" : "hssTopBand");
    b.setAttribute("aria-hidden", "true");
    b.appendChild(el(doc, "span", "hssTopBandIcon"));
    b.appendChild(el(doc, "span", "hssTopBandText", text));
    return b;
  }

  function rowKey(entries, lang, states, doc) {
    var play = doc && doc.defaultView && doc.defaultView.HssPlayTv ? "p" : "";
    return langOf(lang) + play + "|" + entries.map(function (e) {
      var x = e.item.x || e.item.m;
      var st = states && states.entries && x ? states.entries[x] : null;
      return [e.item.k, e.item.id, e.item.s, e.item.r, e.jf ? e.jf.id : "", st ? st.state + st.badge : ""].join(":");
    }).join(",") + "|" + (states ? states.left + ":" + !!states.dailyFull : "");
  }

  // Jellyfin's .overflowPortraitCard widths (vw per min-width in px), so the posters match Hidden Gems; below 700 px the CSS default applies.
  var CARD_VW = [[2100, 9.3], [1920, 10.41], [1600, 11.6], [1400, 13.3], [1200, 15.5], [800, 18.5], [700, 23.1]];

  function fitPoster(viewport) {
    for (var i = 0; i < CARD_VW.length; i++) if (viewport >= CARD_VW[i][0]) return Math.round(CARD_VW[i][1] * viewport / 100);
    return null;
  }

  function measure(list) {
    var win = list.ownerDocument.defaultView;
    if (!win) return undefined;
    return fitPoster(win.innerWidth);
  }

  function applyFit(list, p) {
    if (p === undefined) return;
    if (p) list.style.setProperty("--hss-p", p + "px");
    else list.style.removeProperty("--hss-p");
  }

  function fitRow(list) {
    applyFit(list, measure(list));
  }

  // All reads first, then all writes: a write between two reads forces a full layout of the page per row.
  function fitAll(root) {
    var lists = root.querySelectorAll(".hssTopScroll");
    var sizes = [];
    for (var i = 0; i < lists.length; i++) sizes.push(measure(lists[i]));
    for (var j = 0; j < lists.length; j++) applyFit(lists[j], sizes[j]);
    return sizes[0];
  }

  // The page's rows all have the viewport's width: a size measured once per width is set before the page is attached (one layout instead of two).
  function prefit(root, memo, width) {
    if (!memo || memo.width !== width) return false;
    var lists = root.querySelectorAll(".hssTopScroll");
    for (var i = 0; i < lists.length; i++) applyFit(lists[i], memo.p);
    return true;
  }

  function fillRow(sec, entries, lang, tv, states) {
    var list = sec.querySelector(".hssTopScroll");
    while (list.firstChild) list.removeChild(list.firstChild);
    for (var i = 0; i < entries.length; i++) list.appendChild(card(sec.ownerDocument, entries[i], lang, tv, states));
    var title = sec.querySelector(".sectionTitleContainer");
    var legend = title && title.querySelector(".hssTopLegend");
    if (tv && title && list.querySelector(".hssTopBtn")) {
      if (!legend) legend = title.appendChild(el(sec.ownerDocument, "div", "hssTopLegend"));
      legend.textContent = ICON.night + " " + tr(lang, "tonightHint") + " \u00B7 " + ICON.now + " " + tr(lang, "nowHint");
    } else if (legend) legend.remove();
    if (sec.isConnected) fitRow(list);
  }

  var ROW = '<div class="sectionTitleContainer sectionTitleContainer-cards padded-left"><h2 class="sectionTitle sectionTitle-cards"></h2></div>' +
    '<div class="hssTopScroll focuscontainer-x"></div>';

  function homeRow(data, h) {
    var rows = (data && data.rows) || [];
    for (var i = 0; i < rows.length; i++) if (rows[i] && rows[i].id === h.row) return rows[i];
    return null;
  }

  function homeItems(data, h) {
    var r = homeRow(data, h);
    return (r && r.items) || [];
  }

  function homeName(data, h, lang) {
    return tr(lang, h.id);
  }

  function hideable(h) {
    return !!h.hide;
  }

  function isHidden(h, hidden) {
    return hideable(h) && (hidden || []).indexOf(h.id) !== -1;
  }

  // The home rows with data the user has not hidden.
  function homeShown(data, hidden) {
    return HOME.filter(function (h) { return !isHidden(h, hidden) && homeItems(data, h).length; });
  }

  // A row's anchor; an anchor that is one of our rows and not shown hands over its own.
  function anchorOf(h, ids) {
    var after = h.after;
    for (var n = 0; n < HOME.length; n++) {
      var a = HOME.filter(function (x) { return x.id === after; })[0];
      if (!a || ids.indexOf(a.id) !== -1) break;
      after = a.after;
    }
    return after;
  }

  function syncHome(container, data, lib, lang, states, hidden) {
    var doc = container.ownerDocument;
    var tv = doc.documentElement.classList.contains("layout-tv");
    var ids = homeShown(data, hidden).map(function (h) { return h.id; });
    for (var i = 0; i < HOME.length; i++) {
      var h = HOME[i];
      var entries = isHidden(h, hidden) ? [] : visible(homeItems(data, h), lib);
      var sec = container.querySelector(".verticalSection." + h.id + "[data-hss-client]");
      if (!entries.length) {
        if (sec) sec.remove();
        continue;
      }
      var key = rowKey(entries, lang, states, doc);
      if (sec && sec.getAttribute("data-hss-client") === key) continue;
      if (!sec) {
        // Its slot from empty-sections.js, else right after its anchor; neither yet = wait (appended it would show at the top).
        var slot = container.querySelector('[data-hss-placeholder="' + h.id + '"]');
        var after = anchorOf(h, ids);
        var anchor = slot ? null : container.querySelector(".verticalSection." + after + ', [data-hss-placeholder="' + after + '"]');
        if (!slot && !anchor) continue;
        sec = el(doc, "div", "verticalSection hssTopRow " + h.id);
        sec.innerHTML = ROW;
        sec.style.order = (slot || anchor).style.order;
        container.insertBefore(sec, slot || anchor.nextSibling);
      }
      sec.setAttribute("data-hss-client", key);
      sec.querySelector("h2").textContent = homeName(data, h, lang);
      fillRow(sec, entries, lang, tv, states);
    }
  }

  // Slots for the home layout (empty-sections.js reads window.HssExtraRows): only rows with data.
  function extraRows(data, hidden) {
    var shown = homeShown(data, hidden);
    var ids = shown.map(function (h) { return h.id; });
    return shown.map(function (h) {
      return { id: h.id, after: anchorOf(h, ids), name: { en: homeName(data, h, "en"), de: homeName(data, h, "de") } };
    });
  }

  function parseHidden(value) {
    var ids = HOME.filter(hideable).map(function (h) { return h.id; });
    return String(value || "").split(",").filter(function (id) { return ids.indexOf(id) !== -1; });
  }

  // The user's own display preferences (server-side, every browser and app of the account); nothing stored = every row on.
  function loadHidden(api) {
    if (!api.getDisplayPreferences) return Promise.resolve([]);
    return api.getDisplayPreferences(PREFS_ID, api.getCurrentUserId(), PREFS_CLIENT)
      .then(function (p) { return parseHidden(p && p.CustomPrefs && p.CustomPrefs.hiddenRows); }, function () { return []; });
  }

  function saveHidden(api, hidden) {
    var uid = api.getCurrentUserId();
    return api.getDisplayPreferences(PREFS_ID, uid, PREFS_CLIENT)
      .then(null, function () { return null; })
      .then(function (p) {
        p = p || {};
        p.Id = p.Id || PREFS_ID;
        var custom = {};
        for (var k in p.CustomPrefs || {}) custom[k] = p.CustomPrefs[k];
        custom.hiddenRows = parseHidden(hidden.join(",")).join(",");
        p.CustomPrefs = custom;
        return api.updateDisplayPreferences(PREFS_ID, p, uid, PREFS_CLIENT);
      });
  }

  // Settings → Home: a box per hideable row with titles (Top Classics & gems / Intriguing), first in the page; Jellyfin's own section pickers are hidden there (empty-sections.js).
  function homeSettings(doc, data, lang, hidden, onChange) {
    var host = doc.querySelector(".homeScreenSettingsContainer");
    var rows = HOME.filter(function (h) { return hideable(h) && homeItems(data, h).length; });
    if (!host || !rows.length) return null;
    var box = host.querySelector(".hssHomeRowsSettings");
    var key = (hidden || []).join(",");
    if (box && box.hssHidden === key) return box;
    if (!box) {
      box = el(doc, "div", "verticalSection hssHomeRowsSettings");
      box.appendChild(el(doc, "h2", "sectionTitle", tr(lang, "settingsTitle")));
      for (var i = 0; i < rows.length; i++) {
        // Parsed markup: Jellyfin's custom-elements polyfill upgrades is= on insertion (its createElement fails on an options argument).
        var label = el(doc, "label", "checkboxContainer");
        label.innerHTML = '<input type="checkbox" is="emby-checkbox" class="emby-checkbox"><span class="checkboxLabel"></span>';
        label.firstChild.setAttribute("data-hss-row", rows[i].id);
        label.lastChild.textContent = homeName(data, rows[i], lang);
        box.appendChild(label);
      }
      box.appendChild(el(doc, "div", "fieldDescription", tr(lang, "settingsHint")));
      box.addEventListener("change", function () {
        var off = [];
        var all = box.querySelectorAll("input[data-hss-row]");
        for (var j = 0; j < all.length; j++) if (!all[j].checked) off.push(all[j].getAttribute("data-hss-row"));
        box.hssHidden = off.join(",");
        onChange(off);
      });
      host.insertBefore(box, host.firstChild);
    }
    var inputs = box.querySelectorAll("input[data-hss-row]");
    for (var n = 0; n < inputs.length; n++) inputs[n].checked = (hidden || []).indexOf(inputs[n].getAttribute("data-hss-row")) === -1;
    box.hssHidden = key;
    return box;
  }

  function navKind(kind) {
    return kind === "movie" ? NAV[0] : NAV[1];
  }

  function navSel(kind) {
    return '.hssPopularNav[data-hss-kind="' + kind + '"]';
  }

  function tagNav(e, n) {
    e.classList.add("hssPopularNav");
    e.setAttribute("data-hss-kind", n.kind);
    e.setAttribute("href", "#/home");
    return e;
  }

  function setLabel(e, label) {
    var t = e.querySelector(".navMenuOptionText, .MuiListItemText-primary");
    if (t) {
      if (t.textContent !== label) t.textContent = label;
    } else if (e.tagName === "BUTTON") {
      if (e.getAttribute("title") !== label) e.setAttribute("title", label);
      if (e.getAttribute("aria-label") !== label) e.setAttribute("aria-label", label);
    } else {
      var last = null;
      for (var n = 0; n < e.childNodes.length; n++) if (e.childNodes[n].nodeType === 3) last = e.childNodes[n];
      if (!last) last = e.appendChild(e.ownerDocument.createTextNode(""));
      if (last.nodeValue !== label) last.nodeValue = label;
    }
  }

  // One entry per kind in each place, in NAV order: a missing one goes after the previous kind's entry, else before the next kind's, else where place() puts the first.
  function ensure(scope, build, place, wrap) {
    wrap = wrap || function (e) { return e; };
    var prev = null;
    for (var i = 0; i < NAV.length; i++) {
      var have = scope.querySelector(navSel(NAV[i].kind));
      if (!have) {
        have = build(NAV[i]);
        var next = null;
        for (var j = i + 1; j < NAV.length && !next; j++) next = scope.querySelector(navSel(NAV[j].kind));
        if (prev) wrap(prev).parentNode.insertBefore(wrap(have), wrap(prev).nextSibling);
        else if (next) wrap(next).parentNode.insertBefore(wrap(have), wrap(next));
        else place(wrap(have));
      }
      prev = have;
    }
  }

  // The open page's entries take the real selected classes (the theme's own look); Jellyfin's selected entry is neutralised by CSS on the body class, which React re-renders cannot undo.
  function markNav(doc, open) {
    if (doc.body) doc.body.classList.toggle("hssPopularOpen", !!open);
    var all = doc.querySelectorAll(".hssPopularNav[data-hss-kind]");
    for (var i = 0; i < all.length; i++) {
      var e = all[i];
      if (e.tagName === "BUTTON") continue;
      var on = !!open && e.getAttribute("data-hss-kind") === open;
      if (e.closest(".MuiDrawer-paper, .MuiStack-root")) e.classList.toggle("Mui-selected", on);
      if (e.classList.contains("navMenuOption")) e.classList.toggle("navMenuOption-selected", on);
      if (on) e.setAttribute("aria-current", "page");
      else e.removeAttribute("aria-current");
    }
  }

  function navLinks(doc, lang, open) {
    var stale = doc.querySelectorAll(".hssPopularNav:not([data-hss-kind])");
    for (var s = 0; s < stale.length; s++) (stale[s].closest(".MuiDrawer-paper li") || stale[s]).remove();
    var bar = null;
    var links = doc.querySelectorAll(".MuiStack-root > a[href*='collectionType=tvshows']");
    if (links.length) bar = links[links.length - 1];
    if (bar) {
      ensure(bar.parentNode, function (n) {
        var a = bar.cloneNode(true);
        a.className = bar.className;
        var path = a.querySelector("svg path");
        if (path) path.setAttribute("d", TRENDING_PATH);
        for (var k = a.childNodes.length - 1; k >= 0; k--) if (a.childNodes[k].nodeType === 3) a.removeChild(a.childNodes[k]);
        return tagNav(a, n);
      }, function (a) { bar.parentNode.insertBefore(a, bar.nextSibling); });
    }
    var menu = doc.querySelector(".mainDrawer .customMenuOptions");
    if (menu) {
      ensure(menu, function (n) {
        var m = el(doc, "a", "navMenuOption lnkMediaFolder emby-button");
        m.innerHTML = '<span class="material-icons navMenuOptionIcon trending_up" aria-hidden="true"></span><span class="navMenuOptionText"></span>';
        return tagNav(m, n);
      }, function (m) { menu.appendChild(m); });
    }
    var favs = doc.querySelectorAll(".MuiDrawer-paper a[href='#/home?tab=1']");
    for (var f = 0; f < favs.length; f++) {
      var li = favs[f].closest("li");
      if (!li) continue;
      ensure(li.parentNode, function (n) {
        var copy = li.cloneNode(true);
        var link = copy.querySelector("a");
        link.classList.remove("Mui-selected");
        var icon = link.querySelector("svg path");
        if (icon) icon.setAttribute("d", TRENDING_PATH);
        tagNav(link, n);
        return link;
      }, function (item) { li.parentNode.insertBefore(item, li.nextSibling); }, function (link) { return link.closest("li"); });
    }
    var right = doc.documentElement.classList.contains("layout-tv") && doc.querySelector(".skinHeader .headerRight");
    if (right) {
      ensure(right, function (n) {
        var b = el(doc, "button", "headerButton headerButtonRight paper-icon-button-light");
        b.setAttribute("type", "button");
        b.innerHTML = '<span class="material-icons ' + n.icon + '" aria-hidden="true"></span>';
        tagNav(b, n);
        b.removeAttribute("href");
        return b;
      }, function (b) { right.insertBefore(b, right.querySelector(".headerSearchButton")); });
    }
    var all = doc.querySelectorAll(".hssPopularNav[data-hss-kind]");
    for (var i = 0; i < all.length; i++) setLabel(all[i], tr(lang, navKind(all[i].getAttribute("data-hss-kind")).label));
    markNav(doc, open || null);
  }

  // A tab as the backend serves it ({rows: [{id, name, logo, ranked, keys}], items: {key: item}}) → rows with their items; rank only on ranked rows.
  function expandTab(payload) {
    if (!payload || !Array.isArray(payload.rows)) return null;
    var items = payload.items || {};
    return payload.rows.map(function (r) {
      var list = [];
      (r.keys || []).forEach(function (k) {
        if (!items[k]) return;
        var it = {};
        for (var f in items[k]) it[f] = items[k][f];
        it.r = r.ranked ? list.length + 1 : null;
        list.push(it);
      });
      return { id: r.id, name: r.name, logo: r.logo, ranked: !!r.ranked, items: list };
    });
  }

  function tabLabel(tab) {
    return "tab" + tab.charAt(0).toUpperCase() + tab.slice(1);
  }

  // kind "movie" or "tv", tab one of TABS; rows: the tab's rows (expandTab), null while it loads, false when it failed (then only its Top row from data.rows).
  function buildPage(doc, data, lib, lang, tv, states, kind, tab, rows) {
    var nav = navKind(kind);
    tab = TABS.indexOf(tab) === -1 ? TABS[0] : tab;
    var page = el(doc, "div", "hssPopularPage focuscontainer");
    page.setAttribute("data-hss-kind", nav.kind);
    page.setAttribute("data-hss-tab", tab);
    var head = el(doc, "div", "hssPopularHead padded-left padded-right");
    head.appendChild(el(doc, "h1", "sectionTitle", tr(lang, nav.label)));
    var tvb = el(doc, "button", "hssTvCodeBtn", tr(lang, "tvCode"));
    tvb.setAttribute("type", "button");
    head.appendChild(tvb);
    var close = el(doc, "button", "hssPopularClose paper-icon-button-light");
    close.setAttribute("type", "button");
    close.setAttribute("aria-label", tr(lang, "close"));
    close.innerHTML = '<span class="material-icons close" aria-hidden="true"></span>';
    head.appendChild(close);
    page.appendChild(head);
    var bar = el(doc, "div", "hssPopularTabs padded-left padded-right focuscontainer-x");
    bar.setAttribute("role", "tablist");
    TABS.forEach(function (t) {
      var b = el(doc, "button", "hssPopularTab", tr(lang, tabLabel(t)));
      b.setAttribute("type", "button");
      b.setAttribute("role", "tab");
      b.setAttribute("data-hss-tab", t);
      b.setAttribute("aria-selected", String(t === tab));
      bar.appendChild(b);
    });
    page.appendChild(bar);
    var list = rows;
    if (!Array.isArray(list)) {
      var top = ((data && data.rows) || []).filter(function (r) { return r && r.id === "tab-" + tab + "-" + nav.kind + "-top"; });
      list = top.map(function (r) { return { id: r.id, name: r.name, logo: null, items: r.items }; });
    }
    for (var i = 0; i < list.length; i++) {
      var entries = visible(list[i].items, lib);
      if (!entries.length) continue;
      var sec = el(doc, "div", "verticalSection hssTopRow");
      sec.innerHTML = ROW;
      sec.setAttribute("data-hss-row", list[i].id);
      var h2 = sec.querySelector("h2");
      if (list[i].logo && /^\/[A-Za-z0-9_.-]+$/.test(list[i].logo)) {
        var img = el(doc, "img", "hssTopLogo");
        img.setAttribute("src", TMDB_IMG + "w92" + list[i].logo);
        img.setAttribute("alt", "");
        h2.parentNode.insertBefore(img, h2);
      }
      h2.textContent = (list[i].name && (list[i].name[langOf(lang)] || list[i].name.en)) || "";
      fillRow(sec, entries, lang, tv, states);
      page.appendChild(sec);
    }
    if (!Array.isArray(rows)) page.appendChild(el(doc, "div", "hssPopularLoading padded-left", tr(lang, rows === false ? "loadFailed" : "loading")));
    else if (page.querySelectorAll(".hssTopRow").length === 0) page.appendChild(el(doc, "div", "padded-left", tr(lang, "empty")));
    page.appendChild(el(doc, "div", "hssPopularSource padded-left padded-right", tr(lang, tab === "popular" ? "source" : "sourceRated")));
    return page;
  }

  function request(win, api, x, mode, extra) {
    var body = { id: x, mode: mode };
    for (var k in extra || {}) body[k] = extra[k];
    return win.fetch(api.getUrl(API + "request"), {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Emby-Token": api.accessToken() },
      body: JSON.stringify(body)
    }).then(function (r) {
      return r.json().then(function (b) { return { status: r.status, body: b }; }, function () { return { status: r.status, body: {} }; });
    });
  }

  // One-time code for the Seerr facade sign-in on a TV (Smart-TV Moonfin has only username + password); the backend takes the user from the token only.
  function tvCode(win, api) {
    return win.fetch(api.getUrl(API + "tv-code"), {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Emby-Token": api.accessToken() },
      body: "{}"
    }).then(function (r) {
      return r.json().then(function (b) { return { status: r.status, body: b }; }, function () { return { status: r.status, body: {} }; });
    });
  }

  function tvCodeBox(doc, lang, r) {
    var box = el(doc, "div", "hssTvCode padded-left padded-right");
    box.setAttribute("role", "status");
    var b = (r && r.body) || {};
    if (r && r.status === 200 && typeof b.code === "string") {
      var t = new Date(b.expires);
      var until = isNaN(t.getTime()) ? "" : t.toLocaleTimeString(langOf(lang) === "de" ? "de-CH" : "en-GB", { hour: "2-digit", minute: "2-digit" });
      box.appendChild(el(doc, "div", "hssTvCodeValue", b.code));
      box.appendChild(el(doc, "div", "hssTvCodeHint", tr(lang, "tvHint", { u: b.user || "", m: b.minutes || 10, t: until })));
      var left = isNaN(t.getTime()) ? (b.minutes || 10) * 60000 : t.getTime() - Date.now();
      (doc.defaultView || window).setTimeout(function () {
        box.textContent = "";
        box.appendChild(el(doc, "div", "hssTvCodeHint", tr(lang, "tvExpired")));
      }, Math.min(Math.max(0, left), 2147483647));
    } else {
      box.appendChild(el(doc, "div", "hssTvCodeHint", tr(lang, r && r.status === 429 ? "tvLimit" : "tvFailed")));
    }
    return box;
  }

  // The automatic lists stay hidden (the web has the Popular pages), the household's own lists (hide.user) show; on an own list's page its placeholders show too (like the TV).
  function hideTrending(doc, hide) {
    if (!hide) return 0;
    var own = {};
    [].concat(hide.user || []).forEach(function (i) { own[i] = true; });
    var onList = !!own[routeId(doc)];
    var ids = {};
    [].concat(hide.lib || [], [].concat(hide.sets || []).filter(function (i) { return !own[i]; }), onList ? [] : hide.items || []).forEach(function (i) { ids[i] = true; });
    var n = 0;
    var els = doc.querySelectorAll("[data-id]");
    for (var i = 0; i < els.length; i++) {
      var e = els[i];
      var want = !!ids[e.getAttribute("data-id")];
      if (want === e.classList.contains("hssTrendingHidden")) continue;
      if (want) { e.classList.add("hssTrendingHidden"); n++; } else e.classList.remove("hssTrendingHidden");
    }
    return n;
  }

  function routeId(doc) {
    var hash = String(((doc.defaultView || {}).location || {}).hash || "");
    var m = /^#\/details\?(?:.*&)?id=([^&]+)/.exec(hash);
    return m ? decodeURIComponent(m[1]) : null;
  }

  var CSS = [
    ".hssTopScroll { --hss-p: 7rem; display: flex; flex-wrap: nowrap; align-items: flex-start; overflow-x: auto; overflow-y: hidden; gap: 0.9em; padding: 0.6em 3.3% 1.6em max(3.3%, 1.2em); scroll-snap-type: x proximity; scrollbar-width: thin; }",
    ".hssTopCard { position: relative; flex: 0 0 auto; display: grid; grid-template-columns: auto var(--hss-p); align-items: end; color: inherit; text-decoration: none; scroll-snap-align: start; outline: none; }",
    ".hssTopRank { grid-column: 1; grid-row: 1; width: calc(var(--hss-p) * 0.75); margin-right: calc(var(--hss-p) * -0.25); text-align: right; white-space: nowrap; font: 900 calc(var(--hss-p) * 1.15)/0.8 'Arial Black', 'Helvetica Neue', Arial, sans-serif; letter-spacing: -0.06em; color: var(--hss-rank-bg, #101010); -webkit-text-stroke: 0.06em rgba(255, 255, 255, 0.78); paint-order: stroke fill; position: relative; z-index: 0; user-select: none; }",
    ".hssTopPoster { grid-column: 2; grid-row: 1; position: relative; z-index: 1; width: var(--hss-p); aspect-ratio: 2 / 3; border-radius: 0.35em; background: #22252c center / cover no-repeat; box-shadow: -0.4em 0 1em rgba(0, 0, 0, 0.55); overflow: hidden; transition: transform 0.15s; }",
    ".hssTopCard:hover .hssTopPoster, .hssTopCard:focus .hssTopPoster, .hssTopCard:focus-within .hssTopPoster { transform: scale(1.04); box-shadow: 0 0 0 0.15em #00a4dc, -0.4em 0 1em rgba(0, 0, 0, 0.55); }",
    ".hssTopDim .hssTopPoster { filter: saturate(0.55) brightness(0.62); }",
    ".hssTopDim:hover .hssTopPoster, .hssTopDim:focus-within .hssTopPoster { filter: saturate(0.8) brightness(0.85); }",
    ".hssTopNone .hssTopPoster, .hssTopNone:hover .hssTopPoster, .hssTopNone:focus-within .hssTopPoster { filter: none; }",
    ".hssTopNone .hssTopPoster::before { content: ''; position: absolute; inset: 0; background: inherit; filter: grayscale(1) brightness(0.45); }",
    ".hssTopBanner { position: absolute; left: 50%; top: 50%; width: 170%; transform: translate(-50%, -50%) rotate(-30deg); text-align: center; white-space: nowrap; box-sizing: border-box; padding: 0.4em 0; background: #d32f2f; color: #fff; font-weight: 800; font-size: calc(var(--hss-p) * 0.09); line-height: 1.2; letter-spacing: 0.02em; text-shadow: 0 1px 2px rgba(0, 0, 0, 0.5); box-shadow: 0 0.15em 0.5em rgba(0, 0, 0, 0.55); pointer-events: none; }",
    ".hssTopNone .hssTopPoster > * { z-index: 2; }",
    ".hssTopNone .hssTopRank { -webkit-text-stroke-color: rgba(255, 255, 255, 0.4); }",
    ".hssTopRank-2 { width: calc(var(--hss-p) * 0.85); margin-right: calc(var(--hss-p) * -0.05); font-size: calc(var(--hss-p) * 0.8); letter-spacing: -0.1em; }",
    ".hssTopBadge, .hssTopSeason { position: absolute; top: 0.45em; font-size: 0.72em; font-weight: 600; padding: 0.15em 0.5em; border-radius: 1em; background: rgba(0, 0, 0, 0.78); color: #fff; }",
    ".hssTopBadge { left: 0.45em; } .hssTopSeason { right: 0.45em; }",
    "button.hssTopPoster { display: block; margin: 0; padding: 0; border: 0; font: inherit; color: inherit; text-align: inherit; cursor: pointer; outline: none; }",
    ".hssTopNoPoster { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; text-align: center; padding: 0.5em; font-weight: 700; }",
    ".hssTopActions { grid-column: 2; grid-row: 2; display: flex; flex-wrap: wrap; gap: 0.35em; margin-top: 0.45em; width: var(--hss-p); }",
    ".hssTopBtn { flex: 1 1 auto; font: inherit; font-size: 0.78em; padding: 0.35em 0.4em; border-radius: 0.3em; border: 1px solid rgba(255, 255, 255, 0.25); background: rgba(255, 255, 255, 0.08); color: #fff; cursor: pointer; white-space: nowrap; }",
    ".hssTopBtn:hover, .hssTopBtn:focus { background: #00a4dc; border-color: #00a4dc; outline: none; }",
    ".hssTopCard .hssTopActions { container: hssAct / inline-size; }",
    ".hssBtnMain { display: block; font-weight: 700; white-space: normal; text-wrap: balance; }",
    ".hssBtnSub { display: none; font-size: 0.82em; font-weight: 400; opacity: 0.8; white-space: normal; }",
    ".hssDetailsActions .hssBtnSub { display: block; }",
    "@container hssAct (min-width: 150px) { .hssBtnSub { display: block; } }",
    ".hssTopBtn[disabled] { opacity: 0.4; cursor: default; background: none; }",
    ".hssTopState, .hssTopHint { font-size: 0.78em; opacity: 0.85; }",
    ".hssTopLogo { height: 1.6em; width: auto; margin-right: 0.5em; vertical-align: middle; border-radius: 0.25em; }",
    ".hssTopRow .sectionTitleContainer { display: flex; align-items: center; }",
    ".hssTopNoRank { grid-template-columns: 0 var(--hss-p); }",
    ".hssPopularTabs { display: flex; flex-wrap: wrap; gap: 0.5em; margin: 0.2em 0 0.8em; }",
    ".hssPopularTab { font: inherit; padding: 0.45em 1em; border-radius: 1.2em; border: 1px solid rgba(255, 255, 255, 0.25); background: rgba(255, 255, 255, 0.06); color: #fff; cursor: pointer; }",
    ".hssPopularTab[aria-selected=true] { background: #fff; color: #101010; border-color: #fff; font-weight: 700; }",
    ".hssPopularTab:hover, .hssPopularTab:focus { border-color: #00a4dc; outline: none; }",
    ".hssPopularLoading { margin: 1em 0; opacity: 0.75; }",
    // Below the header (its nav stays usable; a nav click changes the route and closes the page).
    ".hssPopularPage { position: fixed; top: 0; right: 0; bottom: 0; left: 0; z-index: 999; overflow-y: auto; background: #101010; padding: 4.6em 0 3em; }",
    ".layout-tv .hssPopularPage { padding-top: 6.5em; }",
    ".hssPopularHead { display: flex; align-items: center; justify-content: space-between; }",
    ".hssPopularHead h1 { margin: 0.3em 0; font-size: 1.8em; }",
    ".hssTvCodeBtn { margin-left: auto; margin-right: 0.6em; font: inherit; font-size: 0.85em; padding: 0.4em 0.8em; border-radius: 0.3em; border: 1px solid rgba(255, 255, 255, 0.25); background: rgba(255, 255, 255, 0.08); color: #fff; cursor: pointer; }",
    ".hssTvCodeBtn:hover, .hssTvCodeBtn:focus { background: #00a4dc; border-color: #00a4dc; outline: none; }",
    ".hssTvCode { margin: 0.4em 0 1em; }",
    ".hssTvCodeValue { font: 700 2em/1.2 monospace; letter-spacing: 0.15em; user-select: all; }",
    ".hssTvCodeHint { font-size: 0.85em; opacity: 0.85; }",
    ".hssPopularSource { margin-top: 2em; font-size: 0.8em; opacity: 0.55; }",
    ".hssTopBtn { min-width: 0; overflow: hidden; text-overflow: ellipsis; }",
    ".hssTopBtn-icon { flex: 1 1 0; font-size: 1.05em; padding: 0.3em 0; text-align: center; }",
    ".hssTopBtn-more { white-space: normal; }",
    ".hssTopLegend { margin-left: 1.2em; font-size: 0.9em; opacity: 0.7; }",
    "body.hssPopularOpen .MuiDrawer-paper .Mui-selected:not(.hssPopularNav) { background-color: transparent !important; }",
    "body.hssPopularOpen .MuiStack-root > .Mui-selected:not(.hssPopularNav) { background-color: transparent !important; }",
    "body.hssPopularOpen .navMenuOption-selected:not(.hssPopularNav) { background: transparent !important; color: inherit !important; }",
    ".hssTrendingHidden { display: none !important; }",
    ".hssTopBand { position: absolute; left: 0; right: 0; bottom: 0; height: calc(var(--hss-p) * 0.2133); box-sizing: border-box; border-top: calc(var(--hss-p) * 0.0133) solid #ffb703; background: rgba(8, 8, 12, 0.88); display: flex; align-items: center; gap: calc(var(--hss-p) * 0.03); padding: 0 calc(var(--hss-p) * 0.04); overflow: hidden; pointer-events: none; }",
    ".hssTopBandIcon { position: relative; flex: 0 0 auto; width: calc(var(--hss-p) * 0.115); height: calc(var(--hss-p) * 0.115); border-radius: 50%; background: #fff; }",
    ".hssTopBandIcon::after { content: ''; position: absolute; inset: 22%; background: #101014; clip-path: polygon(30% 0, 70% 0, 70% 50%, 100% 50%, 50% 100%, 0 50%, 30% 50%); }",
    ".hssTopBandText { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #fff; font: 700 calc(var(--hss-p) * 0.07)/1 'Liberation Sans Narrow', 'Arial Narrow', 'Roboto Condensed', sans-serif; font-stretch: condensed; letter-spacing: -0.01em; }",
    ".hssTopBandLong .hssTopBandText { font-size: calc(var(--hss-p) * 0.052); }",
    ".hssSeasons { position: fixed; top: 0; right: 0; bottom: 0; left: 0; z-index: 1350; display: flex; align-items: center; justify-content: center; background: rgba(0, 0, 0, 0.6); padding: 1em; box-sizing: border-box; }",
    ".hssSeasonsBox { display: flex; flex-direction: column; width: min(28em, 100%); max-height: 100%; overflow: hidden; box-sizing: border-box; padding: 1em 1.2em; border-radius: 0.5em; background: #202020; color: #fff; box-shadow: 0 0.4em 1.5em rgba(0, 0, 0, 0.7); }",
    ".hssSeasonsBox h2 { margin: 0 0 0.6em; font-size: 1.15em; }",
    ".hssSeasonList { flex: 1 1 auto; min-height: 0; overflow-y: auto; margin: 0 -0.3em; padding: 0 0.3em; }",
    ".hssSeasonsBox h2, .hssSeasonsHint, .hssSeasonsActions { flex: 0 0 auto; }",
    ".hssSeasonGroup { margin: 0.7em 0 0.2em; font-weight: 700; opacity: 0.85; }",
    ".hssSeasonRow { display: flex; align-items: center; gap: 0.6em; min-height: 2.2em; padding: 0 0.3em; border-radius: 0.3em; cursor: pointer; }",
    ".hssSeasonRow:focus-within { background: rgba(255, 255, 255, 0.1); }",
    ".hssSeasonRow input { width: 1.2em; height: 1.2em; margin: 0; flex: 0 0 auto; accent-color: #00a4dc; }",
    ".hssSeasonName { flex: 1 1 auto; }",
    ".hssSeasonState { flex: 0 0 auto; font-size: 0.85em; opacity: 0.8; }",
    ".hssSeasonsHint { margin: 0.8em 0 0.6em; font-size: 0.85em; opacity: 0.75; }",
    ".hssSeasonsActions { display: flex; flex-wrap: wrap; gap: 0.6em; }",
    ".hssSeasonsActions button { font: inherit; padding: 0.5em 1em; border-radius: 0.3em; border: 1px solid rgba(255, 255, 255, 0.25); background: rgba(255, 255, 255, 0.08); color: #fff; cursor: pointer; }",
    ".hssSeasonsGo { background: #00a4dc !important; border-color: #00a4dc !important; font-weight: 700 !important; }",
    ".hssSeasonsGo:disabled { opacity: 0.45; cursor: default; }"
  ].join("\n");

  function styles(doc) {
    if (doc.getElementById("hss-popular-style")) return;
    var s = doc.createElement("style");
    s.id = "hss-popular-style";
    s.textContent = CSS;
    (doc.head || doc.documentElement).appendChild(s);
  }

  var BACK_KEYS = { Escape: 1, Esc: 1, Backspace: 1, GoBack: 1, BrowserBack: 1 };
  var BACK_CODES = { 27: 1, 8: 1, 461: 1, 10009: 1 };
  var LIB_TTL_MS = 300000;
  var STATE_TTL_MS = 60000;
  var TAB_TTL_MS = 600000;

  function start(win) {
    var doc = win.document;
    var data = null;
    styles(doc);
    var lib = null, libAt = 0, libUser = null, libLoading = null;
    var states = null, statesAt = 0, statesLoading = null;
    var timer = null;
    var fitMemo = null;
    var hidden = null, hiddenUser = null, hiddenAt = 0, hiddenLoading = false;
    // "kind/tab" → {at, rows (expandTab) or false, loading}
    var tabs = {};

    function lang() { return doc.documentElement.lang || win.navigator.language || "en"; }
    function tv() { return doc.documentElement.classList.contains("layout-tv"); }

    function loadLib(api) {
      var uid = api.getCurrentUserId();
      if (lib && libUser === uid && Date.now() - libAt < LIB_TTL_MS) return Promise.resolve(lib);
      if (libLoading) return libLoading;
      libLoading = api.getJSON(api.getUrl("Users/" + uid + "/Items", { Recursive: true, IncludeItemTypes: "Movie,Series", Fields: "ProviderIds", EnableImages: false, EnableUserData: false }))
        .then(function (r) { lib = libraryMap((r && r.Items) || []); libAt = Date.now(); libUser = uid; libLoading = null; return lib; },
          function () { libLoading = null; return lib || {}; });
      return libLoading;
    }

    function loadStates(api, force) {
      if (!force && states && Date.now() - statesAt < STATE_TTL_MS) return Promise.resolve(states);
      if (statesLoading) return statesLoading;
      statesLoading = win.fetch(api.getUrl(API + "state"), { headers: { "X-Emby-Token": api.accessToken() } })
        .then(function (r) { return r.status === 200 ? r.json() : null; })
        .then(function (s) { states = s; statesAt = Date.now(); statesLoading = null; return s; }, function () { statesLoading = null; return states; });
      return statesLoading;
    }

    function tabRows(kind, tab) {
      var t = tabs[kind + "/" + tab];
      return t && t.rows !== undefined && Date.now() - t.at < TAB_TTL_MS ? t.rows : (t && t.rows === false ? false : null);
    }

    // A tab's rows from the backend (the user's token), once per TAB_TTL_MS; a failed load is false until the page is opened again.
    function loadTab(a, kind, tab) {
      var key = kind + "/" + tab;
      var t = tabs[key];
      if (t && (t.loading || (t.rows && Date.now() - t.at < TAB_TTL_MS))) return t.loading || Promise.resolve(t.rows);
      t = tabs[key] = { at: 0, rows: undefined };
      t.loading = win.fetch(a.getUrl(API + "tabs?kind=" + kind + "&tab=" + tab), { headers: { "X-Emby-Token": a.accessToken() } })
        .then(function (r) { return r.status === 200 ? r.json() : null; })
        .then(function (p) { return expandTab(p) || false; }, function () { return false; })
        .then(function (rows) { t.rows = rows; t.at = Date.now(); t.loading = null; return rows; });
      return t.loading;
    }

    // Another tab: repainted at once (its Top row while it loads), then with its rows; repaintPage leaves an unchanged page alone.
    function showTab(kind, tab) {
      var a = api();
      if (!a) return;
      var page = doc.querySelector(".hssPopularPage");
      if (page && page.getAttribute("data-hss-tab") !== tab) {
        page.setAttribute("data-hss-tab", tab);
        page.hssRows = undefined;
        repaintPage();
      }
      loadTab(a, kind, tab).then(repaintPage);
    }

    function api() {
      var a = win.ApiClient;
      return a && a.getCurrentUserId && a.getCurrentUserId() ? a : null;
    }

    // Hidden rows: painted at once from this browser's copy, refreshed from the server every LIB_TTL_MS.
    function currentHidden(a) {
      var uid = a.getCurrentUserId();
      if (hiddenUser !== uid) {
        hiddenUser = uid;
        hiddenAt = 0;
        hidden = null;
        try { var v = win.localStorage.getItem("hss-rows-hidden:" + uid); if (v !== null) hidden = parseHidden(v); } catch (e) {}
      }
      if (!hiddenLoading && Date.now() - hiddenAt > LIB_TTL_MS) {
        hiddenLoading = true;
        loadHidden(a).then(function (h) {
          hiddenLoading = false;
          hiddenAt = Date.now();
          if (hiddenUser === uid) setHidden(uid, h);
        });
      }
      return hidden || [];
    }

    function setHidden(uid, h) {
      var changed = (hidden || []).join(",") !== h.join(",");
      hidden = h;
      try { win.localStorage.setItem("hss-rows-hidden:" + uid, h.join(",")); } catch (e) {}
      if (changed && !timer) timer = win.setTimeout(tick, 0);
    }

    function updateExtra(a) {
      var mine = extraRows(data, currentHidden(a));
      var others = (win.HssExtraRows || []).filter(function (r) { return HOME.every(function (h) { return h.id !== r.id; }); });
      var next = others.concat(mine);
      if (JSON.stringify(next) !== JSON.stringify(win.HssExtraRows || [])) win.HssExtraRows = next;
    }

    function settings(a) {
      if (!doc.querySelector(".homeScreenSettingsContainer")) return;
      var uid = a.getCurrentUserId();
      homeSettings(doc, data, lang(), currentHidden(a), function (h) {
        setHidden(uid, h);
        updateExtra(a);
        saveHidden(a, h).then(null, function () { hiddenAt = 0; });
      });
    }

    function paintHome() {
      var a = api();
      if (!a) return;
      var containers = doc.querySelectorAll(".homeSectionsContainer");
      var live = [];
      // Jellyfin keeps visited pages in the DOM: only the home page on screen, so other pages trigger no work and no requests.
      for (var i = 0; i < containers.length; i++) if (!containers[i].closest(".hide") && containers[i].querySelector(".verticalSection[data-page]")) live.push(containers[i]);
      if (!live.length) return;
      loadLib(a).then(function (l) {
        live.forEach(function (c) { syncHome(c, data, l, lang(), states, currentHidden(a)); });
        return loadStates(a, false).then(function () { live.forEach(function (c) { if (c.isConnected) syncHome(c, data, l, lang(), states, currentHidden(a)); }); });
      });
    }

    function repaintPage() {
      var page = doc.querySelector(".hssPopularPage");
      if (!page || !lib || (page.hssStates === states && page.hssRows === tabRows(page.getAttribute("data-hss-kind"), page.getAttribute("data-hss-tab")))) return;
      var y = page.scrollTop;
      var sel = "a.hssTopCard, button";
      var at = Array.prototype.indexOf.call(page.querySelectorAll(sel), doc.activeElement);
      var onTab = doc.activeElement && doc.activeElement.closest && doc.activeElement.closest(".hssPopularTab");
      var kind = page.getAttribute("data-hss-kind"), tab = page.getAttribute("data-hss-tab");
      var next = buildPage(doc, data, lib, lang(), tv(), states, kind, tab, tabRows(kind, tab));
      next.hssStates = states;
      next.hssRows = tabRows(kind, tab);
      var box = page.querySelector(".hssTvCode");
      if (box) next.querySelector(".hssPopularHead").after(box);
      var known = prefit(next, fitMemo, win.innerWidth);
      page.replaceWith(next);
      if (!known) fitMemo = { width: win.innerWidth, p: fitAll(next) };
      next.scrollTop = y;
      next.hssFrom = page.hssFrom;
      var again = next.querySelectorAll(sel);
      if (onTab) next.querySelector('.hssPopularTab[data-hss-tab="' + onTab.getAttribute("data-hss-tab") + '"]').focus();
      else if (at >= 0 && again[at]) again[at].focus();
      else if (tv() && next.querySelector("a.hssTopCard, .hssTopOpen, .hssTopBtn")) next.querySelector("a.hssTopCard, .hssTopOpen, .hssTopBtn").focus();
    }

    // A double tap or a close while the library loads: only the latest open still attaches a page.
    var opening = 0;

    function openPage(from) {
      var a = api();
      if (!a) return;
      closePage(false);
      var kind = from.getAttribute("data-hss-kind");
      var mine = ++opening;
      loadLib(a).then(function (l) {
        if (mine !== opening) return;
        var page = buildPage(doc, data, l, lang(), tv(), states, kind, TABS[0], tabRows(kind, TABS[0]));
        page.hssStates = states;
        page.hssRows = tabRows(kind, TABS[0]);
        page.hssFrom = from;
        openedAt = win.location.href;
        var known = prefit(page, fitMemo, win.innerWidth);
        doc.body.appendChild(page);
        if (!known) fitMemo = { width: win.innerWidth, p: fitAll(page) };
        markNav(doc, kind);
        if (tv()) { var f = page.querySelector("a.hssTopCard, .hssTopOpen, .hssTopBtn"); if (f) f.focus(); }
        loadStates(a, false).then(repaintPage);
        showTab(kind, TABS[0]);
      });
    }

    function closePage(refocus) {
      opening++;
      var page = doc.querySelector(".hssPopularPage");
      if (!page) return false;
      page.remove();
      markNav(doc, null);
      if (refocus && page.hssFrom && page.hssFrom.isConnected) page.hssFrom.focus();
      return true;
    }

    // Details overlay (details.js) on top of the page or home: the same request buttons, full labels.
    function openDetails(btn) {
      var it = btn.hssItem;
      var d = win.HssDetails;
      if (!it || !d) return;
      var l = lang();
      d.open({
        id: it.d || null, key: btn.getAttribute("data-hss-key"), from: btn,
        fallback: { title: titleOf(it, l), year: it.y, poster: posterUrl(it, l) },
        line: it.k === "tv" && it.s ? tr(l, "seasonLong", { n: it.s }) : null,
        actions: function (doc) { return actionsFor(doc, it, lang(), false, states, true); }
      });
    }

    function detailsOpen() {
      return !!(win.HssDetails && win.HssDetails.isOpen && win.HssDetails.isOpen());
    }

    function showTvCode(btn) {
      var a = api();
      if (!a || btn.disabled) return;
      btn.disabled = true;
      tvCode(win, a).then(null, function () { return { status: 0, body: {} }; }).then(function (r) {
        btn.disabled = false;
        var page = doc.querySelector(".hssPopularPage");
        if (!page) return;
        var box = tvCodeBox(doc, lang(), r);
        var old = page.querySelector(".hssTvCode");
        if (old) old.replaceWith(box);
        else page.querySelector(".hssPopularHead").after(box);
      });
    }

    function closePicker(refocus) {
      var p = doc.querySelector(".hssSeasons");
      if (!p) return false;
      p.remove();
      if (refocus && p.hssFrom && p.hssFrom.isConnected) p.hssFrom.focus();
      return true;
    }

    function openPicker(btn) {
      closePicker(false);
      var p = seasonPicker(doc, btn.hssItem, btn.getAttribute("data-hss-mode"), lang(), states);
      p.hssFrom = btn;
      doc.body.appendChild(p);
      var first = p.querySelector("input:not([disabled]), button");
      if (first) first.focus();
    }

    // One request per picked season or part, one after the other (each one counts on its own).
    function submitPicker(p, go) {
      var a = api();
      var gos = [].slice.call(p.querySelectorAll(".hssSeasonsGo"));
      if (!a || go.disabled) return;
      gos.forEach(function (b) { b.disabled = true; });
      var x = p.getAttribute("data-hss-x"), mode = go.getAttribute("data-hss-mode");
      var failed = 0;
      pickedSeasons(p).reduce(function (chain, extra) {
        return chain.then(function () {
          return request(win, a, x, mode, extra).then(function (r) {
            if (r.status !== 200 && r.status !== 409 && r.status !== 429) failed++;
          }, function () { failed++; });
        });
      }, Promise.resolve()).then(function () {
        return loadStates(a, true);
      }).then(function () {
        if (failed) {
          gos.forEach(function (b) { b.disabled = false; });
          p.querySelector(".hssSeasonsHint").textContent = tr(lang(), "failed");
        } else {
          closePicker(true);
        }
        repaintPage();
        paintHome();
        if (win.HssDetails) win.HssDetails.refresh();
      });
    }

    function press(btn) {
      var a = api();
      if (!a || btn.disabled) return;
      if (btn.hasAttribute("data-hss-pick") && btn.hssItem) {
        openPicker(btn);
        return;
      }
      var row = btn.closest(".hssTopActions");
      var buttons = row.querySelectorAll("button");
      for (var i = 0; i < buttons.length; i++) buttons[i].disabled = true;
      request(win, a, btn.getAttribute("data-hss-x"), btn.getAttribute("data-hss-mode")).then(function (r) {
        if (r.status !== 200 && r.status !== 409 && r.status !== 429) throw new Error(String(r.status));
        return loadStates(a, true);
      }).then(function () { repaintPage(); paintHome(); if (win.HssDetails) win.HssDetails.refresh(); }, function () {
        for (var i = 0; i < buttons.length; i++) buttons[i].disabled = false;
        var hint = row.querySelector(".hssTopHint") || row.appendChild(el(doc, "div", "hssTopHint"));
        hint.textContent = tr(lang(), "failed");
      });
    }

    doc.addEventListener("click", function (e) {
      var t = e.target && e.target.closest ? e.target : null;
      if (!t) return;
      // Play on TV (details.js) handles its own clicks; this listener runs first (injector order).
      if (t.closest("[data-hss-play], .hssPlayMenu")) return;
      var picker = t.closest(".hssSeasons");
      if (picker) {
        if (t.closest(".hssSeasonsGo")) submitPicker(picker, t.closest(".hssSeasonsGo"));
        else if (t.closest(".hssSeasonsCancel") || t === picker) closePicker(true);
        else return;
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      var nav = t.closest(".hssPopularNav");
      if (nav) {
        e.preventDefault();
        e.stopPropagation();
        var drawer = doc.querySelector(".mainDrawer");
        if (drawer && nav.closest(".mainDrawer") && win.Emby && win.Emby.Page) { try { win.Emby.Page.closeDrawer && win.Emby.Page.closeDrawer(); } catch (err) {} }
        var backdrop = nav.closest(".MuiDrawer-root") && nav.closest(".MuiDrawer-root").querySelector(".MuiBackdrop-root");
        if (backdrop) backdrop.click();
        openPage(nav);
        return;
      }
      var tabBtn = t.closest(".hssPopularTab");
      if (tabBtn) {
        e.preventDefault();
        e.stopPropagation();
        var pg = tabBtn.closest(".hssPopularPage");
        if (pg && pg.getAttribute("data-hss-tab") !== tabBtn.getAttribute("data-hss-tab")) showTab(pg.getAttribute("data-hss-kind"), tabBtn.getAttribute("data-hss-tab"));
        return;
      }
      var tvb = t.closest(".hssTvCodeBtn");
      if (tvb) {
        e.preventDefault();
        e.stopPropagation();
        showTvCode(tvb);
        return;
      }
      var btn = t.closest(".hssTopBtn");
      if (btn) {
        e.preventDefault();
        e.stopPropagation();
        press(btn);
        return;
      }
      var opener = t.closest(".hssTopOpen");
      if (opener) {
        e.preventDefault();
        e.stopPropagation();
        openDetails(opener);
        return;
      }
      if (t.closest(".hssDetails")) return;
      if (t.closest(".hssPopularClose")) closePage(true);
      else if (t.closest(".hssPopularPage a.hssTopCard")) win.setTimeout(function () { closePage(false); }, 0);
      // The logo leads to the route that is already open (#/ redirects to #/home): no route change to close on.
      else if (!t.closest(".hssPopularPage") && t.closest("a[href], .headerHomeButton, .headerBackButton, .emby-tab-button")) closePage(false);
    }, true);
    // The season choice is the top layer: back closes only it (before the overlay's and the page's own handlers).
    win.addEventListener("keydown", function (e) {
      if (!doc.querySelector(".hssSeasons") || (!BACK_KEYS[e.key] && !BACK_CODES[e.keyCode])) return;
      if (e.key === "Backspace" && e.target && /^(TEXTAREA)$/.test(e.target.tagName)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      closePicker(true);
    }, true);
    win.addEventListener("keydown", function (e) {
      if (!doc.querySelector(".hssPopularPage") || detailsOpen() || doc.querySelector(".hssPlayMenu")) return;
      if (!BACK_KEYS[e.key] && !BACK_CODES[e.keyCode]) return;
      if (e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      closePage(true);
    }, true);
    win.addEventListener("hashchange", function () { closePicker(false); closePage(false); });
    var resizing = null;
    win.addEventListener("resize", function () {
      if (resizing) win.clearTimeout(resizing);
      resizing = win.setTimeout(function () { resizing = null; fitAll(doc); }, 200);
    });

    // The data entry may load after this script: picked up on the next change.
    function register() {
      if (data || !win.HssPopular) return !!data;
      data = win.HssPopular;
      var a = api();
      win.HssExtraRows = (win.HssExtraRows || []).filter(function (r) { return HOME.every(function (h) { return h.id !== r.id; }); }).concat(extraRows(data, a ? currentHidden(a) : []));
      return true;
    }

    // Jellyfin's router changes the hash with pushState (no hashchange event): a route change seen here closes the page.
    var openedAt = null;

    function tick() {
      timer = null;
      hideTrending(doc, win.HssTrendingHide);
      if (openedAt && openedAt !== win.location.href) { openedAt = null; closePage(false); }
      if (!register()) return;
      var a = api();
      if (a) updateExtra(a);
      observer.disconnect();
      try {
        var open = doc.querySelector(".hssPopularPage");
        navLinks(doc, lang(), open && open.getAttribute("data-hss-kind"));
        if (a) settings(a);
      } finally {
        watch();
      }
      paintHome();
    }

    function watch() {
      observer.observe(doc.body, { childList: true, subtree: true });
    }

    var observer = new win.MutationObserver(function () {
      if (!timer) timer = win.setTimeout(tick, 300);
    });
    watch();
    tick();
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { CSS: CSS, expandTab: expandTab, hideTrending: hideTrending, actionsFor: actionsFor, seasonPicker: seasonPicker, pickedSeasons: pickedSeasons, detailKey: detailKey, fitPoster: fitPoster, fitAll: fitAll, libraryMap: libraryMap, visible: visible, card: card, fillRow: fillRow, rowKey: rowKey, prefit: prefit, posterUrl: posterUrl, syncHome: syncHome, extraRows: extraRows, homeSettings: homeSettings, loadHidden: loadHidden, saveHidden: saveHidden, navLinks: navLinks, buildPage: buildPage, request: request, tvCode: tvCode, start: start };
  } else if (window.MutationObserver && document.body) {
    start(window);
  } else if (window.MutationObserver) {
    document.addEventListener("DOMContentLoaded", function () { start(window); });
  }
})();
