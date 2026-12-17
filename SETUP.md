# GH Songsmith setup guide

GH Songsmith lets you type a style and lyrics (or just describe a song) on a web page, from your phone or any computer. Your laptop makes the song with a free AI called **ACE-Step 1.5** and the finished MP3s go into your Google Drive. It is built the same way as GH Scribe: a website on GitHub Pages takes the requests, a Google Apps Script keeps the queue, and an app on the laptop does the work when it's on.

**What it costs:** nothing. ACE-Step is free and open (MIT license), it runs on your own graphics card, and the website runs on Google Apps Script in your own Google account. No paid AI service is used.

**How it fits together**

```
 Phone / computer                Google (your account)                 Your laptop
 ┌──────────────┐   requests    ┌───────────────────────┐   "any songs?"  ┌─────────────────────────┐
 │ GH Songsmith │ ────────────▶ │ Apps Script web app   │ ◀────────────── │ Songsmith worker        │
 │ web page     │ ◀──────────── │ Sheet = song queue    │ ──────────────▶ │  └▶ ACE-Step (RTX 4070) │
 └──────────────┘   play/download│ Drive = finished MP3s │   MP3 uploads   └─────────────────────────┘
                                └───────────────────────┘
```

Plan about an hour for the first setup, most of it waiting for downloads.

---

## Step 1. Get the laptop ready

1. **Update the NVIDIA driver.** Open the NVIDIA App (or GeForce Experience), go to Drivers, and install the newest one. ACE-Step's Windows package needs a recent driver (CUDA 12.8).
2. **Free up space.** You need about **25 GB** free on drive C: (the ACE-Step package plus about 10 GB of AI models it downloads the first time).
3. **Install 7-Zip** if you don't have it (from 7-zip.org). You need it to open the ACE-Step package.

## Step 2. Install ACE-Step (the song AI)

1. Go to the ACE-Step 1.5 page on GitHub: https://github.com/ACE-Step/ACE-Step-1.5
2. Open the **Installation** guide there (docs > en > INSTALL.md) and find **Windows Portable Package**. Download the `ACE-Step-1.5.7z` file from that section.
3. Right-click the file > 7-Zip > **Extract to "ACE-Step-1.5\"**, and move the folder so it ends up as **`C:\ACE-Step-1.5`**. Inside it you should see `start_api_server.bat` and a `python_embedded` folder.
4. **First run (downloads the models):** double-click `C:\ACE-Step-1.5\start_api_server.bat`. A black window opens and downloads the models. This can take 10 to 30 minutes. It is ready when the window says the server is running on `http://127.0.0.1:8001`.
5. Close that window. From now on, GH Songsmith starts it for you.

> If Windows SmartScreen warns about the .bat file, click **More info > Run anyway**. It comes from the ACE-Step package you just downloaded.

## Step 3. Set up the song server (Google Apps Script)

Do this signed in to the Google account where you want the songs saved.

