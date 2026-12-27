# Watchdog: ID-matched imports know more title forms

Owner OK 2026-12-27 ("all green light"). Done 2026-12-27.

## Problem
Every hand import of an ID-matched download since 2026-11-25 (Manual interaction page) came from a release title the queue watchdog's title rule did not know. Harry Potter (2026) S01E01/E02 sat blocked 12 h on 2026-12-25 (`Harry.Potter.and.the.Philosophers.Stone.2026.S01E0x`), and every new episode of the season is named the same way. The live Radarr alternate title of The Hunger Games is `Die Tribute von Panem 1 – The Hunger Games` (en dash + sequel number), so the 2026-12-17 subtitle rule did not cover it live.

## What it does (`scripts/queue-watchdog.py`)
| Rule | Accepts | Guard |
|---|---|---|
| A longer | series or alternate title + more words starting with a joining word (and, of, the, in, a, und, der, die, das): `Harry Potter and the Philosophers Stone` | series title ≥ 2 words, release year = series year exactly; spin-offs (`The Boys Presents Diabolical`) refused |
| B shorter | the series or an alternate title without its trailing number or Roman numeral, ≥ 2 words left (`Mob Psycho` ← Mob Psycho 100) | year none or within 1 year of the series / an air year (existing rule); `Star Wars` ← Star Wars: The Clone Wars refused |
| C dashes | en and em dash separate a subtitle like ` - ` and `:`; a sequel number before the subtitle may be left out (`Die Tribute von Panem 1 – …`) | number dropped only when the title had a subtitle and ≥ 2 words remain (`Fast 9: The Fast Saga` never becomes `Fast`); Radarr year = movie year exactly (existing) |
| D anime R seasons | `… R2 Ep.05` (Sonarr: season 0, absolute 5) = season 2, episode 5 | only with season 0 and absolute numbers; queued season and episode must match (existing) |

Unchanged: grab history of the download is this series / movie by TVDB / TMDB id, season and episode checks, proposals without rejection inside the download folder, once per download.

## Done-list
- ✅ Tests first (`tests/test_queue_watchdog.py`, 221 pass, 226 after the review): imported Harry Potter + season subtitle, Mob Psycho S03, Code Geass R2 Ep.05, Panem with en / em dash and sequel number; refused: another year with extra words, extra words without a year, one-word series title + words, one-word or non-leading short title, short title outside the air years, R season / episode mismatch, R suffix of another series, sequel number with another year, a number dropped from a title without subtitle
- ✅ Live data (harness against live Sonarr / Radarr, faked grab history and files): Harry Potter S01E01 / S01E03, Mob Psycho S03, Code Geass R2 Ep.05, both Hunger Games films and Back Street Girls pass the title, year and season checks; Wizards of Baking against Harry Potter and Gone Girl ← `Crew.Girl.S01` stay refused; old code refused Harry Potter and The Hunger Games (2012)
- ➖ The Tank ← `The.Tiger.2025`: another English title, not a translation and not in Radarr's alternate titles; stays on the Manual page

- ✅ Harsh review 2026-12-27 (separate reviewer, no wrong import found): A, B and C tightened (joining word, only a trailing number left out, ≥ 2 words after a dropped number), tests for spin-offs, `Star Wars` / `The Last`, Roman numerals, Sonarr's `R2 - 05` form, refusal reasons asserted; 226 tests
- ➖ Known and accepted (review): a Sonarr title with a dash subtitle also accepts its 1-word head (`Naruto` for *Naruto – Shippuden*), as `-` did before; non-Latin titles without spaces never benefit from A/B; every new rule still relies on the grab history by id plus the season / episode checks

## Decisions
- 2026-12-27 owner: A, B, C and D, test cases as proposed (Gone Girl, Wizards of Baking and single words stay refused).
