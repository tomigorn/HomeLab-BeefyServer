# Jellyfin customizations (Docker/CUSTOMIZATIONS.md "Jellyfin"). Sourced by post-update-check.sh.
jf_api() { curl -s -m 8 -H "Authorization: MediaBrowser Token=\"$(cat "$DIR/../../Jellyfin/secrets/api-key")\"" "http://127.0.0.1:8096$1"; }
# the injected scripts' source: JavaScript Injector 4.2 serves each as a JSON string (quotes \u0022, + \u002B), a grep on the raw file misses those
jf_js() { jf_api /JavaScriptInjector/private.js | python3 "$DIR/../../Jellyfin/scripts/injected-source.py"; }
jf_user_systemctl() { # buntu's user units; as root (sudo, nightly auto-update) through the repo owner's user manager
  local u; u=$(stat -c %U "$DIR")
  if [ "$(id -u)" = 0 ] && [ "$u" != root ]; then sudo -n -u "$u" env XDG_RUNTIME_DIR="/run/user/$(id -u "$u")" systemctl --user "$@"
  else XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user "$@"; fi; }
# a downloaded plugin update shows as Superseded (still loaded) + Restart (active after the next restart): the loaded one counts as Active
jf_plugin() { jf_api /Plugins | jq -r --arg n "$1" '[.[] | select(.Name == $n)] | (map(select(.Status == "Active")) + (if any(.Status == "Restart") then map(select(.Status == "Superseded") | .Status = "Active") else [] end) + .) | first | if . == null then "missing" else "\(.Status) \(.Version)" end' 2>&1; }
if want jellyfin; then
  # right after a restart /Plugins is empty for up to a minute: wait until every plugin checked below is loaded
  mapfile -t jf_expected < <(grep -o "jf_plugin '[A-Z][^']*'" "${BASH_SOURCE[0]}" | cut -d"'" -f2)
  python3 "$DIR/../../Jellyfin/scripts/wait-ready.py" "${jf_expected[@]}" | sed 's/^/  wait: /'
  check jf.local-build '^jellyfin-local:' "$(docker inspect -f '{{.Config.Image}}' jellyfin 2>&1)"
  check jf.opencl 'intel\.icd intel_legacy1\.icd' "$(docker exec jellyfin ls /etc/OpenCL/vendors 2>&1 | xargs)"
  check jf.menu-links '^https://wiki\.holy-grail\.ch/apps/jellyfin/ https://sso\.holy-grail\.ch/$' "$(docker exec jellyfin jq -r '.menuLinks[].url' /usr/share/jellyfin/web/config.json 2>&1 | xargs)"
  check jf.login-help 'wiki\.holy-grail\.ch/apps/jellyfin/' "$(curl -s -m 10 http://127.0.0.1:8096/Branding/Configuration 2>&1)"
  check jf.unlink-hide '/\* hg: unlink-hide \*/ #oidc-admin-panel button\.button-delete, .*\[data-oidc-status-text\]' "$(curl -s -m 10 http://127.0.0.1:8096/Branding/Css 2>&1)"
  check jf.render-device '^ok$' "$(docker exec jellyfin sh -c 'test -w /dev/dri/renderD128 && echo ok' 2>&1)"
  check jf.encoding '^\["qsv",true,true,true,true,true\]$' "$(jf_api /System/Configuration/encoding | jq -c '[.HardwareAccelerationType,.EnableHardwareEncoding,.EnableIntelLowPowerH264HwEncoder,.EnableIntelLowPowerHevcHwEncoder,.EnableVppTonemapping,.EnableTonemapping]' 2>&1)"
  check jf.fallback-font '^true NotoSansJP-Regular\.otf$' "$(jf_api /System/Configuration/encoding | jq -r .EnableFallbackFont 2>&1) $(docker exec jellyfin ls /config/fonts 2>&1 | xargs)"
  check jf.network '^\[\["192\.168\.1\.2"\],\["192\.168\.1\.0/24","172\.24\.255\.5/32"\]\]$' "$(jf_api /System/Configuration/network | jq -c '[.KnownProxies,.LocalNetworkSubnets]' 2>&1)"
  check jf.trickplay-hw '^true$' "$(jf_api /System/Configuration | jq -c .TrickplayOptions.EnableHwAcceleration 2>&1)"
  check jf.plugin-oidc '^Active 0\.3\.' "$(jf_plugin 'OIDC Authentication')"
  check jf.oidc-sso-only '^\[true,"DisableForAllUsers","Holy Grail",false\]$' "$(jf_api /Plugins/4c5b9b9680cd4c3d9e3d23fa4ebf6ce4/Configuration | jq -c '[.Enabled,.PasswordLoginMode,.ProviderName,.RedirectSignInPageToProvider]' 2>&1)"
  check jf.users-password-disabled '^\["Jellyfin\.Plugin\.Oidc\.Identity\.OidcPasswordDisabledProvider"\]$' "$(jf_api /Users | jq -c '[.[].Policy.AuthenticationProviderId] | unique' 2>&1)"
  check jf.plugin-js-injector '^Active ' "$(jf_plugin 'JavaScript Injector')"
  check jf.js-injector-index '^JavaScriptInjector/public\.js' "$(curl -s -m 8 http://127.0.0.1:8096/web/index.html | grep -o 'JavaScriptInjector/public\.js' | head -1)"
  check jf.rate-in-tracker '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Rate in Tracker") | .Enabled] | first' 2>&1)"
  check jf.report-link '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Report a problem") | .Enabled] | first' 2>&1)"
  # Recap and Preview segments "Ask to skip" where the device has no choice yet (import chain spec)
  check jf.segment-defaults '^true [1-9][0-9]*$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Recap and preview: ask to skip") | .Enabled] | first' 2>&1) $(jf_js | grep -c 'segmentTypeAction__' 2>&1)"
  # Import chain (Movie-Downloads scripts/import-chain.py): the season scan API it calls; an unknown id answers the controller's own 404 (JSON), a missing route an empty one, nothing is scanned
  check jf.intro-skipper-scan-api '^true true 404$' "$(jf_api /Intros/ScanStatus/00000000000000000000000000000001 | jq -r '[has("isQueued"), has("failed")] | join(" ")' 2>&1) $(curl -s -m 8 -X POST -H "Authorization: MediaBrowser Token=\"$(cat "$DIR/../../Jellyfin/secrets/api-key")\"" http://127.0.0.1:8096/Intros/ScanSeason/00000000000000000000000000000001/00000000000000000000000000000001 | jq -r .status 2>&1)"
  check jf.download-choice '^true 2$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Download choice") | .Enabled] | first' 2>&1) $(jf_js | grep -o -e 'hss-popular/download-choice' -e 'hssDownloadChoice' | sort -u | wc -l)"
  check jf.app-banner '^true 3$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Moonfin app banner") | .Enabled] | first' 2>&1) $(jf_js | grep -o -e gatePlayback -e routeKind -e quickConnectHref | sort -u | wc -l)"
  check jf.moonfin-button-hidden '^[1-9]$' "$(curl -s -m 8 http://127.0.0.1:8096/JavaScriptInjector/public.js | grep -c 'headerMoonfinButton{display:none')"
  check jf.plugin-webhooks '^Active ' "$(jf_plugin 'Webhooks')"
  check jf.webhooks-floppy '^[1-9][0-9]* hooks$' "$(jf_api /Plugins/d8ca599bab3c41b0a4ea6de1d52b9996/Configuration | jq -r '[.Hooks[] | select(.Url | startswith("http://192.168.1.102:8012/webhook/jellyfin/"))] | "\(length) hooks"' 2>&1)"
  check jf.plugin-imdb '^Active ' "$(jf_plugin 'IMDb Ratings NG')"
  check jf.plugin-file-transformation '^Active 3\.' "$(jf_plugin 'File Transformation')"
  check jf.plugin-plugin-pages '^Active 3\.' "$(jf_plugin 'Plugin Pages')"
  check jf.plugin-home-sections '^Active 3\.' "$(jf_plugin 'Home Screen Sections')"
  check jf.home-sections-index '^plugin="Jellyfin\.Plugin\.HomeScreenSections"$' "$(curl -s -m 8 http://127.0.0.1:8096/web/index.html | grep -o 'plugin="Jellyfin\.Plugin\.HomeScreenSections"' | head -1)"
  check jf.empty-home-sections '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Empty home sections") | .Enabled] | first' 2>&1)"
  check jf.empty-home-sections-served '^[1-9]' "$(jf_js | grep -c 'data-hss-placeholder' 2>&1)"
  check jf.home-paging-end '^[1-9]' "$(jf_js | grep -c 'endPaging' 2>&1)"
  check jf.home-studio-cards '^2$' "$(jf_js | grep -o -e 'window.HssStudios = ' -e 'function openList' | sort -u | wc -l 2>&1)"
  check jf.upcoming-windows '^\[1,"Months",3,"Months","DD/MM/YYYY","\."\]$' "$(jf_api /Plugins/b8298e012697407ab44daa8dc795e850/Configuration | jq -c '[.Sonarr.UpcomingTimeframeValue,.Sonarr.UpcomingTimeframeUnit,.Radarr.UpcomingTimeframeValue,.Radarr.UpcomingTimeframeUnit,.DateFormat,.DateDelimiter]' 2>&1)"
  check jf.recently-watched-served '^3$' "$(jf_js | grep -o -E 'function (loadRecent|syncRecent|pickSeries)' | sort -u | wc -l)"
  check jf.recently-watched-api '^array$' "$(jf_api "/Items?userId=$(jf_api /Users | jq -r '.[0].Id')&Recursive=true&IsPlayed=true&SortBy=DatePlayed&SortOrder=Descending&IncludeItemTypes=Movie,Episode&Limit=1" | jq -r '.Items | type' 2>&1)"
  check jf.recently-watched-series '^number array$' "$(jf_api "/Items?userId=$(jf_api /Users | jq -r '.[0].Id')&Recursive=true&IncludeItemTypes=Series&Fields=RecursiveItemCount&Limit=1" | jq -r '.Items[0].UserData.UnplayedItemCount | type' 2>&1) $(jf_api "/Items?userId=$(jf_api /Users | jq -r '.[0].Id')&Recursive=true&IncludeItemTypes=Episode&IsPlayed=false&ExcludeLocationTypes=Virtual&ParentIndexNumber=0&EnableImages=false&EnableUserData=false&Limit=1" | jq -r '.Items | type' 2>&1)"
  check jf.home-discover-served '^3$' "$(jf_js | grep -o -E 'function (loadDiscover|syncDiscover|homeStyles)' | sort -u | wc -l)"
  check jf.home-networks '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Home networks") | .Enabled] | first' 2>&1)"
  check jf.home-layout '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Home layout") | .Enabled] | first' 2>&1)"
  check jf.home-layout-served '^3$' "$(jf_js | grep -o -E 'function (comingSoon|pickSeed|homeExts)' | sort -u | wc -l)"
  check jf.home-upcoming-pop '^true$' "$(jf_api /Plugins/f5a34f7b2e8a4e6aa7223a216a81b374/Configuration | jq -c '[.CustomJavaScripts[] | select(.Name == "Home upcoming") | .Enabled] | first' 2>&1)"
  check jf.studio-logos '^[1-9]' "$(jf_api '/Studios?Recursive=true&EnableImageTypes=Logo&ImageTypeLimit=1' | jq '[.Items[] | select(.ImageTags.Logo)] | length' 2>&1)"
  check jf.collection-ids-unit '^1$' "$(jf_user_systemctl cat jellyfin-studio-logos.service 2>&1 | grep -c '^ExecStart=.*/collection-ids.py$')"
  check jf.studio-logos-timer '^active$' "$(jf_user_systemctl is-active jellyfin-studio-logos.timer 2>&1)"
  check jf.studio-cards '^ok [1-9][0-9]* cards$' "$(python3 "$DIR/../../Jellyfin/scripts/studio-cards.py" --check 2>&1 | tail -1)"
  check jf.upcoming-cards-served '^2$' "$(jf_js | grep -o -E 'function upcoming(Series|Dates)' | sort -u | wc -l)"
  check jf.home-sections-config '^unchanged$' "$(python3 "$DIR/../../Jellyfin/scripts/home-sections.py" --dry-run 2>&1 | tail -1)"
  check jf.home-sections-locked '^\{"Enabled":true,"AllowUserOverride":false' "$(jf_api /HomeScreen/Meta | jq -c . 2>&1)"
  check jf.home-sections-users '^all [1-9][0-9]* users ok$' "$(python3 "$DIR/../../Jellyfin/scripts/home-sections.py" --check 2>&1 | tail -1)"
  check jf.home-settings-hidden '^[1-9]' "$(jf_js | grep -c 'hss-lock-style' 2>&1)"
  check jf.auto-collections '^0 libraries would change$' "$(python3 "$DIR/../../Jellyfin/scripts/library-options.py" --dry-run 2>&1 | tail -1)"
  check jf.night-tasks '^0 task\(s\) would change' "$(python3 "$DIR/../../Jellyfin/scripts/night-tasks.py" --dry-run 2>&1 | tail -1)"
  check jf.plugin-intro-skipper '^Active 12\.' "$(jf_plugin 'Intro Skipper')"
  check jf.intro-skipper-buttons-only '^\[false,false,false,false,true\]$' "$(jf_api /Plugins/c83d86bba1e04c35a113e2101cf4ee6b/Configuration | jq -c '[.AutoSkipIntro,.AutoSkipCredits,.UseFileTransformationPlugin,.AutoDetectIntros,.UpdateMediaSegments]' 2>&1)"
  check jf.intro-skipper-detect '^\[true,true,true,true,true,true\]$' "$(jf_api /Plugins/c83d86bba1e04c35a113e2101cf4ee6b/Configuration | jq -c '[.ScanIntroduction,.ScanCredits,.ScanRecap,.ScanPreview,.EnableSubtitleRecapDetection,.EnableSubtitlePreviewDetection]' 2>&1)"
  check jf.segment-provider '^true null$' "$(jf_api '/Libraries/AvailableOptions?libraryContentType=tvshows' | jq -c '[.MediaSegmentProviders[] | select(.Name == "Intro Skipper") | .DefaultEnabled] | first' 2>&1) $(jf_api /Library/VirtualFolders | jq -c '[.[] | select(.CollectionType == "tvshows" and .Name != "Trending shows") | .LibraryOptions.DisabledMediaSegmentProviders | index("Intro Skipper")] | first' 2>&1)"
  check jf.intro-skipper-night '^22:05 04:13$' "$(jf_api /ScheduledTasks | jq -r '[.[] | select(.Key == "IntroSkipperDetectSegmentsTask") | .Triggers[] | .TimeOfDayTicks / 600000000 | "\(. / 60 | floor | tostring | if length < 2 then "0" + . else . end):\(. % 60 | tostring | if length < 2 then "0" + . else . end)"] | join(" ")' 2>&1)"
  check jf.api-keys '^ok$' "$(jf_api /Auth/Keys | jq -r '[.Items[].AppName] as $k | if ($k | index("avatar-sync")) and ($k | index("Seerr")) and ($k | index("hss-popular-hook")) then "ok" else ($k | join(",")) end' 2>&1)"
  check jf.extra-hosts '^192\.168\.1\.2$' "$(docker exec jellyfin getent ahostsv4 sso.holy-grail.ch 2>&1 | awk 'NR==1{print $1}')"
  check jf.user-defaults-timer '^active$' "$(jf_user_systemctl is-active jellyfin-user-defaults.timer 2>&1)"
  check jf.user-defaults-config '^\["",true,"Smart"\]$' "$(python3 -c 'import importlib.util as u,json,sys;s=u.spec_from_file_location("m",sys.argv[1]);m=u.module_from_spec(s);s.loader.exec_module(m);d=m.DEFAULTS;print(json.dumps([d["AudioLanguagePreference"],d["PlayDefaultAudioTrack"],d["SubtitleMode"]],separators=(",",":")))' "$DIR/../../Jellyfin/scripts/user-defaults.py" 2>&1)"
  # Playback watch (Jellyfin README "Playback watch"): service up and its last successful /Sessions poll under 2 min old
  check jf.playback-watch '^active fresh$' "$(systemctl is-active playback-watch 2>&1) $(awk -v now="$(date +%s)" '/^jellyfin_playback_watch_last_poll_timestamp_seconds /{print (now - $2 < 120) ? "fresh" : "stale"}' "$(getent passwd "$(stat -c %U "$DIR")" | cut -d: -f6)/.local/state/jellyfin-playback/playback.prom" 2>&1)"
  check jf.playback-plays '^4$' "$(grep -c '^jellyfin_playback_plays_24h{method="\(direct\|remux\|audio\|video\)"} ' "$(getent passwd "$(stat -c %U "$DIR")" | cut -d: -f6)/.local/state/jellyfin-playback/playback.prom" 2>&1)"
  # Native TV Collections & Trending (Jellyfin README "Native TV")
  check jf.trending-library '^movies /config/trending/library false false \[\] \["Nfo"\]$' "$(jf_api /Library/VirtualFolders | jq -r '[.[] | select(.Name == "Trending items")][0] | "\(.CollectionType) \(.Locations[0]) \(.LibraryOptions.EnableRealtimeMonitor) \(.LibraryOptions.AutomaticallyAddToCollection) \([.LibraryOptions.TypeOptions[] | select(.Type == "Movie") | .MetadataFetchers][0] | tojson) \(.LibraryOptions.LocalMetadataReaderOrder | tojson)"' 2>&1)"
  check jf.trending-shows-library '^tvshows /config/trending/shows false false false \[\] \["Nfo"\] true$' "$(jf_api /Library/VirtualFolders | jq -r '[.[] | select(.Name == "Trending shows")][0] | "\(.CollectionType) \(.Locations[0]) \(.LibraryOptions.EnableRealtimeMonitor) \(.LibraryOptions.EnableTrickplayImageExtraction) \(.LibraryOptions.EnableChapterImageExtraction) \([.LibraryOptions.TypeOptions[].MetadataFetchers] | add | tojson) \(.LibraryOptions.LocalMetadataReaderOrder | tojson) \(.LibraryOptions.DisabledMediaSegmentProviders | index("Intro Skipper") != null)"' 2>&1)"
  check jf.trending-hidden '^all [1-9][0-9]* users hide Trending items and Trending shows$' "$(python3 "$DIR/../../Jellyfin/scripts/trending-setup.py" --check 2>&1 | tail -1)"
  check jf.trending-latest '^0 of [1-9][0-9]* users$' "$(n=0; t=0; for u in $(jf_api /Users | jq -r '.[].Id'); do t=$((t+1)); jf_api "/Items/Latest?userId=$u&Limit=200&Fields=Path&GroupItems=false" | jq -e '[.[] | select((.Path // "") | startswith("/config/trending"))] | length == 0' >/dev/null || n=$((n+1)); done; echo "$n of $t users")"
  check jf.trending-collections '^[2-9][0-9] ok$' "$(jf_api '/Items?Recursive=true&IncludeItemTypes=BoxSet&Tags=hss-trending&Fields=DisplayOrder,Tags&CollapseBoxSetItems=false' | jq -r '[.Items[] | select((.Tags // []) | index("hss-user-list") | not)] | [.[] | select(.DisplayOrder == "Default")] as $d | [.[] | select(.DisplayOrder == "SortName")] as $s | if ($d | length) >= 3 and ($d | length) <= 7 and ($d | all(.Name | test("^(Top .* · (Movies|Shows)|Coming soon)$"))) and (($d | length) + ($s | length) == length) then "\(length) ok" else "\(length) \($d | length) \($s | length) bad" end' 2>&1)"
  # own lists (Seerr Collections page, storage retention): one ordered BoxSet per published own list, none left behind, every saved Seerr list published
  check jf.user-collections '^ok [0-9]+$' "$(b=$(jf_api '/Items?Recursive=true&IncludeItemTypes=BoxSet&Tags=hss-user-list&Fields=DisplayOrder&CollapseBoxSetItems=false' | jq -r '"\(.Items | length) \([.Items[] | select(.DisplayOrder != "Default")] | length)"' 2>&1); l=$(jq '.user | length' /srv/appdata/jellyfin-popular/lists.json 2>&1); m=$(jq -n --slurpfile a /srv/appdata/seerr-collections/lists.json --slurpfile b /srv/appdata/jellyfin-popular/lists.json '([$a[0].lists[].id] - [$b[0].user[].id]) | length' 2>/dev/null || echo 0); [ "$b $m" = "$l 0 0" ] && echo "ok $l" || echo "published $l boxsets/unordered $b, saved lists not published $m")"
  check jf.user-lists-path '^active$' "$(jf_user_systemctl is-active jellyfin-user-lists.path 2>&1)"
  # parts of big seasons (README "Seasons and parts"): the beefy job watches the sidecar's queue
  check jf.chunks-path '^active$' "$(jf_user_systemctl is-active jellyfin-chunks.path 2>&1)"
  check jf.trending-collections-name '^Collections & Trending$' "$(jf_api /Library/VirtualFolders | jq -r '[.[] | select(.CollectionType == "boxsets") | .Name] | first' 2>&1)"
  check jf.trending-index '^fresh [1-9]' "$(python3 -c 'import json,sys,datetime as d;a=json.load(open(sys.argv[1]));print(("fresh" if d.datetime.now(d.timezone.utc)-d.datetime.fromisoformat(a["updated"])<d.timedelta(days=9) else "stale"),len(a["items"]))' /srv/appdata/jellyfin-popular/trending-index.json 2>&1)"
  check jf.trending-dirs '^ok ok ok$' "$(test -w /srv/appdata/jellyfin/trending/library && echo -n ok || echo -n no; echo -n ' '; test -w /srv/appdata/jellyfin/trending/shows && echo -n ok || echo -n no; echo -n ' '; test -s /srv/appdata/jellyfin/trending/clips/now.mp4 && echo ok || echo no)"
  # Coming soon date pills: every series in the coming list knows its next episode
  check jf.coming-episodes '^[0-9]+ series 0 without episode$' "$(jq -r '[.items[] | select(.kind == "tv")] | "\(length) series \([.[] | select((.s | type) != "number")] | length) without episode"' /srv/appdata/jellyfin-popular/coming-list.json 2>&1)"
  # Coming soon (TV lists) holds only what the web row shows: no film Radarr has already downloaded
  check jf.coming-not-downloaded '^[0-9]+ films 0 downloaded$' "$(python3 -c 'import json,re,sys,urllib.request as u;k=re.search(r"<ApiKey>([^<]+)<",open(sys.argv[1]).read()).group(1);own={m["tmdbId"] for m in json.load(u.urlopen(u.Request("http://127.0.0.1:7878/api/v3/movie",headers={"X-Api-Key":k}),timeout=30)) if m.get("hasFile")};c=[i["tmdb"] for i in json.load(open(sys.argv[2]))["items"] if i["kind"]=="movie"];print(len(c),"films",sum(t in own for t in c),"downloaded")' /srv/appdata/radarr/config.xml /srv/appdata/jellyfin-popular/coming-list.json 2>&1)"
  check jf.trending-originals '^ok [0-9]+ missing 0$' "$(python3 -c 'import json,sys,pathlib as p;s=json.load(open(sys.argv[1])).get("real",{});d=p.Path(sys.argv[2]);print("ok",len(s),"missing",sum(not (d/(i+".jpg")).is_file() or not (d/(i+".badged")).is_file() for i in s))' "$(getent passwd "$(stat -c %U "$DIR")" | cut -d: -f6)/.local/state/jellyfin-trending.json" /srv/appdata/jellyfin/trending/originals 2>&1)"
  # placeholders (sample) serve a Primary and a Thumb with the Not downloaded yet band, owned titles a Primary without it
  check jf.trending-band '^band ok: placeholders [1-9][0-9]*/[0-9]+, thumbs [0-9]+/[0-9]+, no Download pill [0-9]+/[0-9]+, real items clean [0-9]+/[0-9]+$' "$(python3 "$DIR/../../Jellyfin/scripts/trending.py" --check-band 2>&1 | tail -1)"
  # TMDB's primary poster instead of Jellyfin's pick (Drive as the sample), applied nightly before trending.py
  check jf.tmdb-primary-poster '^primary ok movie/64690 /' "$(python3 "$DIR/../../Jellyfin/scripts/tmdb-posters.py" --check 2>&1 | tail -1)"
  check jf.tmdb-posters-nightly '^1$' "$(grep -c '^ExecStart=-.*/tmdb-posters.py$' $USER_HOME/.config/systemd/user/jellyfin-popular.service 2>&1)"
  # film-only lists carry an order file, lists with a series none (Moonfin shows their seasons as cards otherwise)
  check jf.moonfin-collection-order '^[1-9][0-9]* users [1-9][0-9]* lists missing 0 extra 0$' "$(u=$(jf_api /Users | jq -r '.[] | select(.Policy.IsDisabled | not) | .Id' | tr -d -); a=$(echo "$u" | head -1); c=$(jf_api '/Items?Recursive=true&IncludeItemTypes=BoxSet&Fields=Tags&CollapseBoxSetItems=false' | jq -r '.Items[] | select(.Tags | index("hss-trending") or index("hss-hidden-gems")) | .Id' | tr -d -); m=0; x=0; for b in $c; do n=$(jf_api "/Items?ParentId=$b&userId=$a&IncludeItemTypes=Series&Recursive=false&Limit=0" | jq -r .TotalRecordCount); for k in $u; do f="/srv/appdata/jellyfin/data/plugins/configurations/Moonfin/collections/$k/$b.json"; if [ "$n" = 0 ]; then [ -s "$f" ] || m=$((m+1)); else [ -e "$f" ] && x=$((x+1)); fi; done; done; echo "$(echo "$u" | grep -c .) users $(echo "$c" | grep -c .) lists missing $m extra $x")"
  check jf.trending-hide-served '^[1-9]' "$(jf_js | grep -c 'window.HssTrendingHide = ' 2>&1)"
  check jf.trending-path '^active$' "$(jf_user_systemctl is-active jellyfin-trending.path 2>&1)"
  check jf.trending-webhook '^ok$' "$(python3 "$DIR/../../Jellyfin/scripts/trending-webhook.py" check 2>&1)"
  check jf.trending-unwatched '^[0-9]+ placeholders played' "$(python3 "$DIR/../../Jellyfin/scripts/trending-unwatched.py" --check 2>&1 | tail -1)"
  GEMS=$(jf_api '/Items?Recursive=true&IncludeItemTypes=BoxSet&Tags=hss-hidden-gems&Fields=DisplayOrder&EnableImages=false')
  GEMS_ADMIN=$(jf_api /Users | jq -r '[.[] | select(.Policy.IsAdministrator)][0].Id' 2>&1)
  check jf.hidden-gems '^1 Hidden Gems Default [1-9][0-9]*$' "$(echo "$GEMS" | jq -r '"\(.Items | length) \([.Items[] | "\(.Name) \(.DisplayOrder)"] | join(","))"' 2>&1) $(jf_api "/Items?ParentId=$(echo "$GEMS" | jq -r '.Items[0].Id' 2>&1)&userId=$GEMS_ADMIN&Limit=0" | jq -r '.TotalRecordCount' 2>&1)"
  # Moonbase (Moonfin apps): Seerr = our facade, the Similar override and the push relay stay off; left nav and the list rows are the defaults
  check jf.plugin-moonbase '^Active 3\.[0-2]\.' "$(jf_plugin 'Moonbase')"
  check jf.moonbase-config '^\[true,"http://jellyfin-popular:8099",false,"","left",true,false,true,true,true,true\]$' "$(jf_api /Plugins/8c5d0e914f2a4b6d9e3f1a7c8d9e0f2b/Configuration | jq -c '[.SeerrEnabled,.SeerrUrl,.RecommendationsProviderEnabled,.PushRelayUrl,.DefaultUserSettings.navbarPosition,([.DefaultUserSettings.homeSections[]? | select(.kind == "pluginDynamic")] | length > 0),.DefaultUserSettings.mergeContinueWatchingNextUp,.DefaultUserSettings.displaySeerrRows,.DefaultUserSettings.mediaBarAutoAdvance,.DefaultUserSettings.displayStudiosRows,(.DefaultUserSettings.studiosRowSelectedIds // "" | length > 0)]' 2>&1)"
  check jf.moonbase-order '^recentlyAdded playlistOrder$' "$(jf_api /Plugins/8c5d0e914f2a4b6d9e3f1a7c8d9e0f2b/Configuration | jq -r '[.DefaultUserSettings.mediaBarSourceType,.DefaultUserSettings.collectionsRowSortBy] | join(" ")' 2>&1)"
  check jf.moonbase-nav '^false true true$' "$(jf_api /Plugins/8c5d0e914f2a4b6d9e3f1a7c8d9e0f2b/Configuration | jq -r '[.DefaultUserSettings.showSeerrButton,.DefaultUserSettings.seerrEnabled,.DefaultUserSettings.displaySeerrRows] | map(tostring) | join(" ")' 2>&1)"
  # Region rows: sets ≥ 4 titles, at most 6, in the web entry "Home regions" and the Moonfin default layout
  check jf.region-rows '^ok [1-6] rows$' "$(python3 "$DIR/../../Jellyfin/scripts/region-rows.py" --check 2>&1 | tail -1)"
  check jf.media-bar '^ok [0-9]+ users$' "$(python3 "$DIR/../../Jellyfin/scripts/media-bar.py" --check 2>&1 | tail -1)"
  check jf.media-bar-timer '^active$' "$(jf_user_systemctl is-active jellyfin-media-bar.timer 2>&1)"
  # Phone lists (per-user home rows of the Moonfin phone apps): sets, blocks and rows in step; units on; the hook can record what it sent
  check jf.phone-lists '^ok [0-9]+ users$' "$(python3 "$DIR/../../Jellyfin/scripts/phone-lists.py" --check 2>&1 | tail -1)"
  check jf.phone-lists-units '^active active$' "$(jf_user_systemctl is-active jellyfin-phone-lists.path jellyfin-phone-lists.timer 2>&1 | xargs)"
  check jf.popular-phone-sent '^writable$' "$(docker exec jellyfin-popular sh -c 'test -w /phone && { test ! -e /phone/sent.jsonl || test -w /phone/sent.jsonl; } && echo writable' 2>&1)"
  # Phone conversion (Movie-Downloads phone-fetch.py convert) runs the Jellyfin image's ffmpeg: its path and the Quick Sync HEVC encoder are still there
  check jf.phone-convert-ffmpeg '^1$' "$(docker run --rm --network none --entrypoint /usr/lib/jellyfin-ffmpeg/ffmpeg "$(docker inspect jellyfin --format '{{.Config.Image}}')" -hide_banner -encoders 2>&1 | grep -c ' hevc_qsv ')"
  # Own conversions (Movie-Downloads upscale.py) run libplacebo on Vulkan in this image as Jellyfin's uid: one test frame upscaled to 2160p
  check jf.upscale-libplacebo '^ok$' "$(docker run --rm --network none --user 65108:1100 --group-add "$(getent group render | cut -d: -f3)" --device /dev/dri --cap-drop ALL --entrypoint /usr/lib/jellyfin-ffmpeg/ffmpeg "$(docker inspect jellyfin --format '{{.Config.Image}}')" -v error -init_hw_device vulkan -f lavfi -i testsrc2=s=720x576:d=1 -vf 'hwupload,libplacebo=w=3840:h=2160:upscaler=ewa_lanczossharp:format=yuv420p,hwdownload,format=yuv420p' -frames:v 1 -f null - >/dev/null 2>&1 && echo ok || echo failed)"
  # Movie-Downloads' library check runs ffprobe with nice and ionice in a throw-away container of this image
  check jf.library-check-ffprobe '^ok 2$' "$(docker run --rm --network none --entrypoint sh "$(docker inspect jellyfin --format '{{.Config.Image}}')" -c 'test -x /usr/lib/jellyfin-ffmpeg/ffprobe && echo ok || echo missing; for c in nice ionice; do command -v $c; done | wc -l' 2>&1 | xargs)"
  # Franchise BoxSets (own TMDB id): every member's TmdbCollection is the set's id (LOTR had the "Making of" collection 1173608, fixed 2026-10-30)
  check jf.franchise-collection-ids '^[1-9][0-9]* sets, 0 members of another franchise$' "$(u=$(jf_api /Users | jq -r '[.[] | select(.Policy.IsAdministrator)][0].Id'); jf_api '/Items?IncludeItemTypes=BoxSet&Recursive=true&Fields=ProviderIds' | jq -r '.Items[] | select(.ProviderIds.Tmdb) | "\(.Id) \(.ProviderIds.Tmdb)"' | while read -r id t; do jf_api "/Users/$u/Items?ParentId=$id&Fields=ProviderIds" | jq --arg t "$t" '[.Items[] | .ProviderIds.TmdbCollection // empty | select(. != $t)] | length'; done | awk '{n++; b += $1} END {print n " sets, " b " members of another franchise"}' 2>&1)"