1. Go to **script.google.com** and click **New project**. Rename it (top left) to **GH Songsmith**.
2. **Code.gs:** delete everything in the editor and paste in the whole of `apps-script/Code.gs`.
3. **Change the PIN:** near the top, change `const SITE_PIN = 'change-me';` to your own PIN, for example `const SITE_PIN = '2468';`. Anyone who uses the site needs this PIN.
4. Click **Save** (the disk icon).
5. **Run setup:** in the function menu at the top choose **`setup`**, then click **Run**. Google asks you to allow the script to use your Sheets and Drive. Click through and allow it (if it says "Google hasn't verified this app", click **Advanced > Go to GH Songsmith**, because it's your own script).
6. When it finishes, the **Execution log** shows a line starting with **`Worker key`**. Copy the long key after it for step 5. Setup also made a sheet called **GH Songsmith Database** and a Drive folder called **GH Songsmith Songs**.
7. **Deploy:** click **Deploy > New deployment**. Click the gear next to "Select type" > **Web app**. Set Execute as: **Me**, Who has access: **Anyone**. Click **Deploy** and copy the **Web app URL** (it ends in `/exec`).

> "Anyone" is needed so the website and the laptop can reach the server without a Google sign-in, the same way GH Scribe works. Strangers only get a PIN check. Your songs stay private in your Drive and are never shared by link.

## Step 4. Put the website on GitHub Pages

1. In this repo on GitHub, open **`config.js`**, click the pencil, and replace `PASTE-YOUR-WEB-APP-URL-HERE` with the Web app URL from step 3.7. Commit the change.
2. Open **Settings > Pages**. Under "Build and deployment" choose **Deploy from a branch**, branch **main**, folder **/ (root)**, and Save.
3. After a minute, the page shows your site address: `https://msaligumba-hub.github.io/ghsongsmith/`. Open it on your phone or computer and type your PIN. (For an address like GH Scribe's, add a custom domain in the same Pages screen, for example `songsmith.marksph.art`.)

## Step 5. Set up the GH Songsmith laptop app

1. Unzip this package and put the **`laptop`** folder somewhere simple, for example **`C:\GH-Songsmith`**.
2. In that folder, copy **`songsmith.example.ini`** and rename the copy to **`songsmith.ini`**. Open it in Notepad and fill in:
   - `web_app_url =` the Web app URL from step 3.7
   - `worker_key =` the key from step 3.6
3. Save it. The other settings can stay as they are. By default every song is also saved on the laptop in **Music\GH Songsmith**; clear the `save_copies_to` line if you don't want that.
4. If you put ACE-Step somewhere other than `C:\ACE-Step-1.5`, right-click **`Start-Songsmith.bat`** > Edit and change the `ACESTEP_DIR` line.

## Step 6. Start it and make a first song

1. Double-click **`Start-Songsmith.bat`**. Two windows open: **ACE-Step song AI** (the AI loading, takes a minute or two) and **GH Songsmith worker**. Keep both open while you want songs made.
2. When the worker window says **"ACE-Step is ready. Waiting for songs."**, open your GH Songsmith website and type your PIN.
3. The top right should say **Laptop is ready**.
4. For a first test, choose **I have lyrics**, add a short style and a verse and chorus, set **Length** to 1:00 and **Versions** to 1, and press **Add to the queue**. The song shows **Making**, then **Ready** with a Play button.

## Using it

- **I have lyrics:** type a style (genre, mood, instruments, voice) and your lyrics. Use the part buttons ([Verse], [Chorus], [Bridge]…) so the AI knows the song's shape. Turn on **Instrumental** for music with no singing.
- **Just describe it:** write one or two sentences about the song you want. The AI writes the lyrics and picks the style. The length you choose is a guide here; the AI may pick a slightly different length.
- **Singing language:** English and Tagalog are both in the list, plus others. "Let it decide" works from the lyrics.
- **Versions:** 2 gives you two takes to pick from (takes longer and uses more graphics memory).
- **More options:** fix the tempo (BPM) or key if you need it to match your band.
- **Make another like this** fills the form from an earlier song so you can try again with small changes.
- **Delete** removes a song from the list and moves its MP3s to your Drive trash.
- Songs wait in line if the laptop is off, and start as soon as it's back on.

## Good to know

- **Keep the laptop plugged in** and set Windows sleep to "Never" while it's working (Settings > System > Power).
- **One GPU job at a time:** don't run GH Scribe transcription, Stem Splitter or games while songs are being made. They share the same graphics memory and can make songs fail.
- **Start with Windows (optional):** press Win+R, type `shell:startup`, press Enter, and put a shortcut to `Start-Songsmith.bat` in that folder.
- **Stopping:** close the two windows, or press Ctrl+C in the worker window. A song that was half made goes back in line.
- **If you change Code.gs later:** Deploy > Manage deployments > pencil icon > Version: **New version** > Deploy. The address stays the same.
- **Using the songs:** ACE-Step's MIT license doesn't limit what you do with the songs you make. Don't paste in someone else's copyrighted lyrics. Some platforms (YouTube, Spotify) ask you to say when music is AI-made.

## The GH Songsmith app (recommended)

The repo has a ready-made **`GH-Songsmith.exe`** in its **`dist`** folder. It is the laptop side as a normal window: what the laptop is making right now (with a waveform that fills as the song comes together), recent songs, and the website, song AI and graphics card status. It starts ACE-Step quietly in the background, so there are no black windows.

1. Download it and put it in a folder such as `C:\GH-Songsmith`.
2. Double-click it. The first time, it asks for your **Web app address** and **Worker key** (from step 3) and the ACE-Step folder, and writes `songsmith.ini` for you.
3. Leave the window open while you want songs made. **Pause** stops taking songs (a song in progress goes back in line). Closing the window also stops ACE-Step.

Buttons: **Check for updates** (installs and restarts), **Open the website**, **Songs folder**, **Settings** (opens `songsmith.ini` in Notepad). **Show activity** at the bottom shows the log. Windows SmartScreen may warn because the exe is not code-signed: click **More info > Run anyway**.

## Updates

The worker looks on GitHub once a day for a newer GH Songsmith (the `VERSION` file on the main branch). When there is one, the worker window says **Update available** and the page shows **laptop update X is out** next to the laptop status.

**Check now:** on the website, press **Check for updates** (top right). In the app, press **Check for updates**: it installs a newer version and restarts, keeping the old one in a `backup-<version>` folder. The Python version (`Start-Songsmith.bat`) checks with the U key.

To update with the .bat (Python) version:

1. Close the two GH Songsmith windows.
2. Double-click **`Update-Songsmith.bat`**. It downloads the new version and replaces the laptop files. Your **`songsmith.ini`** is never touched, and the old files are kept in a **`backup-<version>`** folder.
3. If it says **the Apps Script file changed**, open the new `Code.gs` from the **`website-files`** folder, paste it into your Apps Script project (keep your own `SITE_PIN` line), and deploy a new version (Deploy > Manage deployments > pencil icon > Version: **New version** > Deploy). The website itself updates when this repo is updated; keep your own `config.js` line.
4. Start **`Start-Songsmith.bat`** again.

To turn the check off, set `check_for_updates = no` in `songsmith.ini`.

**Publishing a new version (for the repo owner):** no GitHub release is needed. Raise `VERSION` in `laptop/songsmith_worker.py`, run `build-exe.bat` (it builds `dist/GH-Songsmith.exe` and writes the `VERSION` file), and commit and push everything. Laptops look at the `VERSION` file on `main` once a day, or when someone presses Check for updates. The repo has to be public for laptops to see it.

## If something goes wrong

| What you see | What to do |
|---|---|
| Page says **This site is not connected yet** | `config.js` still has the placeholder. Paste your Web app URL into it (step 4.1). |
| Page says **Could not reach the song server** | Check your internet, and that the Web app is deployed with access **Anyone**. |
| Page says **Laptop offline** | Start `Start-Songsmith.bat` on the laptop and check it's online. |
| Page says **song AI is starting** for a long time | Look at the ACE-Step window for an error. The first start after a reboot can take a few minutes. |
| Worker window says **Wrong worker key** | Copy the key again from the Apps Script log (run `setup` again; it shows the same key) into `songsmith.ini`. |
| Song **Failed: ran out of graphics memory** | Use 1 version and a shorter length, and close other apps that use the graphics card. |
| Song **Failed: the song AI got stuck** | The worker now gives up after 5 minutes of no movement (and for "I have lyrics" retries once without the lyric helper by itself). Close the ACE-Step window, start `Start-Songsmith.bat` again and press **Try again**. |
| Song **Failed** with a message about the **LM / lyric helper** | In `songsmith.ini` set `use_thinking = no` and restart. "Just describe it" needs the lyric helper, so use "I have lyrics" in that case. |
| Worker says **Could not reach the GH Songsmith site** | Check the laptop's internet and that `web_app_url` ends in `/exec`. |
| PIN screen says **site PIN has not been set** | Change `SITE_PIN` in Code.gs, save, and deploy a new version. |

The worker keeps a log in `songsmith-worker.log` next to it, which helps if you need to ask me about a problem.
