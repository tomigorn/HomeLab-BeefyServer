#!/usr/bin/env bash
# The parts of the language policy (README "Languages") that Recyclarr cannot
# express, applied through the apps' APIs. Idempotent: re-run after a rebuild, after
# editing languages.tsv, or after adding subs-<language>/audio-<language> tags to existing titles.
#   ~/Projects/Docker/Movie-Downloads/scripts/language-policy.sh
#
# Radarr + Sonarr: custom formats "Language: Original + English" and "Extra audio: <language>", scored by
#   language_formats.py (README "Release scoring"), one `lang-xx` tag per language and
#   an auto-tagging rule that sets it from the title's original language.
#   English-original titles on the main 4K profile and on Any quality move to their
#   "- English original" twins, others move back; titles added later get the same
#   move (plus old/niche -> Any quality) on add from the Connect script
#   language-policy-hook.sh, which this script registers.
#   Per-request tags from languages.tsv: `audio-<language>` (tag-scoped release profile: the
#   release name must name that language) and `subs-<language>` (the hook turns them into
#   one `bz-<codes>` tag + Bazarr profile; `lang-xx` is not set while one is present).
#   `audio-swiss-german` also moves the title to the Swiss German profile (hook, Radarr and Sonarr).
#   Radarr: every profile language Any (the custom formats reject a release without the original audio; `Language: Not Original (sound film)` exempts silent films). Sonarr profiles have none.
#   Sonarr: series from before 1930 move to the silent profile ("... - silent film", no original-audio reject), later ones back to Any quality (README "Silent films").
#   `old-rare`: every title on Any quality (or its twin) gets it, every other title loses it (hook, README "Old and rare titles").
# Bazarr: one subtitle profile per language ("English + German + <Language>",
#   bound to the `lang-xx` tag), tag-based profile selection, OpenSubtitles.com
#   without AI/machine translations, enabled languages en, de, languages.tsv and pgs-subtitles' bazarr-languages.txt, every new subtitle synced to the original-language audio (frame-rate fix on); its API key goes to secrets/hook/ for the hook.
set -euo pipefail

H=${H:-127.0.0.1}
RK=$(grep -oP '(?<=<ApiKey>)[^<]+' /srv/appdata/radarr/config.xml)
SK=$(grep -oP '(?<=<ApiKey>)[^<]+' /srv/appdata/sonarr/config.xml)
BK=$(grep -oP '(?<=apikey: ).*' /srv/appdata/bazarr/config/config.yaml | head -1)

HERE=$(cd "$(dirname "$0")" && pwd)
TSV=$HERE/languages.tsv
# Bazarr code2 -> Radarr/Sonarr language name, every language with subtitles in languages.tsv.
# English and German are in every profile and need no tag.
LANGS=$(awk -F'\t' '!/^#/ && $4 == "yes" {printf "%s:%s ", $1, $2}' "$TSV")
LF=$HERE/language_formats.py
CF_NAME="Language: Original + English"
PROBLEMS=0
ENG_SUFFIX=" - English original"
ANY="4K preferred · older versions allowed"
SILENT="$ANY - silent film"
SILENT_BEFORE=1930
SWISS="Swiss German (Mundart) only - any quality"
HOOK_NAME="Language policy"
HOOK_PATH=/scripts/language-policy-hook.sh
GUARD_NAME="Wrong-film guard"
GUARD_PATH=/scripts/grab-guard.sh
WIPE_NAME="Title wipe"
WIPE_PATH=/scripts/title-wipe-hook.sh
OA_NAME="Original audio"
OA_PATH=/scripts/original-audio-hook.sh
SS_NAME="Seerr sync"
SS_PATH=/scripts/seerr-sync-hook.sh
DN_NAME="Download now: first download only"
DN_PATH=/scripts/download-now-hook.sh

api() { # api <radarr|sonarr> <path> [curl args...]
  local app=$1 path=$2; shift 2
  local key port; case $app in radarr) key=$RK; port=7878;; sonarr) key=$SK; port=8989;; esac
  curl -sf -H @<(printf 'X-Api-Key: %s\n' "$key") -H 'Content-Type: application/json' "http://$H:$port/api/v3$path" "$@"
}
py() { python3 -c "$@"; }

