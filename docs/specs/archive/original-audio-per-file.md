# original-audio waits for ClamAV, per-file steps

Each file of a season pack gets its original-language default right after its own ClamAV result, not when the whole pack is done. Details: `Docker/Movie-Downloads/README.md` "Languages" ("During the ClamAV scan", "Per file, not per pack").

## What it does now
- The clamav-queue worker writes one `quality-results.jsonl` line per scanned file, so the "checked" event was always per file. quality-block and phone-fetch already acted per file.
- Gap was original-audio: the arrs import a whole pack at once, the hard link in `.clamav-queue` made nlink 2 and the file was dropped as "still seeding".
- Now a link in `/srv/video/.clamav-queue` is no seed (found by inode: mergerfs shows a fresh link in `st_nlink` only after ~1 s). The file is edited once its own result line exists; before that it is listed in `/srv/appdata/<app>/original-audio.wait`.
- `original-audio-import.path` also watches `quality-results.jsonl` and retries on each new result. Waiting items expire after 3 days (the 04:20 sweep still gets them).
- No per-file "done" ledger across steps: each step keeps its own state (quality-block `seen`, original-audio wait list, phone-fetch job state).

## Done-list
- ✅ Test first: 9 new tests in `tests/test_original_audio.py` failed on the old code, 54 pass now
- ✅ Real check, Bleach S02 (21 episodes): E01 set to Japanese default 01:05:54 ... E21 01:34:48, one per scan; `mkvmerge -J` shows jpn default
- ✅ Live path unit identical to the repo, 3 `PathChanged` lines
- ✅ README: only the audio lines changed, no watchdog rows lost (a913b83 restored them)
- ✅ No failed units, no test files left

## Decisions
- 2026-11-30 owner (backlog): per-file steps in the post-download chain; quality-block, phone-fetch and language-block unchanged.
- 2026-11-30 batch: no cross-step ledger (each step already per file).

Commits: 0df1a56 d87b27c a913b83. Rollback: `git -C ~/Projects revert d87b27c`, reinstall the `.path` unit, `daemon-reload`, restart it.
