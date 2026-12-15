# Keep forever: the automatic rules only suggest

Status: 📋 spec OK 2026-12-15 (owner: "as you suggest", all ⭐), not built yet.

## Why
Today a title that meets the automatic rules (`retention_rules.reasons`: old ≥ 12 y, niche, IMDb ≥ 8.0 with ≥ 25k votes) shows **♾️ Keep forever** ticked and greyed out in the request dialog, and the server keeps it for good. The owner wants the rules to be a suggestion: the requester decides.

## What
| | Today | New |
|---|---|---|
| Request dialog box | ticked + disabled, "kept forever automatically" | unticked, enabled, hint "Suggested: <reason> — keep it forever?" (DE: "Vorschlag: <Grund> — für immer behalten?") |
| Ticking a suggested title | – | stored like a mark (♾️ / ⭐ of the user), **does not use** one of the 5 marks per week |
| Marking a title the rules do not suggest | 1 of 5 marks per week | unchanged |
| A suggested title nobody ticked | kept forever | temporary like every title: SSD → HDD → deleted after 3 months (Storage retention) |
| Titles already kept automatically (`retention-kept.json`, stored once reached since 2026-12-03) | kept forever | **stay kept** (no new delete date for any title on the server today) |
| Title page fact row, My library, Jellyfin pop-ups | "kept forever automatically" | suggested-but-unticked: "suggested to keep forever" + the mark button; kept ones from `retention-kept.json` keep their text |
| Delete early | refuses an automatic keep | refuses only `retention-kept.json` titles, protected titles and marks as today; a suggested-but-unticked title can be deleted |
| Protected (Nosferatu, `keep-test`) | locked | unchanged |

## Where (beefy repo)
- `Docker/Seerr/download-now/retention_rules.py` (`reasons`: stays the suggestion source), `retention_api.py` (`locked`, `canMark` quota exception for suggested titles, state `source`), `my_library.py`, `delete_early.py`.
- `Docker/Seerr/indexer-bar/www/retention.js` (`fillBox`: `locked` only for protected / stored keep; suggestion hint), `my-library.js`.
- `Docker/Movie-Downloads/scripts/retention.py` (classifier: `default` keep only from `retention-kept.json`, no new entries from the rules; line ~980).
- Tests first: `Seerr/tests/test_retention_rules.py`, `test_retention_api.py`, `test_retention_layout.py`, JS tests in `Seerr/tests/js`, `Movie-Downloads/tests/test_retention.py`.

## Done-list
1. Tests first for every row above, watched failing, then green.
2. `retention.py` dry run before/after: no title on the server gains a delete date (count of `kept` unchanged; new suggested titles only for titles not yet kept).
3. Deploy (`sudo docker restart seerr-download-now`, `docker restart seerr-proxy`), post-update checks for Seerr and Movie-Downloads green; CUSTOMIZATIONS rows updated.
4. Verifier in the browser with the canary (`streaming-requesters`): request dialog of a suggested title (old film, e.g. a 1990s classic not in the library) shows the box unticked with the hint; ticking works without using a mark; an unsuggested title still uses a mark. Screenshots 1280 and 390 px. Canary stripped and disabled after.
5. Docs: Seerr README "Storage retention" / "My library", Movie-Downloads README "Storage retention"; wiki on fastpi `Docker/Wiki/site/docs/apps/retention.md` + What's new, `build.sh`; roadmap.

## Decisions
- 2026-12-15 (owner, all ⭐): unticked suggested titles are temporary (deleted after 3 months); titles already kept automatically stay kept; accepting a suggestion does not use a weekly mark.