for app in radarr sonarr; do
  echo "== $app"
  # Native language formats (scripts/language_formats.py, README "Release scoring"): "Language: Original + English"
  # (English, the original and a language other than the original present, so an English-original release with only
  # English audio does not match) and one "Extra audio: <language>" per app language except English and German.
  EXISTING=$(api $app /customformat | py 'import json,sys; print(json.dumps({c["name"]:c["id"] for c in json.load(sys.stdin)}))')
  IDS={}
  while IFS= read -r CF; do
    name=$(py 'import json,sys; print(json.loads(sys.argv[1])["name"])' "$CF")
    CF_ID=$(py 'import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2], ""))' "$EXISTING" "$name")
    if [ -n "$CF_ID" ]; then
      api $app "/customformat/$CF_ID" -X PUT -d "$(py 'import json,sys; d=json.loads(sys.argv[1]); d["id"]=int(sys.argv[2]); print(json.dumps(d))' "$CF" "$CF_ID")" >/dev/null
    else
      CF_ID=$(api $app /customformat -X POST -d "$CF" | py 'import json,sys; print(json.load(sys.stdin)["id"])')
    fi
    IDS=$(py 'import json,sys; d=json.loads(sys.argv[1]); d[sys.argv[2]]=int(sys.argv[3]); print(json.dumps(d))' "$IDS" "$name" "$CF_ID")
  done < <(api $app /language | python3 "$LF" formats | py 'import json,sys; [print(json.dumps(f)) for f in json.load(sys.stdin)]')
  echo "   custom formats: $CF_NAME + $(py 'import json,sys; print(len(json.loads(sys.argv[1]))-1)' "$IDS") x Extra audio"

  # Their scores in every profile (language_formats.py): 0 in the English-original twins for Original + English, own scale in the Swiss German one.
  for PID in $(api $app /qualityprofile | py 'import json,sys; print(" ".join(str(p["id"]) for p in json.load(sys.stdin)))'); do
    P=$(api $app "/qualityprofile/$PID" | python3 "$LF" profile "$IDS") || PROBLEMS=1
    echo "$P" | api $app "/qualityprofile/$PID" -X PUT -d @- | py 'import json,sys
