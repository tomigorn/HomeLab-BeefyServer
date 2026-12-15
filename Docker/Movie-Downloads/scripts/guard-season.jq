# Season-numbering guard (README "Wrong-film guard"): a release numbered with another scheme (an old Blu-ray pack calling episodes 52-102 "S02") maps to episodes that cannot exist in that form yet.
# Input {today, season, quality, full, rel: release episode air dates, eps: air dates of the season's episodes (null = none yet), group, caught: this group was caught on this series and season before}. Output {ok, why}.
# Not aired: more than 3 days before the air date (streaming services release up to 2 days before the TV broadcast, Paramount+ Fridays).
def day: . + "T00:00:00Z" | fromdateiso8601 / 86400 | floor;
(.today | day) as $t
| ("S" + (if .season < 10 then "0" else "" end) + (.season | tostring)) as $s
| [.rel[] | select(. != "")] as $rel
| [.eps[] | select(. != null and . != "")] as $dated
| (any(.eps[]; . == null or . == "" or day > $t)) as $airing
| if .season < 1 then {ok: true}
  elif .caught then {ok: false, why: "is from \(.group), caught numbering \($s) of this series differently before"}
  elif any($rel[]; day > $t + 3) then {ok: false, why: "is \($s) not aired yet (airs \($rel | max))"}
  elif (.quality | test("^(bluray|remux)"; "i")) and ($dated | length) > 0 and ($dated | min | day) <= $t and $t - ($dated | min | day) < 90 then
    {ok: false, why: "is a Blu-ray of \($s), which started \($dated | min) (\($t - ($dated | min | day)) days ago, no Blu-ray within 90)"}
  elif (.quality | test("^(bluray|remux)"; "i")) and ($dated | length) > 0 and $airing then {ok: false, why: "is a Blu-ray of \($s), which is still airing"}
  elif .full and (.eps | length) > 0 and $airing then {ok: false, why: "is a whole-season pack of \($s), which is still airing"}
  else {ok: true} end