fi
if want popular jellyfin; then
  POP=http://127.0.0.1:8097/hss-popular
  POP_POST=(-s -o /dev/null -w '%{http_code}' -m 8 -X POST -H 'Content-Type: application/json' -d '{"id":"x"}')
  check jf.popular-health '^\{"ok": true\}$' "$(curl -s -m 5 "$POP/health" 2>&1)"
  check jf.popular-hardening '^65128:65128 true \[ALL\]$' "$(docker inspect -f '{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}' jellyfin-popular 2>&1)"
  check jf.popular-refusals '^401 403 401$' "$(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' "$POP/request") $(curl "${POP_POST[@]}" -H 'Origin: https://evil.example.com' "$POP/request") $(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' -H "X-Emby-Token: $(cat "$DIR/../../Jellyfin/secrets/api-key")" "$POP/request")"
  # Converted-download notice (fastpi router jellyfin-converted-download-block): always 403, the URL (ApiKey) is never logged
  check jf.popular-download-blocked '^403 0$' "$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$POP/download-blocked?ApiKey=checkcheckcheckcheck0000&Static=false&DeviceId=check-no-such-device") $(sleep 1; docker logs --since 30s jellyfin-popular 2>&1 | grep -c checkcheckcheckcheck0000)"
  check jf.popular-phone-download '^302 hssPhone=1 writable$' "$(curl -s -o /dev/null -m 5 -w '%{http_code} %{redirect_url}' "http://127.0.0.1:8097/Items/00000000000000000000000000000000/Download" | sed 's|http.*[?&]\(hssPhone=1\)$|\1|') $(docker exec jellyfin-popular sh -c 'test -w /phone/requests && echo writable' 2>&1)"
  # Smaller-quality downloads (README "Phone versions", fastpi rewrites /Videos/<id>/stream?Static=false to /hss-popular/converted/<id>): no valid token = the old 403, a TV = 503, the ApiKey is never logged
  check jf.popular-converted-download '^403 503 0$' "$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$POP/converted/00000000000000000000000000000000?ApiKey=checkcheckcheckcheck0001&Static=false&DeviceId=check-no-such-device") $(curl -s -o /dev/null -w '%{http_code}' -m 5 -H 'Authorization: MediaBrowser Client="Moonfin for Android TV", Device="check", DeviceId="check-no-such-device", Version="1"' "$POP/converted/00000000000000000000000000000000?Static=false") $(sleep 1; docker logs --since 30s jellyfin-popular 2>&1 | grep -c checkcheckcheckcheck0001)"
  # TV clients' Original download (README "TV downloads off"): refused 503 by the client name alone
  check jf.popular-tv-download '^503$' "$(curl -s -o /dev/null -m 5 -w '%{http_code}' -H 'Authorization: MediaBrowser Client="Moonfin for Android TV", Device="check", DeviceId="check-no-such-device", Version="1"' "http://127.0.0.1:8097/Items/00000000000000000000000000000000/Download")"
  # Desktop downloads (README "Desktop downloads"): the full-file / phone-version choice needs the caller's own token and the Jellyfin Origin
  check jf.popular-download-choice '^401 403 401$' "$(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' "$POP/download-choice") $(curl "${POP_POST[@]}" -H 'Origin: https://evil.example.com' "$POP/download-choice") $(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' -H "X-Emby-Token: $(cat "$DIR/../../Jellyfin/secrets/api-key")" "$POP/download-choice")"
  # Code for TV (one-time Seerr facade sign-in code): only the caller's own token, browser Origin only
  check jf.popular-tv-code-refusals '^401 403 401$' "$(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' "$POP/tv-code") $(curl "${POP_POST[@]}" -H 'Origin: https://evil.example.com' "$POP/tv-code") $(curl "${POP_POST[@]}" -H 'Origin: https://jellyfin.holy-grail.ch' -H "X-Emby-Token: $(cat "$DIR/../../Jellyfin/secrets/api-key")" "$POP/tv-code")"
  # parts of big seasons: the sidecar writes their queue (and has no Sonarr key)
  check jf.popular-chunks-queue '^writable no-sonarr-key$' "$(docker exec jellyfin-popular sh -c 'test -w /chunks && echo -n writable; ls /run/secrets/popular | grep -qi sonarr && echo " sonarr-key" || echo " no-sonarr-key"' 2>&1)"
  check jf.popular-allow-list '^fresh [1-9]' "$(python3 -c 'import json,sys,datetime as d;a=json.load(open(sys.argv[1]));print(("fresh" if d.datetime.now()-d.datetime.fromisoformat(a["updated"])<d.timedelta(days=9) else "stale"),len(a["entries"]))' /srv/appdata/jellyfin-popular/allow.json 2>&1)"
  check jf.popular-state-db '^facade_users rejects requests sessions user_requests$' "$(docker exec jellyfin-popular python3 -c 'import sqlite3; print(*sorted(r[0] for r in sqlite3.connect("file:/state/state.db?mode=ro", uri=True).execute("select name from sqlite_master where type = ?", ("table",))))' 2>&1)"
  check jf.popular-origins-export '^object 644 [1-9]' "$(jq -r '.requests|type' /srv/appdata/jellyfin-popular-export/origins.json 2>&1) $(stat -c %a /srv/appdata/jellyfin-popular-export/origins.json 2>&1) $(jq '.requests|length' /srv/appdata/jellyfin-popular-export/origins.json 2>&1)"
  # Request attribution: every human Seerr user is reached through its Jellyfin link or the Holy Grail sign-in subject, never only by name; identity.json in sync
  check jf.identity-map '^ok [1-9][0-9]* users$' "$(python3 "$DIR/../../Jellyfin/scripts/identity-map.py" --check 2>&1 | tail -1)"
  check jf.identity-timer '^active$' "$(jf_user_systemctl is-active jellyfin-identity.timer 2>&1)"
  check jf.popular-served '^[1-9][0-9]* [1-9]' "$(jf_js | grep -c 'window.HssPopular = ' 2>&1) $(jf_js | grep -c 'hssPopularNav' 2>&1)"
  # Web: placeholder cards carry the "Not downloaded yet" band; automatic list collections hidden, the household's own lists (HssTrendingHide.user) shown
  check jf.web-band-collections '^[1-9][0-9]* [1-9][0-9]* [1-9][0-9]* [1-9][0-9]*$' "$(js=$(jf_js 2>&1); echo "$(grep -c '.hssTopBand {' <<<"$js") $(grep -c 'function routeId' <<<"$js") $(grep -cF 'return !own[i]' <<<"$js") $(grep -cF '"user": [' <<<"$js")")"
  # Details overlay: answers only signed-in users (an API key has no user), sidecars written by popular.py and upcoming-popularity.py
  check jf.popular-details-refusals '^401 401$' "$(curl -s -o /dev/null -w '%{http_code}' -m 8 "$POP/details?id=x") $(curl -s -o /dev/null -w '%{http_code}' -m 8 -H "X-Emby-Token: $(cat "$DIR/../../Jellyfin/secrets/api-key")" "$POP/details?id=x")"
  # Popular tabs (README "Popular movies and shows"): one file per page and tab, served only to signed-in users
  check jf.popular-tabs-refusals '^401 401$' "$(curl -s -o /dev/null -w '%{http_code}' -m 8 "$POP/tabs?kind=movie&tab=popular") $(curl -s -o /dev/null -w '%{http_code}' -m 8 -H "X-Emby-Token: $(cat "$DIR/../../Jellyfin/secrets/api-key")" "$POP/tabs?kind=movie&tab=popular")"
  check jf.popular-tabs-files '^fresh 6$' "$(python3 -c 'import json,sys,datetime as d;a=[json.load(open(f)) for f in sys.argv[1:]];print("fresh" if all(d.datetime.now()-d.datetime.fromisoformat(x["updated"])<d.timedelta(days=9) and x["rows"] for x in a) else "stale",len(a))' /srv/appdata/jellyfin-popular/tabs-{movie,tv}-{popular,classics,intriguing}.json 2>&1)"
  check jf.popular-details-sidecars '^fresh [1-9][0-9]* fresh [0-9]+$' "$(python3 -c 'import json,sys,datetime as d;print(*[("fresh" if d.datetime.now()-d.datetime.fromisoformat(a["updated"])<d.timedelta(days=9) else "stale")+" "+str(len(a["entries"])) for a in map(lambda f: json.load(open(f)), sys.argv[1:])])' /srv/appdata/jellyfin-popular/details.json /srv/appdata/jellyfin-popular/coming.json 2>&1)"
  check jf.details-served '^[1-9][0-9]* [1-9]' "$(jf_js | grep -c 'HssDetails = api' 2>&1) $(jf_js | grep -c 'window.HssUpcomingInfo = ' 2>&1)"
  # Play on TV everywhere: Top 10 card icon, menu + PlayNow, native placements (details, cards, rows, player), Authorization header (X-Emby-Token is refused here)
  check jf.play-on-tv-served '^[1-9][0-9]* [1-9][0-9]* [1-9][0-9]* [1-9][0-9]* [1-9]' "$(jf_js | grep -c 'P.cardIcon(doc' 2>&1) $(jf_js | grep -c 'win.HssPlayTv = Object.assign' 2>&1) $(jf_js | grep -c 'Sessions/" + encodeURIComponent(sessionId) + "/Playing' 2>&1) $(jf_js | grep -c 'hssDetailTv' 2>&1) $(jf_js | grep -c 'MediaBrowser Token=' 2>&1)"
  # Remove from Continue watching: served script, and live on the canary only: the position write drops it from Resume, nothing else changes, Next Up keeps the series, undo restores
  check jf.continue-remove-served '^[1-9][0-9]* [1-9]' "$(jf_js | grep -c 'window.HssContinueRemove = start(window)' 2>&1) $(jf_js | grep -c 'PlaybackPositionTicks: ticks' 2>&1)"
  check jf.continue-remove-api '^ok ' "$(python3 "$DIR/../../Jellyfin/scripts/continue-remove-check.py" 2>&1 | tail -1)"
  check jf.popular-home-slot '^[1-9]' "$(jf_js | grep -c 'HssExtraRows' 2>&1)"
  # Jellyfin calls pause() on every .itemsContainer of the home tab: a plain one of ours breaks every route change away from home.
  check jf.home-pause-safe '^[1-9][0-9]* 0$' "$(jf_js | grep -c 'function pausable' 2>&1) $(jf_js | grep -c 'class=\"itemsContainer hssTopScroll' 2>&1)"
  # the hook listener (8098) is internal only: a wrong secret inside the container gives 403, the public path 404
  check jf.popular-hook-refusals '^403 404$' "$(docker exec jellyfin-popular python3 -c 'import urllib.request as u,urllib.error as e
