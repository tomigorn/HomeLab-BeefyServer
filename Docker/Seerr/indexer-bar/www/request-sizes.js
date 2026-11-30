// Request sizes (README "Request sizes"): a "Size" row after Status in a title page's facts panel, a "Size" line under Profile on every Requests row (bytes on disk from request-state.json "sizes", by Seerr request id, with GB/h and Remux / very big warnings), the episode count beside a series' season badges, and our own "Largest / Smallest first" control beside Seerr's sort. While it is on, Seerr's own list call gets hg_size=<mode>, which seerr-proxy answers from the download-now backend: every request sorted by size, one page in Seerr's format (Seerr's page size untouched); rows are also ordered with CSS order only (no DOM moves). Missing or unmatched data = Seerr unchanged.
(function () {
  "use strict";
  var DATA_URL = "/_indexer-bar/request-state.json";
  var LIST = /^(https?:\/\/[^/]+)?\/api\/v1\/request\?(.*&)?take=/;
  var MEDIA = /^\/(movie|tv)\/(\d+)/;
  var REQUEST_PAGE = /\/requests\/?$/;
  var TITLE_PAGE = /^\/(movie|tv)\/(\d+)\/?$/;
  var TITLE_API = /^(https?:\/\/[^/]+)?\/api\/v1\/(movie|tv)\/(\d+)(\?.*)?$/;
  var STATUS = /^(Status)$/;
  var TTL = 2 * 60 * 1000;
  var KEEP_LISTS = 12;
  var MODE_KEY = "hg-size-sort";
  var PREV_KEY = "hg-size-sort-page-size";
  var SEERR_KEY = "hg-size-sort-seerr";
  var ALL_ROWS = "100";
  var TEXT = {
    en: { size: "Size", season: "Season", specials: "Specials", of: "{a} of {b} episodes", episodes: ["{a} episode", "{a} episodes"], avg: "⌀ {a}/ep", remux: "⚠️ Remux", big: "⚠️ very big", remuxHint: "The untouched disc copy, far bigger than a normal release", bigTitle: "⚠️ Very big", bigHint: "Over {a} GB per hour of running time", here: "This one:", queued: "in queue", problem: "problem", off: "Off", modes: { desc: "Largest total", asc: "Smallest total", "file-desc": "Largest per file", "file-asc": "Smallest per file", "hour-desc": "Largest per hour", "hour-asc": "Smallest per hour" }, aria: "Sort by size", locale: "en-GB" },
    de: { size: "Grösse", season: "Staffel", specials: "Specials", of: "{a} von {b} Episoden", episodes: ["{a} Episode", "{a} Episoden"], avg: "⌀ {a}/Ep.", remux: "⚠️ Remux", big: "⚠️ sehr gross", remuxHint: "Unveränderte Kopie der Disc, viel grösser als ein normales Release", bigTitle: "⚠️ Sehr gross", bigHint: "Über {a} GB pro Stunde Laufzeit", here: "Hier:", queued: "in der Warteschlange", problem: "Problem", off: "Aus", modes: { desc: "Grösste gesamt", asc: "Kleinste gesamt", "file-desc": "Grösste pro Datei", "file-asc": "Kleinste pro Datei", "hour-desc": "Grösste pro Stunde", "hour-asc": "Kleinste pro Stunde" }, aria: "Nach Grösse sortieren", locale: "de-CH" },
  };
  // GB per hour of running time above which a file is "very big" (owner's limits)
  var BIG = { movie: 30, episode: 20 };
  var state = { sizes: null, at: 0, loading: null, lists: [], mode: "", fetched: {}, media: null, queue: null, requested: {}, kicking: false, kicked: false };

  function store(key, value) {
    try {
      if (value) window.localStorage.setItem(key, value); else window.localStorage.removeItem(key);
    } catch (e) { /* no storage: per page only */ }
  }

  function stored(key) {
    try { return window.localStorage.getItem(key) || ""; } catch (e) { return ""; }
  }

  function fill(t, a, b) { return t.replace("{a}", a).replace("{b}", b); }

  function bytes(n, l) {
    var unit = n >= 1e12 ? ["TB", 1e12, 2] : n >= 1e9 ? ["GB", 1e9, 1] : ["MB", 1e6, 0];
    var v = n / unit[1];
    try { return v.toLocaleString(TEXT[l].locale, { minimumFractionDigits: unit[2], maximumFractionDigits: unit[2] }) + " " + unit[0]; } catch (e) { return v.toFixed(unit[2]) + " " + unit[0]; }
  }

  function series(entry) { return entry.of > 0 || entry.files > 0; }

  // bytes per hour of running time (a series: its episode files), null without a runtime
  function perHour(entry) {
    if (!entry || !(entry.size > 0) || !(entry.runtime > 0)) return null;
    return entry.size / ((series(entry) ? entry.files || 0 : 1) * entry.runtime / 60) || null;
  }

  function rate(entry, l) {
    var r = perHour(entry);
    return r === null || !isFinite(r) ? "" : " · " + bytes(r, l) + "/h";
  }

  function warnings(entry) {
    if (!entry || typeof entry !== "object" || !(entry.size > 0)) return [];
    var r = perHour(entry), out = entry.remux ? ["remux"] : [];
    if (r !== null && isFinite(r) && r > (series(entry) ? BIG.episode : BIG.movie) * 1e9) out.push("big");
    return out;
  }

  // the warning pills at the end of el (Size line or title page value)
  function pills(doc, el, entry, l) {
    var kinds = warnings(entry), key = kinds.join() + "|" + l;
    if (el.__hgWarn === key) return;
    el.__hgWarn = key;
    var old = el.querySelectorAll(":scope > [data-hg-size-warn]");
    for (var i = 0; i < old.length; i++) el.removeChild(old[i]);
    kinds.forEach(function (k) {
      var p = doc.createElement("span");
      p.className = "hg-size-warn";
      p.setAttribute("data-hg-size-warn", k);
      p.textContent = k === "remux" ? TEXT[l].remux : TEXT[l].big;
      p.setAttribute("tabindex", "0");
      var r = perHour(entry);
      tip(p, k === "remux" ? { title: TEXT[l].remux, rows: [TEXT[l].remuxHint] } : { title: TEXT[l].bigTitle, rows: [fill(TEXT[l].bigHint, series(entry) ? BIG.episode : BIG.movie, ""), [TEXT[l].here, bytes(r, l) + "/h"]] });
      el.appendChild(p);
    });
  }

  function tip(el, content, opts) {
    if (window.hgTip) window.hgTip.set(el, content, opts);
  }

  function sizeText(entry, l, problem) {
    if (!entry || typeof entry !== "object") return "—";
    if (entry.size > 0) return bytes(entry.size, l) + (entry.of > entry.files ? " · " + fill(TEXT[l].of, entry.files, entry.of) : "") + (entry.files > 0 ? " · " + fill(TEXT[l].avg, bytes(entry.size / entry.files, l)) : "") + rate(entry, l);
    if (entry.queued > 0) return "≈ " + bytes(entry.queued, l) + " · " + (problem ? TEXT[l].problem : TEXT[l].queued);
    return "—";
  }

  function hasProblem(key) {
    var q = key && state.queue && Object.prototype.hasOwnProperty.call(state.queue, key) ? state.queue[key] : null;
    return !!q && q.state === "problem";
  }

  var MODES = ["desc", "asc", "file-desc", "file-asc", "hour-desc", "hour-asc"];

  // total: bytes on disk (else queued); file: per file (a film is one file); hour: per hour of running time
  function sortValue(entry, mode) {
    if (!entry || typeof entry !== "object") return null;
    var metric = (mode || "").split("-")[0];
    if (metric !== "file" && metric !== "hour") return entry.size > 0 ? entry.size : entry.queued > 0 ? entry.queued : null;
    if (!(entry.size > 0)) return null;
    var files = entry.files > 0 ? entry.files : entry.of === undefined ? 1 : 0;
    if (!files) return null;
    if (metric === "file") return entry.size / files;
    return entry.runtime > 0 ? entry.size / (files * entry.runtime) : null;
  }

  // indexes of rows in display order; titles without a size last, Seerr's order among equals
  function ranking(values, mode) {
    var idx = values.map(function (v, i) { return i; });
    if (MODES.indexOf(mode) < 0) return idx;
    var desc = /desc$/.test(mode);
    return idx.sort(function (a, b) {
      var x = values[a], y = values[b];
      if (x === null || y === null) return x === null && y === null ? a - b : x === null ? 1 : -1;
      return x === y ? a - b : desc ? y - x : x - y;
    });
  }

  function lang(doc) {
    try { if (window.hgNightLabel && window.hgNightLabel.lang) return window.hgNightLabel.lang() === "de" ? "de" : "en"; } catch (e) { /* own probe */ }
    var tv = doc.querySelector('a[href="/discover/tv"]');
    return tv && /\bSerien\b/.test(tv.textContent) ? "de" : "en";
  }

  function remember(url, json) {
    if (!json || !Array.isArray(json.results)) return;
    var rows = json.results.map(function (r) {
      var media = (r && r.media) || {};
      return { id: r && r.id != null ? String(r.id) : null, key: r && r.type && media.tmdbId ? r.type + "/" + media.tmdbId : null };
    });
    var total = json.pageInfo && typeof json.pageInfo.results === "number" ? json.pageInfo.results : rows.length;
    state.lists = state.lists.filter(function (x) { return x.url !== url; });
    state.lists.unshift({ url: url, rows: rows, total: total });
    if (state.lists.length > KEEP_LISTS) state.lists.length = KEEP_LISTS;
  }

  function getJSON(url) {
    return new Promise(function (resolve, reject) {
      var x = new XMLHttpRequest();
      x.__hgSkip = true;
      x.open("GET", url);
      x.withCredentials = true;
      x.onload = function () {
        try { x.status === 200 ? resolve(JSON.parse(x.responseText)) : reject(new Error(String(x.status))); } catch (e) { reject(e); }
      };
      x.onerror = function () { reject(new Error("network")); };
      x.send();
    });
  }

  function load(force) {
    if (state.loading || (!force && state.at && Date.now() - state.at < TTL)) return state.loading;
    state.loading = getJSON(DATA_URL).then(function (d) {
      var obj = function (v) { return v && typeof v === "object" && !Array.isArray(v) ? v : null; };
      state.sizes = obj(d && d.sizes);
      state.media = obj(d && d.media);
      state.queue = obj(d && d.queue);
    }, function () { state.sizes = null; state.media = null; state.queue = null; }).then(function () {
      state.at = Date.now();
      state.loading = null;
      run();
    });
    return state.loading;
  }

  // the list call Seerr made before this script hooked XHR: read it again once
  function refetch() {
    var perf = window.performance, entries = perf && perf.getEntriesByType ? perf.getEntriesByType("resource") : [];
    for (var i = entries.length - 1; i >= 0; i--) {
      var url = entries[i].name;
      if (!LIST.test(url) || state.fetched[url]) continue;
      state.fetched[url] = true;
      getJSON(url).then(function (d) { remember(url, d); run(); }, function () { /* Seerr unchanged */ });
      return;
    }
  }

  function findList(doc) {
    var sort = doc.getElementById("sort");
    if (!sort || !doc.getElementById("mediaType") || !doc.getElementById("pageSize")) return null;
    var header = sort.closest("div.mb-4"), box = header && header.parentElement;
    if (!box || !sort.parentElement || !sort.parentElement.parentElement) return null;
    var rows = [];
    for (var c = box.firstElementChild; c; c = c.nextElementSibling) if (c.classList.contains("py-2") && c.firstElementChild) rows.push(c);
    return { sort: sort, group: sort.parentElement, controls: sort.parentElement.parentElement, box: box, rows: rows, pageSize: doc.getElementById("pageSize") };
  }

  function rowKey(row) {
    var links = row.querySelectorAll("a[href]");
    for (var i = 0; i < links.length; i++) {
      var m = MEDIA.exec(links[i].getAttribute("href") || "");
      if (m) return m[1] + "/" + m[2];
    }
    return null;
  }

  // the captured list Seerr is showing: same length, every loaded row's title in the same place; nothing loaded yet = the newest list of that length
  function match(rows) {
    if (!rows.length) return null;
    var keys = rows.map(rowKey), none = keys.every(function (k) { return k === null; });
    for (var i = 0; i < state.lists.length; i++) {
      var list = state.lists[i];
      if (list.rows.length !== rows.length) continue;
      if (none) return list;
      if (keys.every(function (k, n) { return k === null || k === list.rows[n].key; })) return list;
    }
    return null;
  }

  function sizeLine(doc, row, entry, text, l) {
    var line = row.querySelector("[data-hg-size]");
    var fields = row.querySelectorAll(".card-field:not([data-hg-size])");
    var last = fields.length ? fields[fields.length - 1] : null;
    if (!last) return;
    var col = last.parentElement;
    if (!line) {
      line = doc.createElement("div");
      line.className = "card-field";
      line.setAttribute("data-hg-size", "");
      var name = doc.createElement("span"), value = doc.createElement("span");
      name.className = "card-field-name";
      value.className = "flex truncate text-sm text-gray-300";
      line.appendChild(name);
      line.appendChild(value);
    }
    var value = line.children[1];
    if (line.firstChild.textContent !== TEXT[l].size) line.firstChild.textContent = TEXT[l].size;
    if (value.textContent !== text) value.textContent = text;
    pills(doc, line, entry, l);
    if (line.parentElement !== col || line.nextElementSibling) col.appendChild(line);
    ellipsis(value);
  }

  // the full text in the hint box, only while it is cut off
  function ellipsis(value) {
    if (value.hasAttribute("data-hg-ellipsis")) return;
    value.setAttribute("data-hg-ellipsis", "");
    tip(value, function () { return value.scrollWidth > value.clientWidth ? value.textContent : ""; });
  }

  // the facts column (Status ... Size) of a row: room before the buttons, text-only values cut with an ellipsis and the full text as tooltip
  function factsColumn(row) {
    var fields = row.querySelectorAll(".card-field:not([data-hg-size])");
    var col = fields.length ? fields[fields.length - 1].parentElement : null;
    if (!col) return;
    if (!col.hasAttribute("data-hg-facts")) col.setAttribute("data-hg-facts", "");
    // no buttons (normal users): hide the empty buttons column, the facts get its width
    var actions = col.parentElement && col.parentElement.nextElementSibling;
    var empty = !!actions && !actions.firstElementChild;
    if (actions && empty !== actions.hasAttribute("data-hg-actions-empty")) {
      if (empty) actions.setAttribute("data-hg-actions-empty", ""); else actions.removeAttribute("data-hg-actions-empty");
    }
    var own = col.querySelectorAll(":scope > .card-field > span.truncate:nth-child(2)");
    for (var i = 0; i < own.length; i++) if (!own[i].firstElementChild) ellipsis(own[i]);
  }

  function setHint(el, rows) {
    var key = JSON.stringify(rows);
    if (el.__hgHintKey === key) return;
    el.__hgHintKey = key;
    if (rows.length) el.setAttribute("tabindex", "0"); else el.removeAttribute("tabindex");
    tip(el, rows.length ? { rows: rows } : null);
  }

  function seasonName(n, l) { return n === "0" ? TEXT[l].specials : TEXT[l].season + " " + n; }

  function episodeCount(n, l) { return fill(TEXT[l].episodes[Number(n) === 1 ? 0 : 1], n, ""); }

  // "· 36 episodes" after a series row's season badges, per season on hover / tap
  function episodesBadge(doc, row, entry, l) {
    var badges = row.querySelector(".card-field > .hide-scrollbar"), field = badges && badges.parentElement;
    var el = row.querySelector("[data-hg-episodes]");
    if (!field || !entry || !(entry.of > 0)) { if (el) el.parentNode.removeChild(el); return; }
    if (!el) {
      el = doc.createElement("span");
      el.setAttribute("data-hg-episodes", "");
    }
    var text = "· " + episodeCount(entry.of, l);
    if (el.textContent !== text) el.textContent = text;
    if (el.parentElement !== field || el.nextElementSibling) field.appendChild(el);
    var eps = entry.episodes && typeof entry.episodes === "object" ? entry.episodes : {};
    setHint(el, Object.keys(eps).sort(function (a, b) { return a - b; }).map(function (n) { return [seasonName(n, l) + ":", episodeCount(eps[n], l)]; }));
  }

  // one more line: every row of the list (placeholders too) one line taller on wide screens, so nothing jumps when a row loads
  function tall(row) {
    var card = row.firstElementChild;
    if (card && !card.hasAttribute("data-hg-size-tall")) card.setAttribute("data-hg-size-tall", "");
  }

  function dropLines(rows) {
    rows.forEach(function (row) {
      var line = row.querySelector("[data-hg-size]");
      if (line) line.parentNode.removeChild(line);
      var card = row.firstElementChild;
      if (card) card.removeAttribute("data-hg-size-tall");
    });
  }

  function unsort(list) {
    if (list.box.hasAttribute("data-hg-size-sorted")) list.box.removeAttribute("data-hg-size-sorted");
    var marked = list.box.querySelectorAll(":scope > [data-hg-size-row]");
    for (var i = 0; i < marked.length; i++) {
      marked[i].removeAttribute("data-hg-size-row");
      marked[i].style.removeProperty("order");
    }
    if (list.group.hasAttribute("data-hg-size-overridden")) list.group.removeAttribute("data-hg-size-overridden");
  }

  function sortRows(list, values) {
    var order = ranking(values, state.mode);
    if (list.box.getAttribute("data-hg-size-sorted") !== state.mode) list.box.setAttribute("data-hg-size-sorted", state.mode);
    if (!list.group.hasAttribute("data-hg-size-overridden")) list.group.setAttribute("data-hg-size-overridden", "");
    order.forEach(function (rowIndex, place) {
      var row = list.rows[rowIndex];
      if (!row.hasAttribute("data-hg-size-row")) row.setAttribute("data-hg-size-row", "");
      if (row.style.order !== String(place + 1)) row.style.order = String(place + 1);
    });
  }

  function setSelect(sel, value) {
    sel.value = value;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // an older version showed 100 rows per page while sorting: that page size goes back once
  function restorePageSize(doc) {
    var prev = stored(PREV_KEY), sel = doc.getElementById("pageSize");
    if (!prev || !sel) return;
    store(PREV_KEY, "");
    if (sel.value === ALL_ROWS && prev !== ALL_ROWS) setSelect(sel, prev);
  }

  function seerrDir() {
    try { return JSON.parse(stored("rl-filter-settings") || "{}").currentSortDirection || ""; } catch (e) { return ""; }
  }

  // Seerr loads its list again only when one of its own controls changes: its sort (on), its direction (another order), both back (off)
  function kick(doc, from, to) {
    var sort = doc.getElementById("sort"), dir = sort && sort.parentElement && sort.parentElement.querySelector("button");
    if (!sort) return;
    state.kicking = true;
    try {
      if (!from && to) {
        if (!stored(SEERR_KEY)) store(SEERR_KEY, JSON.stringify({ sort: sort.value, dir: seerrDir() }));
        setSelect(sort, sort.value === "added" ? "modified" : "added");
      } else if (to) {
        if (dir) dir.click();
      } else {
        var saved = {};
        try { saved = JSON.parse(stored(SEERR_KEY) || "{}"); } catch (e) { saved = {}; }
        store(SEERR_KEY, "");
        // direction first: after a sort change Seerr shows its spinner until the new list is in, without the button
        var turn = !!(saved.dir && dir && seerrDir() && seerrDir() !== saved.dir), resort = !!(saved.sort && sort.value !== saved.sort);
        if (turn) dir.click();
        if (resort) setSelect(sort, saved.sort);
        if (!turn && !resort) setSelect(sort, sort.value === "added" ? "modified" : "added");
      }
    } finally { state.kicking = false; }
  }

  function setMode(doc, mode, byUser) {
    if (mode === state.mode) return;
    var from = state.mode;
    state.mode = mode;
    store(MODE_KEY, mode);
    if (byUser) { state.kicked = true; kick(doc, from, mode); }
    else if (!mode) store(SEERR_KEY, "");
    run();
  }

  function control(doc, list, l) {
    var box = list.controls.querySelector(":scope > [data-hg-size-sort]");
    if (!box) {
      box = doc.createElement("div");
      box.className = "mb-2 flex flex-grow sm:mb-0 lg:flex-grow-0";
      box.setAttribute("data-hg-size-sort", "");
      var icon = doc.createElement("span");
      icon.className = "inline-flex cursor-default items-center rounded-l-md border border-r-0 border-gray-500 bg-gray-800 px-3 text-sm font-semibold text-gray-100";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "GB";
      var sel = doc.createElement("select");
      sel.className = "rounded-r-only";
      [""].concat(MODES).forEach(function (v) {
        var o = doc.createElement("option");
        o.value = v;
        sel.appendChild(o);
      });
      sel.addEventListener("change", function () { setMode(doc, sel.value, true); });
      box.appendChild(icon);
      box.appendChild(sel);
    }
    if (box.previousElementSibling !== list.group) list.group.after(box);
    if (!list.controls.hasAttribute("data-hg-size-controls")) list.controls.setAttribute("data-hg-size-controls", "");
    var select = box.querySelector("select"), names = [TEXT[l].off].concat(MODES.map(function (m) { return TEXT[l].modes[m]; }));
    for (var i = 0; i < select.options.length; i++) if (select.options[i].textContent !== names[i]) select.options[i].textContent = names[i];
    if (select.getAttribute("aria-label") !== TEXT[l].aria) select.setAttribute("aria-label", TEXT[l].aria);
    if (select.value !== state.mode) select.value = state.mode;
    return select;
  }

  function apply(doc) {
    var list = findList(doc);
    if (!list) return;
    var l = lang(doc);
    control(doc, list, l);
    if (!state.at && !state.loading) load(false);
    list.rows.forEach(factsColumn);
    var current = match(list.rows);
    if (!current && list.rows.length) refetch();
    if (current && state.mode && !state.kicked && !/[?&]hg_size=/.test(current.url)) { state.kicked = true; kick(doc, state.mode, state.mode); }
    if (!current || !state.sizes) {
      unsort(list);
      if (!state.sizes) dropLines(list.rows);
      list.rows.forEach(function (row) { episodesBadge(doc, row, null, l); });
      return;
    }
    var values = list.rows.map(function (row, i) {
      var entry = state.sizes[current.rows[i].id];
      tall(row);
      sizeLine(doc, row, entry, sizeText(entry, l, hasProblem(current.rows[i].key)), l);
      episodesBadge(doc, row, entry, l);
      return sortValue(entry, state.mode);
    });
    if (state.mode) sortRows(list, values); else unsort(list);
  }

  // the shown rows with their Seerr request ids (request-origin.js), [] while the list is not matched
  function rows(doc) {
    var list = findList(doc), current = list && match(list.rows);
    return current ? list.rows.map(function (row, i) { return { row: row, id: current.rows[i].id }; }) : [];
  }

  function titleText(entry, l, problem) {
    if (entry && entry.size > 0) return bytes(entry.size, l) + (entry.quality ? " · " + entry.quality : "") + (entry.of > 0 ? " · " + fill(TEXT[l].of, entry.files || 0, entry.of) : "") + rate(entry, l);
    return sizeText(entry, l, problem);
  }

  function seasonHint(entry, l) {
    var seasons = entry && entry.seasons && typeof entry.seasons === "object" ? entry.seasons : null;
    if (!seasons) return [];
    return Object.keys(seasons).sort(function (a, b) { return a - b; }).map(function (n) {
      var x = seasons[n] || {};
      return [TEXT[l].season + " " + n + ":", bytes(x.size || 0, l) + " · " + fill(TEXT[l].of, x.files || 0, x.of || 0)];
    });
  }

  // title page: one row after Status in Seerr's facts panel; nothing known = no row (requested: "—")
  function titleFact(doc) {
    var m = TITLE_PAGE.exec(window.location.pathname), panel = m && doc.querySelector(".media-facts");
    var row = panel ? panel.querySelector(":scope > [data-hg-size-fact]") : doc.querySelector("[data-hg-size-fact]");
    if (!panel || !state.media) { if (row) row.parentNode.removeChild(row); return; }
    var key = m[1] + "/" + m[2], entry = state.media[key], status = null;
    var facts = panel.querySelectorAll(":scope > .media-fact:not([data-hg-size-fact])");
    for (var i = 0; i < facts.length; i++) if (facts[i].firstElementChild && STATUS.test(facts[i].firstElementChild.textContent.trim())) { status = facts[i]; break; }
    if (!status || (!entry && !state.requested[key])) { if (row) row.parentNode.removeChild(row); return; }
    var l = lang(doc), text = titleText(entry, l, hasProblem(key));
    if (!row) {
      row = doc.createElement("div");
      row.className = "media-fact";
      row.setAttribute("data-hg-size-fact", "");
      var name = doc.createElement("span"), value = doc.createElement("span");
      value.className = "media-fact-value";
      row.appendChild(name);
      row.appendChild(value);
    }
    var value = row.lastChild;
    if (!value.firstChild || value.firstChild.nodeType !== 3) value.insertBefore(doc.createTextNode(""), value.firstChild);
    if (row.firstChild.textContent !== TEXT[l].size) row.firstChild.textContent = TEXT[l].size;
    if (value.firstChild.data !== text) value.firstChild.data = text;
    pills(doc, value, entry, l);
    if (status.nextElementSibling !== row) status.after(row);
    setHint(row, seasonHint(entry, l));
  }

  function style(doc) {
    if (doc.getElementById("hg-size-style")) return;
    var s = doc.createElement("style");
    s.id = "hg-size-style";
    s.textContent = "[data-hg-size-sorted]{display:flex;flex-direction:column}[data-hg-size-sorted]>*{order:-1}[data-hg-size-sorted]>[data-hg-size-row]~:not([data-hg-size-row]){order:100000}[data-hg-size-overridden]{opacity:.55}[data-hg-size-controls]{flex-wrap:wrap;row-gap:.5rem;justify-content:flex-end}[data-hg-size-sort] select{min-width:11rem}@media (min-width:1280px){[data-hg-facts]{padding-right:1rem !important}[data-hg-size-tall]{height:8.5rem !important}}[data-hg-facts]>.card-field{min-width:0}[data-hg-actions-empty]{display:none !important}@media (max-width:639px){[data-hg-facts]{width:auto !important}}[data-hg-facts]>.card-field>[data-hg-ellipsis]{display:block;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}[data-hg-episodes]{flex-shrink:0;white-space:nowrap;margin-left:.125rem;color:#d1d5db;cursor:default}.hg-size-warn{display:inline-flex;flex-shrink:0;align-items:center;margin-left:.375rem;padding:0 .5rem;border-radius:9999px;font-size:.75rem;line-height:1.25rem;font-weight:400;white-space:nowrap;cursor:default;background:rgba(217,119,6,.25);color:#fde68a;border:1px solid rgba(251,191,36,.5)}";
    (doc.head || doc.documentElement).appendChild(s);
  }

  function run() {
    if (typeof document === "undefined") return;
    try { style(document); apply(document); titleFact(document); } catch (e) { /* never break Seerr */ }
    try { window.dispatchEvent(new Event("hg-request-rows")); } catch (e) { /* no listener */ }
  }

  function hookXHR(XHR) {
    if (!XHR || !XHR.prototype || XHR.prototype.__hgSizes) return;
    var open = XHR.prototype.open, send = XHR.prototype.send;
    XHR.prototype.__hgSizes = true;
    XHR.prototype.open = function (method, url) {
      var args = Array.prototype.slice.call(arguments), get = String(method).toUpperCase() === "GET";
      if (get && state.mode && REQUEST_PAGE.test(window.location.pathname) && !this.__hgSkip && LIST.test(String(url)) && !/[?&]hg_size=/.test(String(url))) args[1] = String(url) + "&hg_size=" + encodeURIComponent(state.mode);
      this.__hgSizesUrl = get && (LIST.test(String(args[1])) || TITLE_API.test(String(args[1]))) ? String(args[1]) : null;
      return open.apply(this, args);
    };
    XHR.prototype.send = function () {
      var self = this;
      if (!this.__hgSkip && this.__hgSizesUrl && this.addEventListener) {
        this.addEventListener("load", function () {
          try {
            if (self.status !== 200) return;
            var json = self.responseType === "json" ? self.response : JSON.parse(self.responseText), t = TITLE_API.exec(self.__hgSizesUrl);
            if (t) {
              var reqs = json && json.mediaInfo && json.mediaInfo.requests;
              state.requested[t[2] + "/" + t[3]] = Array.isArray(reqs) && reqs.length > 0;
              run();
              return;
            }
            remember(self.__hgSizesUrl, json);
            load(false);
            run();
          } catch (e) { /* not JSON */ }
        });
      }
      return send.apply(this, arguments);
    };
  }

  var api = { rows: rows, titleFact: titleFact, sizeText: sizeText, ranking: ranking, bytes: bytes, remember: remember, apply: apply, state: state };
  if (typeof window === "undefined") return;
  window.hgRequestSizes = api;
  try {
    hookXHR(window.XMLHttpRequest);
    state.mode = MODES.indexOf(stored(MODE_KEY)) >= 0 ? stored(MODE_KEY) : "";
    if (REQUEST_PAGE.test(window.location.pathname) || TITLE_PAGE.test(window.location.pathname)) load(false);
    // a Seerr sort or direction chosen again: Seerr's order back
    document.addEventListener("change", function (e) { if (!state.kicking && e.target && e.target.id === "sort") setMode(document, "", false); });
    document.addEventListener("click", function (e) {
      var b = e.target && e.target.closest && e.target.closest("button"), sort = document.getElementById("sort");
      if (!state.kicking && b && sort && b.parentElement && sort.parentElement && sort.parentElement.contains(b)) setMode(document, "", false);
    });
    if (!window.MutationObserver || !document.body) return;
    restorePageSize(document);
    run();
    // runs before the next paint: a row Seerr just rendered gets its line at once
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var added = records[i].addedNodes;
        for (var n = 0; n < added.length; n++) {
          var a = added[n];
          if (a.nodeType === 1 && !a.hasAttribute("data-hg-size") && !a.hasAttribute("data-hg-size-sort") && !a.hasAttribute("data-hg-size-warn") && !a.hasAttribute("data-hg-episodes") && !a.hasAttribute("data-hg-origin") && !a.hasAttribute("data-hg-origin-fact")) { run(); return; }
        }
      }
    }).observe(document.body, { childList: true, subtree: true });
  } catch (e) { /* never break Seerr */ }
})();
