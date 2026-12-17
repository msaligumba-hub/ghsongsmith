# GH Songsmith 2.5.1

Make full songs (vocals and music) from a style and lyrics, or from a short description.
The songs are made on your own laptop by ACE-Step 1.5 (free, MIT license). A Google Apps
Script API keeps the queue in a Google Sheet and saves the finished MP3s in a private Google
Drive folder. The website is a static page on GitHub Pages, built the same way as GH Scribe.

Start with **SETUP.md**.

## What's in here

- `index.html` + `config.js` - the website (GitHub Pages). `config.js` holds your Apps Script URL
- `apps-script/Code.gs` - the API (queue, PIN check, laptop API, Drive saving)
- `apps-script/appsscript.json` - optional project manifest (time zone, web app settings)
- `laptop/songsmith_worker.py` - the laptop worker (Python standard library only; runs on
  the Python that comes with the ACE-Step Windows package)
- `laptop/Start-Songsmith.bat` - starts ACE-Step and the worker
- `laptop/songsmith.example.ini` - settings to copy to songsmith.ini
- `laptop/Update-Songsmith.bat` - downloads the newest version from `main` and replaces the laptop files
  (never songsmith.ini)
- `laptop/songsmith_app.py` + `icon.ico` - the laptop app window (tkinter; starts ACE-Step hidden). It is what `GH-Songsmith.exe` runs
- `dist/GH-Songsmith.exe` + `VERSION` - the built laptop app and the version number laptops compare with.
  `build-exe.bat` rebuilds both (no GitHub release needed)
- `tests/` - stand-ins used to test without a GPU: `gas_mock.js` runs Code.gs in Node,
  `run-tests.sh` runs them all, `gui_smoke.py` opens the app window against the stand-ins and saves screenshots (needs `pip install pillow`), `mock_acestep.py` imitates ACE-Step's REST API (and checks request fields against
  ACE-Step's own source), `test_page.js` drives the page in jsdom, `upd_test.py` and `loop_test.py`
  test the update check and installer against a fake GitHub.

## How the laptop talks to ACE-Step

ACE-Step's REST API on http://127.0.0.1:8001: `POST /release_task`, then `POST /query_result`
until status is 1 (done) or 2 (failed), then `GET /v1/audio?path=...` for each MP3.
"I have lyrics" sends `prompt` + `lyrics` (`[Instrumental]` for no vocals);
"Just describe it" sends `sample_query` so ACE-Step's lyric model writes the song.

## Updates

Once a day the worker reads `raw.githubusercontent.com/<github_repo>/main/VERSION` (default
`msaligumba-hub/ghsongsmith`). If it is higher than the worker's VERSION, the worker window and the
web page say an update is out. `Update-Songsmith.bat` runs `songsmith_worker.py --update`, which
downloads `main` as a zip from github.com, backs up the old laptop files and writes the new ones. The
exe replaces itself from `dist/GH-Songsmith.exe`. Website files go to `laptop/website-files/` for
pasting into Apps Script.

## Never commit

Your real `SITE_PIN` (Code.gs ships with `change-me`), your worker key, or `songsmith.ini`.
`.gitignore` keeps songsmith.ini and the backup and website-files folders out.

## Changes

- 2.5.0: tray icon with a status dot (green ready or making, amber starting, red cannot reach the website, grey paused). The window's X now hides it to the tray and the app keeps making songs; Quit is in the tray menu. Opening the exe a second time just brings the window back. New "Start with Windows" checkbox: the app starts hidden in the tray when you sign in. The exe is about 30 MB now (the tray icon needs Pillow).
- 2.4.0: chords (worked out from the finished song with ACE-Step's own Python, shown on the website as a chart that follows the music; estimated, so check by ear). The lyrics box no longer jumps back to the top when the list refreshes. Dark theme on the website and the app. The app has a Play button on finished songs; every song is now saved on the laptop (in the Songs folder next to the app unless `save_copies_to` says otherwise). Website needs no redeploy beyond GitHub Pages; `Code.gs` is unchanged.
- 2.3.0: the song AI is never started twice (a second copy during a slow load made everything slower and was left running after closing); leftovers of an earlier run are waited for and stopped. New option to keep the song AI loaded when the window closes (`keep_acestep_running`, also a checkbox in the app). ACE-Step's output goes to a file, so it survives the app closing. The window shows how long loading has taken.
- Code.gs (no version bump, paste and redeploy): idle polls no longer take the queue lock, and updates read and write one row instead of the whole sheet, so a slow Google call can no longer block everyone with "lock timeout" errors.
- 2.2.0: the laptop app has a window (status, a waveform that fills as a song is made, recent songs, update button) and starts ACE-Step without a console window. `Start-Songsmith.bat` and `--console` still run the plain worker.
- 2.1.0: GH-Songsmith.exe (committed in `dist/`; starts ACE-Step itself and updates itself), a "Check for updates" button on the site, and U in the worker window to check and install.
- 2.0.0: website is now static (GitHub Pages) and Apps Script is API-only, like GH Scribe. The worker stops a stalled song after 5 minutes (was 20), retries without the lyric helper, and warns when the graphics card has little free memory.
- 1.1.0: update check, Update-Songsmith.bat, release zip workflow (later replaced by the VERSION file).
- 1.0.0: first version.