try: u.urlopen(u.Request("http://127.0.0.1:8098/hook/x", b"{}", method="POST"), timeout=5)
except e.HTTPError as x: print(x.code, end="")' 2>&1) $(curl "${POP_POST[@]}" https://jellyfin.holy-grail.ch/hss-popular/hook/x)"
  # Seerr facade for Moonfin (8099): internal only, so every check runs inside the container
  FACADE_PY='import urllib.request as u,urllib.error as e,json
def c(m,p,h={}):
 try: return u.urlopen(u.Request("http://127.0.0.1:8099/api/v1/"+p,b"{}" if m=="POST" else None,h,method=m),timeout=5)
 except e.HTTPError as x: return x'
  check jf.facade-status '^200 true$' "$(docker exec jellyfin-popular python3 -c "$FACADE_PY
r=c('GET','status')
print(r.status, json.dumps('version' in json.load(r)))" 2>&1)"
  check jf.facade-public '^false false$' "$(docker exec jellyfin-popular python3 -c "$FACADE_PY
d=json.load(c('GET','settings/public'))
print(json.dumps(d['movie4kEnabled']), json.dumps(d['series4kEnabled']))" 2>&1)"
  check jf.facade-refusals '^403 403 401 404 401 403$' "$(docker exec jellyfin-popular python3 -c "$FACADE_PY
