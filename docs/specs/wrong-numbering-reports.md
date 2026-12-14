# Wrong-numbered episodes: guard and bigger reports

Status: 🔨 guard built and live 2026-12-14; reports (a + c) next, whole-season check (b) after. Owner OK 2026-12-14 ("all as you suggest").

## Why
- 2026-12-14 Black Clover season 2 (TVDB, airing since 2026-10-03): E02–E11 were old episodes. An old Blu-ray pack (iAHD) numbers episodes 52–102 as "S02"; Sonarr ranks Bluray above WEB-DL, so it "upgraded" correct Crunchyroll files at night (E08–E10). Two German releases (WAREZCX) were old episodes too; E12 arrived 12 days before it aired.
- A report covers one episode, 2 per day: a whole wrong season takes a week of reports.

## Guard (Movie-Downloads `grab-guard.sh` + `guard-season.jq`, On Grab, Sonarr)
| Rule | Removed, blocklisted, searched again when |
|---|---|
| Not aired | an episode of the release airs more than 3 days later (streaming services release up to 2 days before TV: Yellowjackets on Paramount+) |
| Blu-ray too early | Blu-ray or Remux of a season whose first episode aired less than 90 days ago |
| Pack of an airing season | whole-season pack while an episode of that season has not aired |
- Specials (season 0) and seasons without known air dates are not checked. Telegram "Wrong-numbered release" through the queue watchdog.

## Reports (`report.holy-grail.ch`, Seerr download-now `report.py`, `report-www/`)
- a) Several episodes in one report: tick boxes on the season's episode list, "select all", one reason for all.
- c) The limit counts reports, not episodes: 5 reports per day (was 2); one multi-episode report counts once. 1 open report per episode stays.
- b) (after a + c) "Check whole season": compares each episode file against TVDB (aired before the file arrived, Blu-ray age, runtime ±2 min against the season's median); replaces the ones that fail, the rest go to the admin.
- Wiki "Report a problem" updated with it.

## Done-list
1. ✅ Black Clover S02E05–E11 releases blocked and searched again, E12 (not aired) removed from the queue (2026-12-14).
2. ✅ Guard rules with tests (`tests/test_grab_guard_sonarr.sh` 61, `tests/test_queue_watchdog.py` 170), live run in `movie-sonarr`: Blu-ray and not-aired caught, the correct CR release kept; post-update check `md.sonarr-guard-season`.
3. ✅ Library scan: no other series hit (Yellowjackets' early streaming releases are correct).
4. 📋 Black Clover S02E05–E11: correct versions imported (check the next day).
5. 📋 Multi-episode report (a) + limit 5 per day counted per report (c), tests, real report through the site.
6. 📋 Wiki "Report a problem": several episodes, new limit.
7. 📋 Whole-season check (b).

## Decisions
- 2026-12-14 (owner, all ⭐): the three guard rules; 5 reports per day, a multi-episode report counts once; a + c first, b after; guard built the same day.
- 2026-12-14: "not aired" allows 3 days early instead of 1 (library scan: Paramount+ releases 2 days before the TV date).
