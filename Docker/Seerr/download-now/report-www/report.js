(function () {
  "use strict";

  var REASONS = ["start", "video", "audio", "quality", "sound", "language", "subtitles", "wrong", "other"];
  var TEXT = {
    en: {
      title: "Report a problem", intro: "Something wrong with a film or episode? Report it here and the server replaces it, no admin needed.",
      left: function (n) { return n === 1 ? "You can send 1 more report today." : "You can send " + n + " more reports today."; },
      noneLeft: function (n) { return "You have used your " + n + " reports for today. Try again tomorrow."; }, admin: "Admin: no daily limit, you see every report.",
      find: "1. Which film or series?", search: "Search by title", searchBtn: "Search", noHits: "Nothing in the library matches.",
      change: "Change", season: "Season", episode: "2. Which episodes?", pickEpisode: "Tap one or more episodes.", selectAll: "Select all", selectNone: "Clear",
      sent: function (n, skipped) { return n + " episode" + (n === 1 ? "" : "s") + " reported, as one report." + (skipped ? " " + skipped + (skipped === 1 ? " was" : " were") + " already reported." : ""); },
      what: "What is wrong?", note: "Note (optional)", noteOther: "Please describe the problem", send: "Send report", sending: "Sending…",
      reasons: {
        start: "Doesn't start / stops", video: "Video glitches (blocks, freezes, artefacts)", audio: "Audio glitches (dropouts, crackle, out of sync)",
        quality: "Bad video quality (blurry, low resolution, wrong aspect)", sound: "No sound / wrong audio track", language: "Wrong language",
        subtitles: "Subtitles missing / wrong / out of sync", wrong: "Wrong title / wrong episode", other: "Other"
      },
      status: {
        queued: "Waiting", checking: "Checking", searching: "Searching for another version", downloading: "Downloading", importing: "Importing",
        imported: "Replaced — ready to watch", "nothing-found": "Nothing found yet — an admin will look at it", "nothing-better": "No better version found",
        "language-ok": "Language check passed — an admin will look at it", subtitles: "Subtitles are searched again", review: "An admin will look at it",
        failed: "Replacement failed — the old file stays, an admin will look at it", closed: "Handled by an admin", "dry-run": "Test mode: nothing changed"
      },
      browse: "Or pick from the library", films: "Films", series: "Series", sort: "Sort by", more: "Show more", noPoster: "No cover", loading: "Loading…",
      sorts: { az: "A–Z", year: "Release year", added: "Recently added", watched: "Recently watched by you" },
      mine: "Your reports", all: "All reports", none: "No reports yet.", back: "← New report", reportedBy: "by",
      errors: { limit: "You have used today's reports.", "already reported": "This was already reported — see its status below.", "bad request": "Please check your choice.",
        forbidden: "Not signed in or no access.", origin: "Please reload the page.", "not in the library": "This title is not in the library.", generic: "Something went wrong. Try again later.",
        locked: "Already being worked on, it can't be changed any more.", "not found": "This report no longer exists." },
      fileCheck: "File check", ep: function (s, e) { return "S" + pad(s) + "E" + pad(e); },
      choose: "What is it about?", choiceTitle: "Report a single movie/episode", choiceTitleSub: "It doesn't start, glitches, wrong language or subtitles. The server replaces it.",
      choiceBug: "Report a bug", choiceBugSub: "Something else: the app, the TV, skipping, login…", backChoice: "← Back",
      bugSide: "Something else broken?", bugIntro: "Not one title: the app, the TV, skipping, login…", bugOpen: "+ Report a bug", bugTitle: "Report a bug",
      bugWhat: "What's wrong?", bugDevice: "Device / app (optional)", bugDeviceHint: "e.g. Samsung TV, Moonfin", bugSend: "Send bug report", bugSent: "Thanks, your bug report is saved.",
      bugsMine: "Your bug reports", bugsAll: "All bug reports", bugsNone: "No bug reports yet.",
      bugLeft: function (n) { return n === 1 ? "You can send 1 more bug report today." : "You can send " + n + " more bug reports today."; },
      bugNoneLeft: function (n) { return "You have used your " + n + " bug reports for today. Try again tomorrow."; }, bugAdmin: "Admin: no daily limit, you see every bug report.",
      bugStatus: { open: "Open", progress: "In progress", fixed: "Fixed", wontfix: "Won't fix" },
      edit: "Edit", del: "Delete", save: "Save", cancel: "Cancel", confirmDelete: "Delete this bug report?", reply: "Reply", statusLabel: "Status", saved: "Saved."
    },
    de: {
      title: "Problem melden", intro: "Stimmt etwas mit einem Film oder einer Folge nicht? Hier melden, der Server ersetzt die Datei, ohne Admin.",
      left: function (n) { return n === 1 ? "Du kannst heute noch 1 Meldung senden." : "Du kannst heute noch " + n + " Meldungen senden."; },
      noneLeft: function (n) { return "Du hast deine " + n + " Meldungen für heute gebraucht. Morgen wieder."; }, admin: "Admin: kein Tageslimit, du siehst alle Meldungen.",
      find: "1. Welcher Film, welche Serie?", search: "Nach Titel suchen", searchBtn: "Suchen", noHits: "Nichts in der Bibliothek passt.",
      change: "Ändern", season: "Staffel", episode: "2. Welche Folgen?", pickEpisode: "Tippe eine oder mehrere Folgen an.", selectAll: "Alle wählen", selectNone: "Keine",
      sent: function (n, skipped) { return n + (n === 1 ? " Folge" : " Folgen") + " gemeldet, als eine Meldung." + (skipped ? " " + skipped + (skipped === 1 ? " war" : " waren") + " schon gemeldet." : ""); },
      what: "Was ist falsch?", note: "Bemerkung (freiwillig)", noteOther: "Bitte beschreibe das Problem", send: "Meldung senden", sending: "Wird gesendet…",
      reasons: {
        start: "Startet nicht / bricht ab", video: "Bildfehler (Blöcke, Standbild, Artefakte)", audio: "Tonfehler (Aussetzer, Knacken, nicht synchron)",
        quality: "Schlechte Bildqualität (unscharf, tiefe Auflösung, falsches Format)", sound: "Kein Ton / falsche Tonspur", language: "Falsche Sprache",
        subtitles: "Untertitel fehlen / falsch / nicht synchron", wrong: "Falscher Titel / falsche Folge", other: "Anderes"
      },
      status: {
        queued: "Wartet", checking: "Wird geprüft", searching: "Suche nach einer anderen Version", downloading: "Wird heruntergeladen", importing: "Wird importiert",
        imported: "Ersetzt — bereit zum Schauen", "nothing-found": "Noch nichts gefunden — ein Admin schaut es an", "nothing-better": "Keine bessere Version gefunden",
        "language-ok": "Sprachprüfung bestanden — ein Admin schaut es an", subtitles: "Untertitel werden neu gesucht", review: "Ein Admin schaut es an",
        failed: "Ersetzen fehlgeschlagen — die alte Datei bleibt, ein Admin schaut es an", closed: "Von einem Admin erledigt", "dry-run": "Testmodus: nichts geändert"
      },
      browse: "Oder aus der Bibliothek wählen", films: "Filme", series: "Serien", sort: "Sortieren nach", more: "Mehr anzeigen", noPoster: "Kein Cover", loading: "Lädt…",
      sorts: { az: "A–Z", year: "Erscheinungsjahr", added: "Zuletzt hinzugefügt", watched: "Zuletzt von dir geschaut" },
      mine: "Deine Meldungen", all: "Alle Meldungen", none: "Noch keine Meldungen.", back: "← Neue Meldung", reportedBy: "von",
      errors: { limit: "Du hast die Meldungen für heute gebraucht.", "already reported": "Das wurde schon gemeldet — Status siehe unten.", "bad request": "Bitte prüfe deine Auswahl.",
        forbidden: "Nicht angemeldet oder kein Zugriff.", origin: "Bitte lade die Seite neu.", "not in the library": "Dieser Titel ist nicht in der Bibliothek.", generic: "Etwas ging schief. Später nochmals versuchen.",
        locked: "Wird schon bearbeitet, ändern geht nicht mehr.", "not found": "Diese Meldung gibt es nicht mehr." },
      fileCheck: "Dateiprüfung", ep: function (s, e) { return "S" + pad(s) + "E" + pad(e); },
      choose: "Worum geht es?", choiceTitle: "Einen einzelnen Film / eine Folge melden", choiceTitleSub: "Startet nicht, Bildfehler, falsche Sprache oder Untertitel. Der Server ersetzt die Datei.",
      choiceBug: "Einen Fehler melden", choiceBugSub: "Etwas anderes: die App, der Fernseher, Spulen, Anmeldung…", backChoice: "← Zurück",
      bugSide: "Etwas anderes kaputt?", bugIntro: "Nicht ein einzelner Titel: die App, der Fernseher, Spulen, Anmeldung…", bugOpen: "+ Fehler melden", bugTitle: "Fehler melden",
      bugWhat: "Was funktioniert nicht?", bugDevice: "Gerät / App (freiwillig)", bugDeviceHint: "z. B. Samsung-TV, Moonfin", bugSend: "Fehlermeldung senden", bugSent: "Danke, deine Fehlermeldung ist gespeichert.",
      bugsMine: "Deine Fehlermeldungen", bugsAll: "Alle Fehlermeldungen", bugsNone: "Noch keine Fehlermeldungen.",
      bugLeft: function (n) { return n === 1 ? "Du kannst heute noch 1 Fehlermeldung senden." : "Du kannst heute noch " + n + " Fehlermeldungen senden."; },
      bugNoneLeft: function (n) { return "Du hast deine " + n + " Fehlermeldungen für heute gebraucht. Morgen wieder."; }, bugAdmin: "Admin: kein Tageslimit, du siehst alle Fehlermeldungen.",
      bugStatus: { open: "Offen", progress: "In Arbeit", fixed: "Behoben", wontfix: "Wird nicht behoben" },
      edit: "Bearbeiten", del: "Löschen", save: "Speichern", cancel: "Abbrechen", confirmDelete: "Diese Fehlermeldung löschen?", reply: "Antwort", statusLabel: "Status", saved: "Gespeichert."
    }
  };
  var GOOD = { imported: 1, subtitles: 1, closed: 1, "nothing-better": 1 };
  var BAD = { failed: 1, "nothing-found": 1 };
  var DONE = { imported: 1, "nothing-better": 1, subtitles: 1, failed: 1, closed: 1, "dry-run": 1, review: 1, "language-ok": 1, "nothing-found": 1 };

  function pad(n) { return (Number(n) < 10 ? "0" : "") + Number(n); }

  function pickLang(langs) {
    var list = langs || [];
    for (var i = 0; i < list.length; i++) {
      var l = String(list[i] || "").toLowerCase();
      if (l.indexOf("de") === 0) return "de";
      if (l.indexOf("en") === 0) return "en";
    }
    return "en";
  }

  function statusInfo(t, rep) {
    var s = rep && rep.status;
    var text = t.status[s] || String(s || "");
    if (s === "downloading" && typeof rep.progress === "number") text += " " + rep.progress + " %";
    return { text: text, cls: GOOD[s] ? "ok" : BAD[s] ? "bad" : "warn", done: !!DONE[s] };
  }

  // ?type=movie&tmdb=1 or ?type=tv&tvdb=2&tmdb=3&season=1&episode=8 from the Jellyfin link: the query for /api/resolve, else null
  function linkQuery(search) {
    var p = new URLSearchParams(search || "");
    var type = p.get("type");
    if (type !== "movie" && type !== "tv") return null;
    var out = new URLSearchParams({ type: type });
    ["tmdb", "tvdb", "season", "episode"].forEach(function (k) { var v = p.get(k); if (v && /^[0-9]{1,10}$/.test(v)) out.set(k, v); });
    return out.has("tmdb") || out.has("tvdb") ? out.toString() : null;
  }

  function itemLabel(t, r) {
    var s = String(r.title || "") + (r.year ? " (" + r.year + ")" : "");
    if (r.season != null && r.episode != null) s += " · " + t.ep(r.season, r.episode) + (r.episodeTitle ? " " + r.episodeTitle : "");
    return s;
  }

  function browseQuery(kind, sort, page) { return "kind=" + kind + "&sort=" + sort + "&page=" + page; }

  function rowLabel(r) { return String(r.title || "") + (r.year ? " (" + r.year + ")" : ""); }

  function toggle(ids, id) { return ids.indexOf(id) >= 0 ? ids.filter(function (x) { return x !== id; }) : ids.concat([id]); }
  function reportBody(item, reason, note) {
    var body = { ref: item.ref, reason: reason, note: note.trim() };
    if (item.kind === "tv" && item.episodeIds.length === 1) body.episodeId = item.episodeIds[0];
    else if (item.kind === "tv") body.episodeIds = item.episodeIds.slice();
    return body;
  }
  function sentText(t, n, skipped) { return t.sent(n, skipped); }
  function limitText(t, daily) { return t.noneLeft(daily); }

  var BUG_STATUSES = ["open", "progress", "fixed", "wontfix"];
  var BUG_CLS = { open: "muted", progress: "warn", fixed: "ok", wontfix: "bad" };
  // wide screens show the title report and the bug report side by side; phones start with a choice (#title, #bug)
  function viewOf(hash, wide) {
    if (/^#r=[0-9a-f]{12}$/.test(hash || "")) return "status";
    if (wide) return "both";
    return hash === "#title" ? "title" : hash === "#bug" ? "bug" : "choice";
  }
  function viewParam(search) {
    var v = new URLSearchParams(search || "").get("view");
    return v === "bug" || v === "title" ? "#" + v : null;
  }
  function bugStatusInfo(t, s) { return { text: t.bugStatus[s] || String(s || ""), cls: BUG_CLS[s] || "muted" }; }
  function bugBody(text, device) { return { text: String(text || "").trim(), device: String(device || "").trim() }; }
  function bugLeftText(t, me) { return me.admin ? t.bugAdmin : me.bugsLeft > 0 ? t.bugLeft(me.bugsLeft) : t.bugNoneLeft(me.bugsDaily); }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { pickLang: pickLang, statusInfo: statusInfo, linkQuery: linkQuery, itemLabel: itemLabel, browseQuery: browseQuery, rowLabel: rowLabel, TEXT: TEXT, REASONS: REASONS,
      toggle: toggle, reportBody: reportBody, sentText: sentText, limitText: limitText, viewOf: viewOf, bugStatusInfo: bugStatusInfo, BUG_STATUSES: BUG_STATUSES, bugBody: bugBody,
      bugLeftText: bugLeftText, viewParam: viewParam };
    return;
  }

  var lang = pickLang(navigator.languages || [navigator.language]);
  var t = TEXT[lang];
  document.documentElement.lang = lang;
  document.title = t.title;
  var app = document.getElementById("app");
  var WIDE = window.matchMedia("(min-width: 960px)");
  var state = { me: null, item: null, seasons: null, reason: null, poll: null, bug: { open: false, text: "", device: "", list: null, editing: null, editText: "", editDevice: "", notice: null }, bugEl: null, browse: { kind: "movie", sort: "az", items: [], page: 0, pages: 0, sorts: ["az", "year", "added"], busy: false, loaded: false } };

  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "on") Object.keys(attrs.on).forEach(function (ev) { e.addEventListener(ev, attrs.on[ev]); });
      else if (k === "text") e.textContent = attrs.text;
      else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) e.setAttribute(k, attrs[k] === true ? "" : attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) e.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
    return e;
  }

  function api(path, body) {
    var opt = { credentials: "same-origin", headers: { Accept: "application/json" } };
    if (body) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    return fetch(path, opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) { var e = new Error(j.error || "generic"); e.data = j; throw e; } return j; });
    });
  }

  function errText(e) { return t.errors[e && e.message] || t.errors.generic; }

  function header() {
    var me = state.me;
    var info = !me ? "" : me.admin ? t.admin : me.left > 0 ? t.left(me.left) : limitText(t, me.daily);
    var notice = state.notice ? el("p", { class: "status ok", "data-sent": true, role: "status", text: state.notice }) : null;
    state.notice = null;
    return el("header", {}, [el("h1", { text: "⚠ " + t.title }), el("p", { class: "muted", text: t.intro }), el("p", { class: "muted", "data-left": true, text: info }), notice]);
  }

  function render() {
    clearTimeout(state.poll);
    app.textContent = "";
    var v = viewOf(location.hash, WIDE.matches);
    app.className = v === "both" ? "wide" : "";
    state.bugEl = null;
    if (v === "status") return renderStatus(location.hash.slice(3));
    if (v === "choice") return renderChoice();
    if (v === "both") {
      var main = el("div", { class: "col-main" });
      var side = el("aside", { class: "col-side", "data-bug-side": true });
      app.appendChild(main);
      app.appendChild(side);
      titleInto(main);
      bugsInto(side, true);
      return;
    }
    app.appendChild(el("p", {}, [el("a", { href: "#", "data-back": true, text: t.backChoice })]));
    if (v === "title") return titleInto(app);
    var box = el("div", {});
    app.appendChild(box);
    bugsInto(box, false);
  }

  function titleInto(box) {
    box.appendChild(header());
    box.appendChild(findCard());
    if (!state.item) box.appendChild(browseCard());
    if (state.item && state.item.kind === "tv") box.appendChild(episodeCard());
    if (state.item && (state.item.kind === "movie" || state.item.episodeIds.length)) box.appendChild(reasonCard());
    box.appendChild(listCard());
  }

  function renderChoice() {
    app.appendChild(el("header", {}, [el("h1", { text: "⚠ " + t.title }), el("p", { class: "muted", text: t.choose })]));
    [["#title", "🎬", t.choiceTitle, t.choiceTitleSub], ["#bug", "🐞", t.choiceBug, t.choiceBugSub]].forEach(function (c) {
      app.appendChild(el("a", { class: "choice", href: c[0], "data-choice": c[0].slice(1) }, [el("span", { class: "icon", "aria-hidden": "true", text: c[1] }),
        el("b", { text: c[2] }), el("span", { class: "muted", text: c[3] })]));
    });
  }

  // ---------- bug reports ----------

  function bugsInto(box, side) {
    state.bugEl = { box: box, side: side };
    drawBugs();
    if (!state.bug.list && !state.bug.loading) loadBugs();
  }

  function drawBugs() {
    if (!state.bugEl) return;
    var box = state.bugEl.box, side = state.bugEl.side, b = state.bug, me = state.me;
    box.textContent = "";
    var notice = b.notice ? el("p", { class: "status ok", role: "status", "data-bug-sent": true, text: b.notice }) : null;
    b.notice = null;
    box.appendChild(el("header", {}, [side ? el("h2", { class: "side-title", text: t.bugSide }) : el("h1", { text: "🐞 " + t.bugTitle }),
      el("p", { class: "muted", text: t.bugIntro }), el("p", { class: "muted", "data-bug-left": true, text: me ? bugLeftText(t, me) : "" }), notice]));
    var form = el("section", { class: "card", "data-bug-form": true });
    if (side && !b.open) {
      form.appendChild(el("button", { type: "button", "data-bug-open": true, class: "wide-btn", text: t.bugOpen, on: { click: function () { b.open = true; drawBugs(); } } }));
    } else {
      form.appendChild(bugForm());
    }
    box.appendChild(form);
    box.appendChild(bugList());
  }

  function bugFields(text, device, onText, onDevice) {
    var area = el("textarea", { maxlength: "2000", rows: "4", "aria-label": t.bugWhat, "data-bug-text": true, on: { input: function () { onText(area.value); } } });
    area.value = text;
    var dev = el("input", { type: "text", maxlength: "100", placeholder: t.bugDeviceHint, "aria-label": t.bugDevice, "data-bug-device": true, on: { input: function () { onDevice(dev.value); } } });
    dev.value = device;
    return { area: area, dev: dev, nodes: [el("label", { class: "field", text: t.bugWhat }, []), area, el("label", { class: "field", text: t.bugDevice }), dev] };
  }

  function bugForm() {
    var b = state.bug;
    var send = el("button", { type: "submit", text: t.bugSend });
    var msg = el("p", { class: "err", role: "alert" });
    function update() {
      var over = state.me && !state.me.admin && state.me.bugsLeft <= 0;
      send.disabled = over || !b.text.trim();
    }
    var f = bugFields(b.text, b.device, function (v) { b.text = v; update(); }, function (v) { b.device = v; });
    var form = el("form", {}, f.nodes.concat([el("div", { class: "row" }, [send]), msg]));
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      send.disabled = true;
      send.textContent = t.sending;
      api("/api/bugs", bugBody(b.text, b.device)).then(function () {
        b.text = ""; b.device = ""; b.open = false; b.notice = t.bugSent;
        return Promise.all([api("/api/me").then(function (me) { state.me = me; }), loadBugs(true)]);
      }).then(drawBugs).catch(function (e) {
        msg.textContent = errText(e);
        send.textContent = t.bugSend;
        update();
      });
    });
    update();
    return form;
  }

  function loadBugs(quiet) {
    state.bug.loading = true;
    return api("/api/bugs").then(function (j) { state.bug.loading = false; state.bug.listErr = null; state.bug.list = j.bugs; if (!quiet) drawBugs(); })
      .catch(function (e) { state.bug.loading = false; state.bug.list = state.bug.list || []; state.bug.listErr = errText(e); if (!quiet) drawBugs(); });
  }

  function bugList() {
    var b = state.bug, admin = state.me && state.me.admin;
    var c = el("section", { class: "card", "data-bug-list": true }, [el("h2", { text: admin ? t.bugsAll : t.bugsMine })]);
    if (!b.list) { c.appendChild(el("p", { class: "muted", text: b.listErr || "…" })); return c; }
    if (!b.list.length) c.appendChild(el("p", { class: "muted", text: b.listErr || t.bugsNone }));
    b.list.forEach(function (r) { c.appendChild(bugItem(r, admin)); });
    return c;
  }

  function bugItem(r, admin) {
    var b = state.bug, s = bugStatusInfo(t, r.status);
    var item = el("div", { class: "item", "data-bug": r.id });
    var msg = el("p", { class: "err", role: "alert" });
    if (b.editing === r.id) {
      var save = el("button", { type: "submit", text: t.save });
      var f = bugFields(b.editText, b.editDevice, function (v) { b.editText = v; save.disabled = !v.trim(); }, function (v) { b.editDevice = v; });
      var form = el("form", {}, f.nodes.concat([el("div", { class: "row" }, [save,
        el("button", { type: "button", class: "plain", text: t.cancel, on: { click: function () { b.editing = null; drawBugs(); } } })]), msg]));
      form.addEventListener("submit", function (ev) {
        ev.preventDefault();
        save.disabled = true;
        var body = bugBody(b.editText, b.editDevice);
        body.id = r.id;
        api("/api/bugs/edit", body).then(function () { b.editing = null; return loadBugs(true); }).then(drawBugs).catch(function (e) { msg.textContent = errText(e); save.disabled = false; });
      });
      item.appendChild(form);
      return item;
    }
    item.appendChild(el("div", { class: "hdr" }, [el("p", { class: "bugtext", text: r.text }), el("span", { class: "chip " + s.cls, "data-bug-status": r.status, text: s.text })]));
    var meta = [new Date(r.at).toLocaleDateString(lang)];
    if (r.device) meta.push(r.device);
    if (admin) meta.push(t.reportedBy + " " + r.user);
    item.appendChild(el("p", { class: "muted break", text: meta.join(" · ") }));
    if (r.reply) item.appendChild(el("p", { class: "reply", "data-bug-reply": true, text: r.reply }));
    if (r.editable) {
      item.appendChild(el("div", { class: "row acts" }, [
        el("button", { type: "button", class: "plain small", "data-bug-edit": true, text: t.edit, on: { click: function () { b.editing = r.id; b.editText = r.text; b.editDevice = r.device || ""; drawBugs(); } } }),
        el("button", { type: "button", class: "plain small", "data-bug-delete": true, text: t.del, on: { click: function () {
          if (!window.confirm(t.confirmDelete)) return;
          api("/api/bugs/delete", { id: r.id }).then(function () { return loadBugs(true); }).then(drawBugs).catch(function (e) { msg.textContent = errText(e); });
        } } })]));
    }
    if (admin) item.appendChild(adminRow(r, msg));
    item.appendChild(msg);
    return item;
  }

  function adminRow(r, msg) {
    var sel = el("select", { "aria-label": t.statusLabel, "data-bug-set": true });
    BUG_STATUSES.forEach(function (s) { sel.appendChild(el("option", { value: s, selected: s === r.status, text: t.bugStatus[s] })); });
    var reply = el("input", { type: "text", maxlength: "500", placeholder: t.reply, "aria-label": t.reply, "data-bug-reply-input": true });
    reply.value = r.reply || "";
    var save = el("button", { type: "submit", class: "small", text: t.save });
    var form = el("form", { class: "admin-row" }, [sel, reply, save]);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      save.disabled = true;
      api("/api/bugs/status", { id: r.id, status: sel.value, reply: reply.value.trim() }).then(function () { return loadBugs(true); }).then(drawBugs)
        .catch(function (e) { msg.textContent = errText(e); save.disabled = false; });
    });
    return form;
  }

  function findCard() {
    var c = el("section", { class: "card", "data-find": true }, [el("h2", { text: t.find })]);
    if (state.item) {
      c.appendChild(el("div", { class: "chosen" }, [el("strong", { class: "break", text: state.item.title + (state.item.year ? " (" + state.item.year + ")" : "") }),
        el("button", { class: "plain", type: "button", on: { click: function () { state.item = null; state.seasons = null; render(); } }, text: t.change })]));
      return c;
    }
    var input = el("input", { type: "search", placeholder: t.search, "aria-label": t.search, autocomplete: "off", enterkeyhint: "search" });
    var list = el("ul", { class: "pick" });
    var msg = el("p", { class: "muted" });
    function go(ev) {
      if (ev) ev.preventDefault();
      var q = input.value.trim();
      if (!q) return;
      msg.textContent = "…";
      api("/api/search?q=" + encodeURIComponent(q)).then(function (j) {
        list.textContent = "";
        msg.textContent = j.results.length ? "" : t.noHits;
        j.results.forEach(function (r) {
          list.appendChild(el("li", {}, [el("button", { type: "button", on: { click: function () { choose(r, null); } }, text: (r.kind === "tv" ? "📺 " : "🎬 ") + r.title + (r.year ? " (" + r.year + ")" : "") })]));
        });
      }).catch(function (e) { msg.textContent = errText(e); });
    }
    c.appendChild(el("form", { role: "search", on: { submit: go } }, [input, el("div", { class: "row" }, [el("button", { type: "submit", text: t.searchBtn })])]));
    c.appendChild(msg);
    c.appendChild(list);
    setTimeout(function () { input.focus(); }, 0);
    return c;
  }

  function browseCard() {
    var b = state.browse;
    var c = el("section", { class: "card", "data-browse": true }, [el("h2", { text: t.browse })]);
    var tabs = el("div", { class: "tabs", role: "tablist" });
    [["movie", t.films], ["tv", t.series]].forEach(function (k) {
      tabs.appendChild(el("button", { type: "button", role: "tab", class: "tab", "data-kind": k[0], "aria-selected": b.kind === k[0] ? "true" : "false", text: k[1], on: { click: function () {
        if (b.kind === k[0]) return;
        b.kind = k[0]; b.items = []; b.page = 0; b.pages = 0; b.loaded = false; render();
      } } }));
    });
    c.appendChild(tabs);
    var sel = el("select", { "aria-label": t.sort, "data-sort": true, on: { change: function () { b.sort = sel.value; b.items = []; b.page = 0; b.pages = 0; b.loaded = false; render(); } } });
    b.sorts.forEach(function (s) { sel.appendChild(el("option", { value: s, selected: s === b.sort, text: t.sorts[s] })); });
    c.appendChild(sel);
    var list = el("ul", { class: "browse" });
    b.items.forEach(function (r) {
      var img = el("img", { class: "cover", src: "/api/poster?ref=" + encodeURIComponent(r.ref), alt: "", loading: "lazy", decoding: "async", width: "40", height: "60" });
      img.addEventListener("error", function () { img.removeAttribute("src"); img.classList.add("none"); img.setAttribute("alt", t.noPoster); });
      list.appendChild(el("li", {}, [el("button", { type: "button", class: "brow", "aria-label": rowLabel(r), on: { click: function () { choose(r, null); } } },
        [img, el("span", { class: "btext" }, [el("span", { class: "btitle break", text: r.title }), el("span", { class: "muted", text: r.year ? String(r.year) : "" })])])]));
    });
    c.appendChild(list);
    var msg = el("p", { class: "muted", "data-browse-msg": true, text: b.busy ? t.loading : !b.loaded ? "" : b.items.length ? "" : t.noHits });
    c.appendChild(msg);
    if (b.loaded && b.page < b.pages) c.appendChild(el("div", { class: "row" }, [el("button", { type: "button", class: "plain", "data-more": true, text: t.more, on: { click: function () { loadBrowse(); } } })]));
    if (!b.loaded && !b.busy) loadBrowse();
    return c;
  }

  function loadBrowse() {
    var b = state.browse;
    if (b.busy) return;
    var kind = b.kind, sort = b.sort;
    b.busy = true;
    api("/api/browse?" + browseQuery(kind, sort, b.page + 1)).then(function (j) {
      b.busy = false;
      if (b.kind !== kind || b.sort !== sort) return;
      b.items = b.items.concat(j.items); b.page = j.page; b.pages = j.pages; b.sorts = j.sorts; b.loaded = true;
      if (b.sorts.indexOf(b.sort) < 0) { b.sort = "az"; b.items = []; b.page = 0; b.loaded = false; }
      if (!state.item && !/^#r=/.test(location.hash)) render();
    }).catch(function () { b.busy = false; b.loaded = true; if (!state.item) render(); });
  }

  function choose(r, episodeId) {
    state.item = { ref: r.ref, kind: r.kind, title: r.title, year: r.year, episodeIds: episodeId ? [episodeId] : [] };
    state.seasons = null;
    if (r.kind === "tv") {
      api("/api/episodes?ref=" + encodeURIComponent(r.ref)).then(function (j) { state.seasons = j.seasons; render(); }).catch(function () { state.seasons = []; render(); });
    }
    render();
  }

  function episodeCard() {
    var c = el("section", { class: "card", "data-episodes": true }, [el("h2", { text: t.episode }), el("p", { class: "muted", text: t.pickEpisode })]);
    if (!state.seasons) { c.appendChild(el("p", { class: "muted", text: "…" })); return c; }
    var chosen = state.item.episodeIds;
    var current = null;
    state.seasons.forEach(function (s) { s.episodes.forEach(function (e) { if (chosen.indexOf(e.id) >= 0) current = s.season; }); });
    if (state.item.season != null && !chosen.length) current = state.item.season;
    if (current === null && state.seasons.length) current = state.seasons[0].season;
    var sel = el("select", { "aria-label": t.season, on: { change: function () { state.item.episodeIds = []; state.item.season = Number(sel.value); render(); } } });
    state.seasons.forEach(function (s) { sel.appendChild(el("option", { value: String(s.season), selected: s.season === current, text: t.season + " " + s.season })); });
    var eps = (state.seasons.filter(function (s) { return s.season === current; })[0] || { episodes: [] }).episodes;
    var all = eps.length && eps.every(function (e) { return chosen.indexOf(e.id) >= 0; });
    var bulk = el("button", { type: "button", class: "plain", "data-select-all": true, text: all ? t.selectNone : t.selectAll, on: { click: function () {
      state.item.episodeIds = all ? [] : eps.map(function (e) { return e.id; }); state.item.season = current; render(); } } });
    c.appendChild(el("div", { class: "row" }, [sel, bulk]));
    var list = el("ul", { class: "pick" });
    eps.forEach(function (e) {
      list.appendChild(el("li", {}, [el("button", { type: "button", "aria-pressed": chosen.indexOf(e.id) >= 0 ? "true" : "false",
        on: { click: function () { state.item.episodeIds = toggle(state.item.episodeIds, e.id); state.item.season = current; render(); } },
        text: (chosen.indexOf(e.id) >= 0 ? "☑ " : "☐ ") + t.ep(current, e.episode) + (e.title ? " · " + e.title : "") })]));
    });
    c.appendChild(list);
    return c;
  }

  function reasonCard() {
    var c = el("section", { class: "card", "data-reasons": true }, [el("h2", { text: (state.item.kind === "tv" ? "3. " : "2. ") + t.what })]);
    var form = el("form", {});
    REASONS.forEach(function (r) {
      var input = el("input", { type: "radio", name: "reason", value: r, checked: state.reason === r, on: { change: function () { state.reason = r; update(); } } });
      form.appendChild(el("label", { class: "reason" }, [input, el("span", { text: t.reasons[r] })]));
    });
    var noteLabel = el("p", { class: "muted" });
    var note = el("textarea", { maxlength: "300", rows: "3", on: { input: update } });
    var send = el("button", { type: "submit", text: t.send });
    var msg = el("p", { class: "err", role: "alert" });
    function update() {
      noteLabel.textContent = state.reason === "other" ? t.noteOther : t.note;
      var over = state.me && !state.me.admin && state.me.left <= 0;
      send.disabled = !state.reason || over || (state.reason === "other" && !note.value.trim());
    }
    form.appendChild(noteLabel);
    form.appendChild(note);
    form.appendChild(el("div", { class: "row" }, [send]));
    form.appendChild(msg);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      send.disabled = true;
      send.textContent = t.sending;
      api("/api/report", reportBody(state.item, state.reason, note.value)).then(function (j) {
        state.item = null; state.reason = null; state.seasons = null;
        if (!j.ids) { location.hash = "#r=" + j.id; return; }
        state.notice = sentText(t, j.ids.length, j.skipped.length);
        api("/api/me").then(function (me) { state.me = me; render(); }).catch(render);
        window.scrollTo(0, 0);
      }).catch(function (e) {
        msg.textContent = errText(e);
        if (e.data && e.data.id) msg.appendChild(el("a", { href: "#r=" + e.data.id, text: " →" }));
        send.textContent = t.send;
        update();
      });
    });
    c.appendChild(form);
    update();
    return c;
  }

  function reportLine(r, admin) {
    var s = statusInfo(t, r);
    var a = el("a", { href: "#r=" + r.id, class: "break", text: itemLabel(t, r) });
    return el("div", { class: "item" }, [a, el("p", { class: "status " + s.cls, text: s.text }),
      el("p", { class: "muted", text: (t.reasons[r.reason] || r.reason) + (admin ? " · " + t.reportedBy + " " + r.user : "") + " · " + new Date(r.at).toLocaleString(lang) })]);
  }

  function listCard() {
    var c = el("section", { class: "card", "data-list": true }, [el("h2", { text: state.me && state.me.admin ? t.all : t.mine })]);
    var body = el("div", {}, [el("p", { class: "muted", text: "…" })]);
    c.appendChild(body);
    api("/api/reports").then(function (j) {
      body.textContent = "";
      if (!j.reports.length) body.appendChild(el("p", { class: "muted", text: t.none }));
      j.reports.slice(0, 30).forEach(function (r) { body.appendChild(reportLine(r, state.me && state.me.admin)); });
    }).catch(function (e) { body.textContent = errText(e); });
    return c;
  }

  function renderStatus(id) {
    app.appendChild(el("p", {}, [el("a", { href: WIDE.matches ? "#" : "#title", text: t.back })]));
    var c = el("section", { class: "card", "data-status": true }, [el("p", { class: "muted", text: "…" })]);
    app.appendChild(c);
    api("/api/report?id=" + id).then(function (r) {
      c.textContent = "";
      var s = statusInfo(t, r);
      c.appendChild(el("h2", { class: "break", text: itemLabel(t, r) }));
      c.appendChild(el("p", { class: "muted", text: t.reasons[r.reason] || r.reason }));
      if (r.note) c.appendChild(el("p", { class: "break", text: "“" + r.note + "”" }));
      c.appendChild(el("p", { class: "status " + s.cls, "data-state": r.status, text: s.text }));
      if (r.status === "downloading" && typeof r.progress === "number") {
        var fill = el("span", {});
        fill.style.width = Math.max(0, Math.min(100, r.progress)) + "%";
        c.appendChild(el("div", { class: "bar" }, [fill]));
      }
      if (r.result) c.appendChild(el("p", { class: "muted break", text: r.result }));
      if (r.fileCheck) c.appendChild(el("p", { class: "muted break", text: t.fileCheck + ": " + r.fileCheck.verdict + ((r.fileCheck.reasons || []).length ? " — " + r.fileCheck.reasons.join("; ") : "") }));
      if (!s.done || r.status === "downloading") state.poll = setTimeout(render, 10000);
    }).catch(function (e) { c.textContent = errText(e); });
  }

  window.addEventListener("hashchange", render);
  if (WIDE.addEventListener) WIDE.addEventListener("change", render);
  api("/api/me").then(function (me) {
    state.me = me;
    var q = linkQuery(location.search);
    var v = viewParam(location.search);
    if (!q && v) history.replaceState(null, "", location.pathname + v);
    if (!q) return render();
    history.replaceState(null, "", location.pathname + (WIDE.matches ? location.hash : "#title"));
    return api("/api/resolve?" + q).then(function (r) { choose(r, r.episodeId); }).catch(function () { render(); });
  }).catch(function (e) { app.textContent = errText(e); });
})();