print(c('GET','auth/me').code, c('GET','auth/me',{'Cookie':'connect.sid=s%3Aforged.sig'}).code, c('POST','auth/jellyfin').code, c('GET','settings/radarr').code, c('GET','service/radarr').code, c('DELETE','request/1').code)" 2>&1)"
  # owned films carry no TMDB collection, so Moonfin adopts no franchise for a list BoxSet
  check jf.facade-owned-collection '^\[4, 5\] True$' "$(docker exec -w /app jellyfin-popular python3 -c 'import facade; print(sorted(facade.OWNED_MEDIA), bool(facade.MOVIE_RE.fullmatch("movie/121")))' 2>&1)"
  # a title search hides titles already in the library (status 5); an IMDb id lookup keeps them
  check jf.facade-search-available '^\[4\] 1 2$' "$(docker exec -w /app jellyfin-popular python3 -c 'import facade; p={"results":[{"id":5,"mediaInfo":{"status":5}},{"id":4,"mediaInfo":{"status":4}}],"totalResults":2}; a=facade.without_available(p,"query=drive&page=1"); b=facade.without_available(p,"query=tt1&page=1"); print([r["id"] for r in a["results"]], a["totalResults"], len(b["results"]))' 2>&1)"
  check jf.facade-unpublished '^0$' "$(docker inspect -f '{{json .NetworkSettings.Ports}}' jellyfin-popular 2>&1 | grep -c 8099)"
  check jf.facade-secret '^600 65128$' "$(stat -c '%a %u' "$DIR/../../Jellyfin/secrets/popular/facade.secret" 2>&1)"
  check jf.popular-timer '^active$' "$(jf_user_systemctl is-active jellyfin-popular.timer 2>&1)"
  # fastpi Traefik route jellyfin.holy-grail.ch/hss-popular/ (HomeLab-FastPi Docker/Traefik/traefik/dynamic/jellyfin-popular.yml)
  check jf.popular-route '^\{"ok": true\} 200$' "$(curl -s -m 10 -w ' %{http_code}' https://jellyfin.holy-grail.ch/hss-popular/health 2>&1)"
fi
