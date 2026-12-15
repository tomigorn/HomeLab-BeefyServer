# Keep forever: the automatic rules only suggest

Status: ✅ built and verified 2026-12-15 (owner: "as you suggest", all ⭐).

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
1. ✅ Tests first, watched failing, then green: Movie-Downloads `test_retention.py` 93, `test_delete_early.py` 36; Seerr `test_retention_api.py` 45, `test_retention_rules.py` 41, `test_my_library.py` 13, `test_delete_early_api.py` 34, JS `retention.test.mjs` 16.
2. ✅ Dry run with the new code = the last real run: 330 titles, 235 kept, 95 temporary, next would-delete 2027-01-23 (232 stored keeps, all still kept).
3. ✅ Deployed (restart `seerr-download-now`, `seerr-proxy`); post-update Seerr 108/108, Movie-Downloads 140/141 (the one fail `md.qbit-categories` is an unrelated hand-made qBittorrent category `manual-compare`); CUSTOMIZATIONS updated.
4. ✅ Verifier as the canary 2026-12-15: Rear Window (1954) box unticked, enabled, "Suggested: released 12 or more years ago, top-rated on IMDb…", ticks; Bad Day (2026) normal text with "5 of 5 marks left"; no request created; screenshots `~/.cache/claude-work/bc-guard/shots/keep-old-{1280,390}.png` on fastpi; canary stripped and disabled.
5. ✅ Seerr and Movie-Downloads READMEs, wiki retention page + What's new 15 December (fastpi), roadmap.

## Decisions
- 2026-12-15 (owner, all ⭐): unticked suggested titles are temporary (deleted after 3 months); titles already kept automatically stay kept; accepting a suggestion does not use a weekly mark.