p=json.load(sys.stdin); ids=json.loads(sys.argv[1]); s={f["format"]:f["score"] for f in p["formatItems"]}
print("   profile", p["name"], "->", sys.argv[2], s[ids[sys.argv[2]]], "| extras", sorted({s[i] for n,i in ids.items() if n!=sys.argv[2]}), "| min upgrade step", p["minUpgradeFormatScore"])' "$IDS" "$CF_NAME"
  done

  # English originals on the main 4K profile and on Any quality -> their English-original twins, and back.
  case $app in radarr) MAIN="4K HDR - UHD Bluray + WEB (1080p fallback)"; kind=movie; ids=movieIds;; sonarr) MAIN="4K HDR - WEB-2160p (1080p fallback)"; kind=series; ids=seriesIds;; esac
  for BASE in "$MAIN" "$ANY"; do
    read -r MID EID < <(api $app /qualityprofile | py 'import json,sys; n={p["name"]:p["id"] for p in json.load(sys.stdin)}; print(n[sys.argv[1]], n[sys.argv[1]+sys.argv[2]])' "$BASE" "$ENG_SUFFIX")
    read -r TO_ENG TO_MAIN < <(api $app "/$kind" | py 'import json,sys
items=json.load(sys.stdin); m,e=int(sys.argv[1]),int(sys.argv[2])
eng=lambda t: (t.get("originalLanguage") or {}).get("name")=="English"
print(",".join(str(t["id"]) for t in items if t["qualityProfileId"]==m and eng(t)) or "-", ",".join(str(t["id"]) for t in items if t["qualityProfileId"]==e and not eng(t)) or "-")' "$MID" "$EID")
    [ "$TO_ENG" = - ] || api $app "/$kind/editor" -X PUT -d "{\"$ids\":[$TO_ENG],\"qualityProfileId\":$EID}" >/dev/null
    [ "$TO_MAIN" = - ] || api $app "/$kind/editor" -X PUT -d "{\"$ids\":[$TO_MAIN],\"qualityProfileId\":$MID}" >/dev/null
    echo "   English original -> profile $EID: ${TO_ENG/-/none}; back to $MID: ${TO_MAIN/-/none}"
  done

  # Profile language Any (Radarr; Recyclarr puts the guide's Original back when it updates a profile): the custom formats do the original-audio rule, so a Swiss German dub
  # on the Swiss German profile and a silent film with English intertitles (`Language: Not Original (sound film)` needs 1930 on) are not rejected by the profile. Sonarr profiles have no language.
  SID=$(api $app /qualityprofile | py 'import json,sys; r=[p["id"] for p in json.load(sys.stdin) if p["name"]==sys.argv[1]]; print(r[0] if r else "")' "$SWISS")
  [ -n "$SID" ] || echo "   profile '$SWISS' missing: run the Recyclarr sync first" >&2
  for PID in $(api $app /qualityprofile | py 'import json,sys; print(" ".join(str(p["id"]) for p in json.load(sys.stdin) if "language" in p))'); do
    api $app "/qualityprofile/$PID" | py 'import json,sys; p=json.load(sys.stdin); p["language"]={"id":-1,"name":"Any"}; print(json.dumps(p))' | api $app "/qualityprofile/$PID" -X PUT -d @- | py 'import json,sys; p=json.load(sys.stdin); print("   profile", p["name"], "language", p["language"]["name"], "min score", p["minFormatScore"])'
  done

  # Silent series (Sonarr; Radarr's reject reads the film's year): before 1930 on main/Any or their twins -> the silent profile; 1930 or later on it -> Any quality.
  if [ $app = sonarr ]; then
    read -r QID AQID FAMILY < <(api sonarr /qualityprofile | py 'import json,sys; n={p["name"]:p["id"] for p in json.load(sys.stdin)}; print(*(n.get(x, 0) for x in sys.argv[1:]))' "$SILENT" "$ANY" "$MAIN" "$MAIN$ENG_SUFFIX" "$ANY" "$ANY$ENG_SUFFIX")
    read -r TO_SILENT TO_ANY < <(api sonarr /series | py 'import json,sys
q, before = int(sys.argv[1]), int(sys.argv[2]); fam = set(map(int, sys.argv[3:])) - {0}
silent = lambda t: 0 < (t.get("year") or 0) < before
items = json.load(sys.stdin)
print(",".join(str(t["id"]) for t in items if q and t["qualityProfileId"] in fam and silent(t)) or "-", ",".join(str(t["id"]) for t in items if q and t["qualityProfileId"] == q and not silent(t)) or "-")' "$QID" "$SILENT_BEFORE" $FAMILY)
    if [ "$QID" = 0 ]; then
      echo "   profile '$SILENT' missing: run the Recyclarr sync first" >&2
    else
      [ "$TO_SILENT" = - ] || api sonarr /series/editor -X PUT -d "{\"seriesIds\":[$TO_SILENT],\"qualityProfileId\":$QID}" >/dev/null
      [ "$TO_ANY" = - ] || api sonarr /series/editor -X PUT -d "{\"seriesIds\":[$TO_ANY],\"qualityProfileId\":$AQID}" >/dev/null
      echo "   silent (before $SILENT_BEFORE) -> profile $QID: ${TO_SILENT/-/none}; back to $AQID: ${TO_ANY/-/none}"
    fi
  fi

  # The same move for every title added from now on, before its first search:
  # Connect "Custom Script" on add, running scripts/language-policy-hook.sh.
  # Radarr and Sonarr also get the wrong-film guard on grab (scripts/grab-guard.sh) and the title-wipe recorder on grab/import (scripts/title-wipe-hook.sh) and the original-audio queue on import/upgrade (scripts/original-audio-hook.sh) and the download-now removal on import/upgrade (scripts/download-now-hook.sh) and the Seerr availability queue on import/upgrade/rename (scripts/seerr-sync-hook.sh).
  connect() { # connect <app> <name> <on-event fields, comma-separated> <script path>
    local nid note
    nid=$(api $1 /notification | py 'import json,sys; r=[n["id"] for n in json.load(sys.stdin) if n["name"]==sys.argv[1]]; print(r[0] if r else "")' "$2")
    note=$(api $1 /notification/schema | py 'import json,sys
n=[s for s in json.load(sys.stdin) if s["implementation"]=="CustomScript"][0]
n.update({k:False for k in n if k.startswith("on") or k=="includeHealthWarnings"})
n.update({"name":sys.argv[1],"tags":[],**{f:True for f in sys.argv[2].split(",")}})
for f in n["fields"]:
    f["value"]={"path":sys.argv[3],"arguments":""}.get(f["name"])
if sys.argv[4]: n["id"]=int(sys.argv[4])
print(json.dumps(n))' "$2" "$3" "$4" "$nid")
    if [ -n "$nid" ]; then api $1 "/notification/$nid" -X PUT -d "$note" >/dev/null; else api $1 /notification -X POST -d "$note" >/dev/null; fi
    echo "   connect: $(api $1 /notification | py 'import json,sys; [print(n["name"], n["fields"][0]["value"], ",".join(f+"="+str(n[f]) for f in sys.argv[1].split(","))) for n in json.load(sys.stdin) if n["name"]==sys.argv[2]]' "$3" "$2")"
  }
  case $app in
    radarr) connect radarr "$HOOK_NAME" onMovieAdded "$HOOK_PATH"; connect radarr "$GUARD_NAME" onGrab "$GUARD_PATH"; connect radarr "$WIPE_NAME" onGrab,onDownload,onUpgrade "$WIPE_PATH"; connect radarr "$OA_NAME" onDownload,onUpgrade "$OA_PATH"; connect radarr "$DN_NAME" onDownload,onUpgrade "$DN_PATH"; connect radarr "$SS_NAME" onDownload,onUpgrade,onRename "$SS_PATH";;
    sonarr) connect sonarr "$HOOK_NAME" onSeriesAdd "$HOOK_PATH"; connect sonarr "$GUARD_NAME" onGrab "$GUARD_PATH"; connect sonarr "$WIPE_NAME" onGrab,onDownload,onUpgrade "$WIPE_PATH"; connect sonarr "$OA_NAME" onDownload,onUpgrade "$OA_PATH"; connect sonarr "$DN_NAME" onDownload,onUpgrade "$DN_PATH"; connect sonarr "$SS_NAME" onDownload,onUpgrade,onRename "$SS_PATH";;
  esac

  # Per-request tags. audio-<language>: a release profile scoped to the tag requires the
  # language in the release name (Swiss German has no language id, so names are
  # all there is). subs-<language>: read by the hook.
  tag_id() { # tag_id <app> <label>: id of the tag, created if missing
    local id
    id=$(api $1 /tag | py 'import json,sys; r=[t["id"] for t in json.load(sys.stdin) if t["label"]==sys.argv[1]]; print(r[0] if r else "")' "$2")
    [ -n "$id" ] || id=$(api $1 /tag -X POST -d "{\"label\":\"$2\"}" | py 'import json,sys; print(json.load(sys.stdin)["id"])')
    echo "$id"
  }
  SUBS_TAGS=
  while IFS=$'\t' read -r code name audio subs; do
    case $code in \#*|"") continue;; esac
    slug=$(tr 'A-Z ' 'a-z-' <<<"$name")
    if [ "$subs" = yes ]; then SUBS_TAGS+="subs-$slug=$(tag_id $app "subs-$slug") "; fi
    [ "$audio" != - ] || continue
    TID=$(tag_id $app "audio-$slug")
    RP=$(py 'import json,sys; print(json.dumps({"name":sys.argv[1],"enabled":True,"required":["/"+sys.argv[2]+"/i"],"ignored":[],"indexerId":0,"tags":[int(sys.argv[3])]}))' "audio-$slug: $name audio required" "$audio" "$TID")
    RID=$(api $app /releaseprofile | py 'import json,sys; r=[p["id"] for p in json.load(sys.stdin) if p["name"].startswith(sys.argv[1])]; print(r[0] if r else "")' "audio-$slug:")
    if [ -n "$RID" ]; then
      api $app "/releaseprofile/$RID" -X PUT -d "$(echo "$RP" | py 'import json,sys; d=json.load(sys.stdin); d["id"]=int(sys.argv[1]); print(json.dumps(d))' "$RID")" >/dev/null
    else
      api $app /releaseprofile -X POST -d "$RP" >/dev/null
    fi
  done < "$TSV"
  echo "   release profiles: $(api $app /releaseprofile | py 'import json,sys; print(", ".join(p["name"].split(":")[0] for p in json.load(sys.stdin)))')"
  echo "   subs tags: $(sed 's/=[0-9]*//g' <<<"$SUBS_TAGS")"

  # One tag per language, set automatically from the original language, but not
  # while a subs-<language> tag is present (then the hook's bz-<codes> tag picks the Bazarr
  # profile). Radarr and Sonarr apply auto tags on add and on every refresh.
  for pair in $LANGS; do
    code=${pair%%:*}; name=${pair#*:}; tag="lang-$code"
    LID=$(api $app /language | py 'import json,sys; print([l["id"] for l in json.load(sys.stdin) if l["name"]==sys.argv[1]][0])' "$name")
    TID=$(api $app /tag | py 'import json,sys; r=[t["id"] for t in json.load(sys.stdin) if t["label"]==sys.argv[1]]; print(r[0] if r else "")' "$tag")
    [ -n "$TID" ] || TID=$(api $app /tag -X POST -d "{\"label\":\"$tag\"}" | py 'import json,sys; print(json.load(sys.stdin)["id"])')
    RULE=$(py 'import json,sys
subs=[{"name":"no "+l,"implementation":"TagSpecification","negate":True,"required":True,"fields":[{"name":"value","value":int(i)}]} for l,i in (x.split("=") for x in sys.argv[5].split())]
print(json.dumps({"name":sys.argv[1],"removeTagsAutomatically":True,"tags":[int(sys.argv[2])],"specifications":[{"name":sys.argv[3],"implementation":"OriginalLanguageSpecification","negate":False,"required":True,"fields":[{"name":"value","value":int(sys.argv[4])}]}]+subs}))' "$tag" "$TID" "$name" "$LID" "$SUBS_TAGS")
    AID=$(api $app /autotagging | py 'import json,sys; r=[a["id"] for a in json.load(sys.stdin) if a["name"]==sys.argv[1]]; print(r[0] if r else "")' "$tag")
    if [ -n "$AID" ]; then
      api $app "/autotagging/$AID" -X PUT -d "$(echo "$RULE" | py 'import json,sys; d=json.load(sys.stdin); d["id"]=int(sys.argv[1]); print(json.dumps(d))' "$AID")" >/dev/null
    else
      api $app /autotagging -X POST -d "$RULE" >/dev/null
    fi
  done
  echo "   auto tags: $(api $app /autotagging | py 'import json,sys; print(", ".join(a["name"] for a in json.load(sys.stdin)))')"
done

echo "== Bazarr"
B="http://$H:6767/api"
bz() { curl -sf -H "X-API-KEY: $BK" "$@"; }
# Profiles: keep whatever exists, make sure the default "English + German" and one
# tagged profile per language are there. Posting the list replaces it, so the
# existing ones are carried over.
# Forced items in every profile: only when the audio has that language (audio_only_include).
PROFILES=$(bz "$B/system/languages/profiles" | py 'import json,sys
profiles=json.load(sys.stdin)
by_name={p["name"]:p for p in profiles}
def item(i,lang,forced): return {"id":i,"language":lang,"audio_exclude":"False","audio_only_include":forced,"hi":"False","forced":forced}
def profile(pid,name,langs,tag):
    items=[item(i+1,l,"False") for i,l in enumerate(langs)]
    items+=[item(len(items)+1,"en","True"),item(len(items)+2,"de","True")]
    return {"profileId":pid,"name":name,"cutoff":None,"items":items,"mustContain":[],"mustNotContain":[],"originalFormat":0,"tag":tag}
nxt=max([p["profileId"] for p in profiles]+[0])+1
if "English + German" not in by_name:
    profiles.append(profile(nxt,"English + German",["en","de"],None)); nxt+=1
by_tag={p["tag"]:p for p in profiles if p["tag"]}
for pair in sys.argv[1].split():
    code,name=pair.split(":")
    pname="English + German + "+name
    if "lang-"+code in by_tag:
        continue
    if pname in by_name and by_name[pname]["tag"] is None:
        by_name[pname]["tag"]="lang-"+code
    else:
        profiles.append(profile(nxt,pname,["en","de",code],"lang-"+code)); nxt+=1
for p in profiles:
    for i in p["items"]:
        if i["forced"]=="True":
            i["audio_only_include"]="True"
print(json.dumps(profiles))' "$LANGS")
# Plus the languages pgs-subtitles.py enabled for its Bazarr searches (docs/specs/pgs-subtitles.md "Bazarr search for failed tracks").
KEEP=${BAZARR_KEEP:-/srv/appdata/pgs-subtitles/bazarr-languages.txt}
ENABLED=$(py 'import sys; print(" ".join(dict.fromkeys(["en","de"]+[p.split(":")[0] for p in sys.argv[1].split()]+sys.argv[2].split())))' "$LANGS" "$(cat "$KEEP" 2>/dev/null)")
echo "   enabled languages: $ENABLED"
ARGS=()
for code in $ENABLED; do ARGS+=(--data-urlencode "languages-enabled=$code"); done
bz "$B/system/settings" -X POST "${ARGS[@]}" \
  --data-urlencode "languages-profiles=$PROFILES" \
  --data-urlencode "settings-general-serie_tag_enabled=true" \
  --data-urlencode "settings-general-movie_tag_enabled=true" \
  --data-urlencode "settings-opensubtitlescom-include_ai_translated=false" \
  --data-urlencode "settings-opensubtitlescom-include_machine_translated=false" \
  --data-urlencode "settings-general-enabled_providers=opensubtitlescom" \
  --data-urlencode "settings-general-enabled_providers=subdl" \
  --data-urlencode "settings-subdl-include_ai_translated=false" \
  --data-urlencode "settings-subdl-ai_translate=false" \
  --data-urlencode "settings-subsync-use_subsync=true" \
  --data-urlencode "settings-subsync-use_original_language=true" \
  --data-urlencode "settings-subsync-no_fix_framerate=false" \
  --data-urlencode "settings-subsync-gss=false" \
  --data-urlencode "settings-general-minimum_score_movie=80" \
  --data-urlencode "settings-subsync-use_subsync_threshold=false" \
  --data-urlencode "settings-subsync-use_subsync_movie_threshold=false"
DEFAULT=$(bz "$B/system/languages/profiles" | py 'import json,sys; print([p["profileId"] for p in json.load(sys.stdin) if p["name"]=="English + German"][0])')
bz "$B/system/settings" -X POST \
  --data-urlencode "settings-general-serie_default_profile=$DEFAULT" \
  --data-urlencode "settings-general-movie_default_profile=$DEFAULT"
bz "$B/system/languages/profiles" | py 'import json,sys; [print("   profile", p["profileId"], p["name"], "tag", p["tag"], [i["language"]+("+f" if i["forced"]=="True" else "")+("(audio)" if i["audio_only_include"]=="True" else "") for i in p["items"]]) for p in json.load(sys.stdin)]'
bz "$B/system/settings" | py 'import json,sys; d=json.load(sys.stdin); g=d["general"]; o=d["opensubtitlescom"]; print("   subsync:", d["subsync"]["use_subsync"], "original audio:", d["subsync"]["use_original_language"], "framerate fix:", not d["subsync"]["no_fix_framerate"], "any ratio (gss):", d["subsync"]["gss"], "min score movies/series:", g["minimum_score_movie"], g["minimum_score"]); print("   tags:", g["serie_tag_enabled"], g["movie_tag_enabled"], "defaults:", g["serie_default_profile"], g["movie_default_profile"], "| opensubtitles ai:", o["include_ai_translated"], "machine:", o["include_machine_translated"], "hash:", o["use_hash"])'

# The hook reaches Bazarr with this key (compose mounts secrets/hook at /secrets:ro).
install -d -m 2750 -g hook-secret "$HERE/../secrets/hook"   # radarr + sonarr read it via the hook-secret group
( umask 027; printf '%s\n' "$BK" > "$HERE/../secrets/hook/bazarr.apikey" )
# The title wipe (README "Delete a title") reaches SABnzbd with this; sabnzbd.ini is readable by its own uid only.
SAB_INI=/srv/appdata/sabnzbd/sabnzbd.ini
if SAK=$(sudo -n sed -n 's/^api_key = //p' "$SAB_INI") && [ -n "$SAK" ]; then
  ( umask 027; printf '%s\n' "$SAK" > "$HERE/../secrets/hook/sabnzbd.apikey" )
else
  echo "   no SABnzbd API key from $SAB_INI (needs sudo): title wipe skips SABnzbd" >&2
fi
rm -f "$HERE/../secrets/hook/seerr.apikey"
unset SAK

echo "== apply to existing titles (refresh = auto tags, hook for subs-<language>, audio-swiss-german and old-rare tags, then Bazarr re-sync)"
api radarr /command -X POST -d '{"name":"RefreshMovie"}' >/dev/null
api sonarr /command -X POST -d '{"name":"RefreshSeries"}' >/dev/null
sleep 20
SCAN=()
for app in radarr sonarr; do
  case $app in radarr) kind=movie; ev=radarr_eventtype=MovieAdded; idv=radarr_movie_id;; sonarr) kind=series; ev=sonarr_eventtype=SeriesAdd; idv=sonarr_series_id;; esac
  SUBS_IDS=$(api $app /tag | py 'import json,sys; print(" ".join(str(t["id"]) for t in json.load(sys.stdin) if t["label"].startswith("subs-") or t["label"]=="audio-swiss-german"))')
  OLD_TAG=$(api $app /tag | py 'import json,sys; print(" ".join(str(t["id"]) for t in json.load(sys.stdin) if t["label"]=="old-rare"))')
  ANY_PIDS=$(api $app /qualityprofile | py 'import json,sys; print(" ".join(str(p["id"]) for p in json.load(sys.stdin) if p["name"] in (sys.argv[1], sys.argv[1]+sys.argv[2], sys.argv[3])))' "$ANY" "$ENG_SUFFIX" "$SILENT")
  # one line per title: <id> <scan>; scan = 1 when Bazarr has to rescan it (subs/Swiss German tags)
  while read -r TID RESCAN; do
    env "$ev" "$idv=$TID" LP_TAGS_ONLY=1 LP_CONFIG=/srv/appdata/$app/config.xml LP_LANGUAGES="$TSV" \
      LP_BAZARR_URL="http://$H:6767" LP_BAZARR_KEY="$HERE/../secrets/hook/bazarr.apikey" bash "$HERE/language-policy-hook.sh" </dev/null | sed 's/^/   /'
    [ "$RESCAN" = 0 ] || SCAN+=("$app:$TID")
  done < <(api $app "/$kind" | py 'import json,sys
s, o, a = (set(map(int, x.split())) for x in sys.argv[1:4])
for t in json.load(sys.stdin):
    tags=set(t.get("tags",[]))
    if s & tags or o & tags or t["qualityProfileId"] in a:
        print(t["id"], 1 if s & tags else 0)' "$SUBS_IDS" "$OLD_TAG" "$ANY_PIDS")
done
bz "$B/system/tasks" -X POST --data-urlencode "taskid=update_movies" >/dev/null
bz "$B/system/tasks" -X POST --data-urlencode "taskid=update_series" >/dev/null
# A profile changed by the sync keeps its old missing-subtitles list until the title is rescanned.
if [ "${#SCAN[@]}" -gt 0 ]; then
  sleep 20
  for t in "${SCAN[@]}"; do
    case ${t%%:*} in radarr) bz "$B/movies" -X PATCH --data-urlencode "radarrid=${t#*:}" --data-urlencode "action=scan-disk";; sonarr) bz "$B/series" -X PATCH --data-urlencode "seriesid=${t#*:}" --data-urlencode "action=scan-disk";; esac
  done
  echo "   Bazarr rescanned: ${SCAN[*]}"
fi
if [ "$PROBLEMS" != 0 ]; then echo "scoring problems above (run the Recyclarr sync first?)" >&2; exit 1; fi
echo "done"
