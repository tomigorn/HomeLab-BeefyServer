(function () {
  // jellyfin-web 12.4 src/apps/legacy/features/playback/utils/mediaSegmentSettings.ts: userSettings.get("segmentTypeAction__<Type>", false) -> localStorage "<userId>-segmentTypeAction__<Type>" (appSettings.js), per device
  var TYPES = ["Recap", "Preview"];
  var VALUE = "AskToSkip";

  function key(userId, type) {
    return userId + "-segmentTypeAction__" + type;
  }

  function applyDefaults(storage, userId) {
    var set = [];
    if (!storage || !userId) return set;
    try {
      TYPES.forEach(function (type) {
        var k = key(userId, type);
        var v = storage.getItem(k);
        if (v === null || v === "") {
          storage.setItem(k, VALUE);
          set.push(type);
        }
      });
    } catch (e) {
      return set;
    }
    return set;
  }

  function run() {
    try {
      var api = window.ApiClient;
      applyDefaults(window.localStorage, api && api.getCurrentUserId && api.getCurrentUserId());
    } catch (e) {}
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { applyDefaults: applyDefaults, key: key };
  } else {
    run();
    document.addEventListener("viewshow", run);
  }
})();
