"""
GH Songsmith laptop worker.

It runs on the laptop next to ACE-Step (the free song AI). Every few seconds
it asks the GH Songsmith site for the next song in line, has ACE-Step make it
on this laptop's graphics card, and sends the finished MP3 files back to your
Google Drive through the site.

Only Python's own built-in modules are used, so it runs with the Python that
comes inside the ACE-Step Windows package. No extra installs are needed.

Settings are in songsmith.ini, next to this file.
"""

import base64
import configparser
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "2.5.0"
FROZEN = getattr(sys, "frozen", False)  # true when running as GH-Songsmith.exe
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
# The GitHub repo the update check looks at for a newer version ("owner/name").
DEFAULT_UPDATE_REPO = "msaligumba-hub/ghsongsmith"

log = logging.getLogger("songsmith")


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class Settings:
    def __init__(self, path):
        cp = configparser.ConfigParser(interpolation=None)
        if not cp.read(path, encoding="utf-8"):
            raise SystemExit(
                "Could not find " + path + ".\n"
                "Copy songsmith.example.ini to songsmith.ini and fill it in (see SETUP.md)."
            )
        self.site_url = cp.get("site", "web_app_url", fallback="").strip()
        self.worker_key = cp.get("site", "worker_key", fallback="").strip()
        self.ace_url = cp.get("acestep", "api_url", fallback="http://127.0.0.1:8001").strip().rstrip("/")
        self.ace_key = cp.get("acestep", "api_key", fallback="").strip()
        self.use_lm = cp.getboolean("acestep", "use_thinking", fallback=True)
        self.steps = cp.getint("acestep", "inference_steps", fallback=8)
        self.model = cp.get("acestep", "model", fallback="").strip()
        self.ace_dir = cp.get("acestep", "acestep_dir", fallback=r"C:\ACE-Step-1.5").strip()
        self.start_ace = cp.getboolean("acestep", "start_acestep", fallback=True)
        self.keep_ace = cp.getboolean("acestep", "keep_acestep_running", fallback=False)
        self.poll_seconds = max(2, cp.getint("worker", "poll_seconds", fallback=5))
        self.max_minutes = max(2, cp.getint("worker", "max_minutes_per_song", fallback=15))
        self.stall_minutes = max(1, cp.getint("worker", "stall_minutes", fallback=5))
        self.laptop_name = cp.get("worker", "laptop_name", fallback="").strip() or socket.gethostname()
        self.copy_folder = cp.get("worker", "save_copies_to", fallback="").strip() or os.path.join(HERE, "Songs")
        self.check_updates = cp.getboolean("updates", "check_for_updates", fallback=True)
        self.update_repo = cp.get("updates", "github_repo", fallback="").strip() or DEFAULT_UPDATE_REPO

        problems = []
        local_test = os.environ.get("SONGSMITH_TEST_SITE") == "1" and self.site_url.startswith("http://127.0.0.1:")
        if not self.site_url.startswith("https://script.google.com/") and not local_test:
            problems.append("web_app_url should be your Apps Script web app address (starts with https://script.google.com/).")
        if len(self.worker_key) < 20:
            problems.append("worker_key is missing. Copy it from the Apps Script log after running setup().")
        if not re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$", self.ace_url):
            problems.append("api_url should be the ACE-Step address on this laptop, like http://127.0.0.1:8001.")
        if problems:
            raise SystemExit("songsmith.ini needs fixing:\n- " + "\n- ".join(problems))


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def http_json(url, payload=None, headers=None, timeout=60):
    data = None
    hdrs = {"User-Agent": "GH-Songsmith-Worker/" + VERSION}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except ValueError:
        raise RuntimeError("Expected JSON but got: " + body[:200])


def http_bytes(url, headers=None, timeout=120):
    hdrs = {"User-Agent": "GH-Songsmith-Worker/" + VERSION}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# ---------------------------------------------------------------------------
# The GH Songsmith site (Apps Script)
# ---------------------------------------------------------------------------

class Site:
    def __init__(self, s):
        self.s = s

    def call(self, action, timeout=90, **fields):
        payload = dict(fields, key=self.s.worker_key, action=action)
        # Apps Script answers a POST with a redirect; urllib follows it with a GET, which is what Apps Script expects.
        result = http_json(self.s.site_url, payload, timeout=timeout)
        if not result.get("ok"):
            raise RuntimeError("Site said: " + str(result.get("error")))
        return result


# ---------------------------------------------------------------------------
# ACE-Step (runs on this laptop)
# ---------------------------------------------------------------------------

class AceStep:
    def __init__(self, s):
        self.s = s

    def _headers(self):
        return {"Authorization": "Bearer " + self.s.ace_key} if self.s.ace_key else {}

    def healthy(self):
        try:
            r = http_json(self.s.ace_url + "/health", headers=self._headers(), timeout=5)
            return (r.get("data") or {}).get("status") == "ok"
        except Exception:
            return False

    def submit(self, payload):
        r = http_json(self.s.ace_url + "/release_task", payload, headers=self._headers(), timeout=60)
        if r.get("code") != 200 or not r.get("data") or not r["data"].get("task_id"):
            raise RuntimeError("ACE-Step did not take the song: " + str(r.get("error") or r))
        return r["data"]["task_id"]

    def query(self, task_id):
        r = http_json(self.s.ace_url + "/query_result", {"task_id_list": [task_id]}, headers=self._headers(), timeout=30)
        items = r.get("data") or []
        if not items:
            return {"status": 0}
        return items[0]

    def download(self, file_ref):
        """file_ref is what ACE-Step returned: usually /v1/audio?path=..., sometimes a full path on this laptop."""
        if file_ref.startswith("/v1/audio"):
            return http_bytes(self.s.ace_url + file_ref, headers=self._headers())
        if file_ref.startswith("http://127.0.0.1") or file_ref.startswith("http://localhost"):
            return http_bytes(file_ref, headers=self._headers())
        if os.path.isabs(file_ref) and os.path.isfile(file_ref):
            with open(file_ref, "rb") as f:
                return f.read()
        raise RuntimeError("Could not find the song file ACE-Step made: " + file_ref[:120])


def build_request(job, s, use_lm=None):
    """Turn a GH Songsmith job into an ACE-Step /release_task request."""
    use_lm = s.use_lm if use_lm is None else use_lm
    duration = int(job.get("duration") or 150)
    versions = 2 if int(job.get("versions") or 1) == 2 else 1
    language = job.get("language") or "auto"
    instrumental = bool(job.get("instrumental"))

    req = {
        "audio_format": "mp3",
        "batch_size": versions,
        "inference_steps": s.steps,
        "use_random_seed": True,
    }
    if s.model:
        req["model"] = s.model

    if job.get("mode") == "describe":
        # The AI writes the lyrics and style from the description.
        query = (job.get("description") or "").strip()
        minutes, seconds = divmod(duration, 60)
        length = "%d minute%s" % (minutes, "" if minutes == 1 else "s") if minutes else ""
        if seconds:
            length = (length + " " if length else "") + "%d seconds" % seconds
        if not instrumental:
            # ACE-Step treats any description containing "instrumental" or "pure music" as no vocals,
            # even when the Instrumental box is off, so those words are taken out.
            query = re.sub(r"(?i)\w*instrumental\w*|pure (music|instrument\w*)", "", query)
            query = re.sub(r"\s{2,}", " ", query).strip()
        query += ". About " + length + " long."
        query += " Instrumental, no vocals." if instrumental else " With a sung vocal and written lyrics."
        if language == "en" and not instrumental:
            # ACE-Step ignores vocal_language "en" (it is its default) and lets the lyric helper pick, which can
            # be Spanish. It does read a language name inside the description.
            query += " Sung in English."
        req["sample_query"] = query
        req["thinking"] = True
        req["audio_duration"] = duration
        if language != "auto":
            req["vocal_language"] = language
    else:
        req["prompt"] = (job.get("style") or "").strip()
        req["lyrics"] = "[Instrumental]" if instrumental else (job.get("lyrics") or "").strip()
        req["thinking"] = bool(use_lm)
        req["audio_duration"] = duration
        if instrumental:
            req["vocal_language"] = "unknown"
        elif language == "auto":
            req["vocal_language"] = "unknown"
            req["use_cot_language"] = True
        else:
            req["vocal_language"] = language
            req["use_cot_language"] = False
        if job.get("bpm"):
            req["bpm"] = int(job["bpm"])
        if job.get("key"):
            req["key_scale"] = job["key"]
    return req


def parse_result(item):
    """ACE-Step puts the result list in a JSON string. Return (status, list_of_dicts)."""
    status = int(item.get("status", 0) or 0)
    raw = item.get("result")
    entries = []
    if isinstance(raw, str) and raw.strip():
        try:
            entries = json.loads(raw)
        except ValueError:
            entries = []
    elif isinstance(raw, list):
        entries = raw
    entries = [e for e in entries if isinstance(e, dict)]
    return status, entries


def progress_pct(entries):
    """0..1 from what ACE-Step reports, or None while it reports nothing."""
    pct = None
    for e in entries:
        if isinstance(e.get("progress"), (int, float)) and e["progress"] > 0:
            pct = e["progress"] if e["progress"] <= 1 else e["progress"] / 100
    return pct


def progress_text(item, entries, started):
    secs = int(time.time() - started)
    pct = None
    for e in entries:
        if isinstance(e.get("progress"), (int, float)) and e["progress"] > 0:
            pct = e["progress"]
    stage = ""
    for e in entries:
        if e.get("stage"):
            stage = str(e["stage"])
    text = "Making it on the laptop"
    if pct is not None:
        text += " (%d%%)" % round(pct * 100 if pct <= 1 else pct)
    elif stage and stage != "queued":
        text += " (" + stage.replace("_", " ") + ")"
    return text + ", %d:%02d so far" % divmod(secs, 60)


# ---------------------------------------------------------------------------
# Worker loop
# ---------------------------------------------------------------------------

class Worker:
    def __init__(self, s):
        self.s = s
        self.site = Site(s)
        self.ace = AceStep(s)
        self.current_job = None
        self.engine_state = "starting"
        self.stop = threading.Event()
        self.gpu = gpu_name()
        self.update_available = None
        self.update_checked = ""
        self.progress = None   # while a song is made: {"pct": 0..1 or None, "text": "..."}
        self.history = []      # finished songs this session, newest last
        self.site_ok = None    # None until the first answer, then True/False

    def info(self):
        return {
            "name": self.s.laptop_name,
            "gpu": self.gpu,
            "engine": self.engine_state,
            "busy": self.current_job is not None,
            "version": VERSION,
            "update": self.update_available or "",
            "checked": self.update_checked,
        }

    def check_now(self):
        """Look on GitHub for a newer version right now. Returns the release if it is newer, else None."""
        latest = latest_release(self.s.update_repo)
        self.update_checked = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if latest and version_tuple(latest["version"]) > version_tuple(VERSION):
            if self.update_available != latest["version"]:
                log.info("*** Update available: GH Songsmith %s (you have %s). "
                         "Press U here to install it, or double-click Update-Songsmith.bat. ***", latest["version"], VERSION)
            self.update_available = latest["version"]
            return latest
        self.update_available = None
        return None

    def key_loop(self):
        """Press U in the worker window to check for updates (and install one) right away."""
        import msvcrt
        while not self.stop.is_set():
            if msvcrt.kbhit() and msvcrt.getwch().lower() == "u":
                if self.current_job:
                    log.info("A song is being made. Press U again when it is done.")
                    continue
                try:
                    log.info("Checking for updates...")
                    if self.check_now():
                        if install_update(os.path.join(HERE, "songsmith.ini")) == 0:
                            log.info("Close this window and start GH Songsmith again to use the new version.")
                    else:
                        log.info("You have the newest version (%s).", VERSION)
                except Exception as e:
                    log.warning("Update check failed: %s", e)
            self.stop.wait(0.3)

    def start_engine(self):
        """Start ACE-Step in its own window if it is not running (the exe has no .bat to do it)."""
        if os.name != "nt" or not self.s.start_ace or os.environ.get("SONGSMITH_ENGINE_STARTED"):
            return
        bat = os.path.join(self.s.ace_dir, "start_api_server.bat")
        port = int(urllib.parse.urlparse(self.s.ace_url).port or 8001)
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return  # something already listens there: ACE-Step is running or starting
        except OSError:
            pass
        if not os.path.isfile(bat):
            log.warning("Could not find ACE-Step in %s. Set acestep_dir in songsmith.ini, or start ACE-Step yourself.", self.s.ace_dir)
            return
        log.info("Starting ACE-Step in a second window...")
        subprocess.Popen('start "ACE-Step song AI - keep this open" /D "%s" cmd /c start_api_server.bat' % self.s.ace_dir, shell=True)

    # A small thread tells the site "I'm here" every 30 seconds, also while a song is being made.
    def heartbeat_loop(self):
        while not self.stop.wait(30):
            try:
                self.page_asked(self.site.call("heartbeat", timeout=30, info=self.info()))
            except Exception as e:
                log.debug("Heartbeat failed: %s", e)

    # Once at start and then once a day, look on GitHub for a newer version.
    def update_loop(self):
        while True:
            try:
                self.check_now()
            except Exception as e:
                log.debug("Update check failed: %s", e)
            if self.stop.wait(24 * 3600):
                return

    def page_asked(self, reply):
        """The website's "Check for updates" button sets checkUpdate on the next reply."""
        if reply.get("checkUpdate"):
            try:
                self.check_now()
            except Exception as e:
                log.debug("Update check failed: %s", e)

    def run(self):
        threading.Thread(target=self.heartbeat_loop, daemon=True).start()
        if self.s.check_updates:
            threading.Thread(target=self.update_loop, daemon=True).start()
        if os.name == "nt" and sys.stdin and sys.stdin.isatty():
            threading.Thread(target=self.key_loop, daemon=True).start()
        log.info("GH Songsmith worker %s started on %s. Press U in this window to check for updates.", VERSION, self.s.laptop_name)
        self.start_engine()
        log.info("Waiting for ACE-Step at %s ...", self.s.ace_url)
        warned = False
        backoff = self.s.poll_seconds
        while not self.stop.is_set():
            if not self.ace.healthy():
                self.engine_state = "starting"
                if not warned:
                    log.info("ACE-Step is not answering yet. It can take a few minutes to start (longer the first time, while it downloads the models).")
                    warned = True
                try:
                    self.site.call("heartbeat", timeout=30, info=self.info())
                except Exception:
                    pass
                self.stop.wait(10)
                continue
            if warned or self.engine_state != "ready":
                log.info("ACE-Step is ready. Waiting for songs.")
                warned = False
            self.engine_state = "ready"
            try:
                reply = self.site.call("next", info=self.info())
                job = reply.get("job")
                self.page_asked(reply)
                self.site_ok = True
                backoff = self.s.poll_seconds
            except Exception as e:
                self.site_ok = False
                log.warning("Could not reach the GH Songsmith site: %s", e)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 120)
                continue
            if not job:
                self.stop.wait(self.s.poll_seconds)
                continue
            self.make_song(job)

    def make_song(self, job):
        self.current_job = job
        title = job.get("title") or "Untitled"
        log.info("Making \"%s\" (%s, %ss, %s version%s)", title, job.get("mode"), job.get("duration"),
                 job.get("versions"), "" if job.get("versions") == 1 else "s")
        started = time.time()
        try:
            gpu_warning = low_gpu_memory()
            if gpu_warning:
                log.warning(gpu_warning)
            try:
                entries = self.run_ace(job, started, build_request(job, self.s))
            except (Stalled, LmFailed) as e:
                # The lyric helper is the usual culprit. For "I have lyrics" songs, try once without it.
                if job.get("mode") == "describe" or not self.s.use_lm:
                    raise
                log.warning("%s Trying again without the lyric helper.", e)
                self.site.call("progress", id=job["id"], text="Stuck, trying again without the lyric helper", info=self.info())
                entries = self.run_ace(job, time.time(), build_request(job, self.s, use_lm=False))
            files = [e.get("file") for e in entries if e.get("file")]
            if not files:
                raise RuntimeError("ACE-Step finished but gave no audio file.")
            first = entries[0]
            caption = first.get("prompt") or ""
            lyrics = first.get("lyrics") or ""
            metas = first.get("metas") or {}

            try:
                self.site.call("progress", id=job["id"], text="Saving to Google Drive", info=self.info())
            except Exception:
                pass

            file_ids, paths, chords = [], [], []
            for i, ref in enumerate(files[:2]):
                audio = self.ace.download(ref)
                ext = guess_ext(ref, audio)
                paths.append(self.save_copy(title, i, ext, audio))
                try:
                    self.site.call("progress", id=job["id"], text="Working out the chords", info=self.info())
                except Exception:
                    pass
                chords.append(detect_chords(audio, ext, metas.get("bpm"), self.s.ace_dir))
                file_id = self.upload_with_retry(job["id"], i, ext, audio)
                file_ids.append(file_id)

            self.site.call("complete", id=job["id"], fileIds=file_ids, caption=caption, lyrics=lyrics,
                           metas=clean_metas(dict(metas, chords=chords)), info=self.info())
            log.info("Done: \"%s\" in %d:%02d", title, *divmod(int(time.time() - started), 60))
            self.history.append({"title": title, "status": "ready", "secs": int(time.time() - started), "at": time.time(), "error": "", "paths": [p for p in paths if p]})
        except KeyboardInterrupt:
            log.info("Stopping: putting \"%s\" back in line.", title)
            try:
                self.site.call("release", id=job["id"], timeout=20)
            except Exception:
                pass
            raise
        except Exception as e:
            log.error("Failed: \"%s\": %s", title, e)
            self.history.append({"title": title, "status": "failed", "secs": int(time.time() - started), "at": time.time(), "error": friendly_error(e)})
            try:
                self.site.call("fail", id=job["id"], error=friendly_error(e), info=self.info())
            except Exception as e2:
                log.error("Could not tell the site about the failure: %s", e2)
        finally:
            self.current_job = None
            self.progress = None

    def run_ace(self, job, started, request):
        """Send one request to ACE-Step and wait for the finished entries. Raises Stalled if it stops moving."""
        task_id = self.ace.submit(request)
        log.info("ACE-Step task %s", task_id)
        last_progress = 0
        deadline = started + self.s.max_minutes * 60
        seen, moved = None, time.time()
        while True:
            if self.stop.is_set():
                raise KeyboardInterrupt
            item = self.ace.query(task_id)
            status, entries = parse_result(item)
            if status == 1:
                return entries
            if status == 2:
                err = ""
                for e in entries:
                    err = err or e.get("error") or ""
                text = "ACE-Step could not make the song. " + (err or str(item.get("progress_text") or ""))[:300]
                # The lyric helper failing (often "Insufficient KV cache": not enough graphics memory for it) is worth a retry without it.
                raise (LmFailed if re.search(r"kv cache|llm_inference|5hz lm", text, re.I) else RuntimeError)(text)
            sig = json.dumps([item.get("progress_text"), [(e.get("progress"), e.get("stage")) for e in entries]])
            if sig != seen:
                seen, moved = sig, time.time()
            if time.time() - moved > self.s.stall_minutes * 60:
                raise Stalled("ACE-Step has not moved for %d minutes." % self.s.stall_minutes)
            if time.time() > deadline:
                raise RuntimeError("It took longer than %d minutes, so it was stopped." % self.s.max_minutes)
            self.progress = {"pct": progress_pct(entries), "text": progress_text(item, entries, started)}
            if time.time() - last_progress > 10:
                last_progress = time.time()
                try:
                    self.site.call("progress", id=job["id"], text=progress_text(item, entries, started), info=self.info())
                except Exception as e:
                    log.debug("Progress update failed: %s", e)
            time.sleep(2)

    def upload_with_retry(self, song_id, index, ext, audio):
        b64 = base64.b64encode(audio).decode("ascii")
        last = None
        for attempt in range(4):
            try:
                return self.site.call("upload", timeout=300, id=song_id, index=index, ext=ext, b64=b64)["fileId"]
            except Exception as e:
                last = e
                log.warning("Upload try %d failed: %s", attempt + 1, e)
                time.sleep(5 * (attempt + 1))
        raise RuntimeError("Could not save the song to Google Drive: %s" % last)

    def save_copy(self, title, index, ext, audio):
        """Keep a copy on the laptop (the app plays these). Returns the path, or '' if it could not be saved."""
        try:
            folder = os.path.expandvars(os.path.expanduser(self.s.copy_folder))
            os.makedirs(folder, exist_ok=True)
            safe = re.sub(r'[\\/:*?"<>|]+', " ", title).strip()[:80] or "Song"
            stamp = time.strftime("%Y-%m-%d %H-%M")
            path = os.path.join(folder, "%s (v%d) %s.%s" % (safe, index + 1, stamp, ext))
            with open(path, "wb") as f:
                f.write(audio)
            log.info("Saved a copy: %s", path)
            return path
        except Exception as e:
            log.warning("Could not save a copy on the laptop: %s", e)
            return ""


# Runs inside ACE-Step's own Python, which already has numpy, scipy and soundfile (so the exe stays small).
CHORD_SCRIPT = r"""
import sys, json, math
import numpy as np, soundfile as sf
from scipy.signal import resample_poly
path, bpm = sys.argv[1], float(sys.argv[2] or 100)
x, sr = sf.read(path, always_2d=True); x = x.mean(1).astype("float32")
T = 11025; g = math.gcd(int(sr), T); x = resample_poly(x, T // g, int(sr) // g).astype("float32")
N, HOP = 4096, 1024
w = np.lib.stride_tricks.sliding_window_view(x, N)[::HOP]
mag = np.abs(np.fft.rfft(w * np.hanning(N), axis=1))
f = np.fft.rfftfreq(N, 1.0 / T); sel = (f >= 65) & (f <= 1000)
pc = np.round(12 * np.log2(f[sel] / 440.0) + 69).astype(int) % 12
P = np.zeros((sel.sum(), 12)); P[np.arange(sel.sum()), pc] = 1
chroma = np.sqrt(mag[:, sel] / (mag.max() + 1e-9)) @ P
seg = max(2, int(round(2 * 60.0 / max(60.0, min(200.0, bpm)) / (HOP / T))))
n = len(chroma) // seg
c = chroma[: n * seg].reshape(n, seg, 12).mean(1)
c = c - c.mean(1, keepdims=True)  # what stands out in each slice, not the overall loudness
c /= np.linalg.norm(c, axis=1, keepdims=True) + 1e-9
names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
maj = np.array([1, 0, 0, 0, .8, 0, 0, .9, 0, 0, 0, 0.]); mnr = np.array([1, 0, 0, .8, 0, 0, 0, .9, 0, 0, 0, 0.])
maj, mnr = maj - maj.mean(), mnr - mnr.mean()
tpl = np.array([np.roll(maj, k) for k in range(12)] + [np.roll(mnr, k) for k in range(12)])
tpl /= np.linalg.norm(tpl, axis=1, keepdims=True)
label = names + [m + "m" for m in names]
score = c @ tpl.T
stay = 0.15  # a chord must beat the current one by this much to change
best = np.zeros((n, 24)); back = np.zeros((n, 24), int)
best[0] = score[0]
for i in range(1, n):
    for s in range(24):
        keep = best[i - 1, s]; move = best[i - 1].max() - stay
        back[i, s] = s if keep >= move else int(best[i - 1].argmax())
        best[i, s] = max(keep, move) + score[i, s]
path_ = [int(best[-1].argmax())]
for i in range(n - 1, 0, -1): path_.append(int(back[i, path_[-1]]))
path_.reverse()
step = seg * HOP / T; out = []
for i, s in enumerate(path_):
    if not out or out[-1][1] != label[s]: out.append([round(i * step, 1), label[s]])
print(json.dumps(out))
"""


def detect_chords(audio, ext, bpm, acestep_dir):
    """Estimated chord changes as 'seconds:chord,...', or '' if it cannot be done. Never raises: chords are a bonus."""
    py = os.path.join(acestep_dir or "", "python_embeded", "python.exe")
    if not os.path.isfile(py):
        return ""
    import tempfile
    tmp = tempfile.mkdtemp(prefix="songsmith-")
    try:
        code, mp3 = os.path.join(tmp, "chords.py"), os.path.join(tmp, "song." + ext)
        with open(code, "w") as f:
            f.write(CHORD_SCRIPT)
        with open(mp3, "wb") as f:
            f.write(audio)
        flags = 0x08000000 if os.name == "nt" else 0
        r = subprocess.run([py, code, mp3, str(bpm or 100)], capture_output=True, text=True, timeout=180, cwd=tmp, creationflags=flags)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "no output").strip().splitlines()[-1])
        return ",".join("%s:%s" % (t, c) for t, c in json.loads(r.stdout.strip().splitlines()[-1]))[:9000]
    except Exception as e:
        log.warning("Could not work out the chords: %s", e)
        return ""
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


class Stalled(RuntimeError):
    pass


class LmFailed(RuntimeError):
    pass


def low_gpu_memory(min_free_mib=4000):
    """A warning if the graphics card has little free memory (another app is using it), else ''."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10)
        free = int(out.stdout.strip().splitlines()[0])
    except Exception:
        return ""
    if free < min_free_mib:
        return "Only %d MB of graphics memory is free. Close other apps that use the graphics card (GH Scribe, Stem Splitter, games)." % free
    return ""


def gpu_name():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip().splitlines()[0][:80] if out.returncode == 0 and out.stdout.strip() else ""
    except Exception:
        return ""


def guess_ext(ref, audio):
    m = re.search(r"\.(mp3|wav|flac|opus|ogg|m4a)(?:$|[&?%])", urllib.parse.unquote(ref).lower())
    if m:
        return m.group(1)
    if audio[:3] == b"ID3" or audio[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "mp3"
    if audio[:4] == b"RIFF":
        return "wav"
    if audio[:4] == b"fLaC":
        return "flac"
    return "mp3"


def clean_metas(m):
    out = {}
    for k in ("bpm", "duration", "keyscale", "timesignature", "genres"):
        v = m.get(k) if isinstance(m, dict) else None
        if v not in (None, ""):
            out[k] = v if isinstance(v, (int, float)) else str(v)[:80]
    chords = m.get("chords") if isinstance(m, dict) else None
    if isinstance(chords, list) and any(chords):
        out["chords"] = [str(c)[:9000] for c in chords[:2]]
    return out


def friendly_error(e):
    text = str(e)
    low = text.lower()
    if "out of memory" in low or "cuda oom" in low:
        return "The laptop ran out of graphics memory. Try a shorter song or 1 version."
    if "kv cache" in low:
        return "The lyric helper did not fit in the laptop's graphics memory. Use 'I have lyrics' (the worker retries without the helper), or close other apps that use the graphics card."
    if "5hz lm init failed" in low:
        return "The lyric helper (LM) could not start on the laptop. Use 'I have lyrics', or set use_thinking = no in songsmith.ini."
    if isinstance(e, Stalled):
        return "The song AI got stuck and stopped moving. Close the ACE-Step window, start GH Songsmith again, and press Try again."
    if isinstance(e, urllib.error.URLError):
        return "The laptop lost its connection while making the song."
    return text[:400]


# ---------------------------------------------------------------------------
# Updates from GitHub releases
# ---------------------------------------------------------------------------

def version_tuple(v):
    nums = re.findall(r"\d+", str(v))[:3]
    return tuple(int(n) for n in nums) + (0,) * (3 - len(nums))


def latest_release(repo):
    """The newest version published on the repo's main branch (the VERSION file), or None.
    No GitHub release is needed: the exe is committed to dist/ and the zip is main itself."""
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        return None
    try:
        text = http_bytes("https://raw.githubusercontent.com/%s/main/VERSION" % repo, timeout=20).decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as e:
        if e.code == 404:  # no VERSION file yet (or the repo is private)
            return None
        raise
    if not re.match(r"^\d+\.\d+(\.\d+)?$", text):
        return None
    return {"version": text,
            "zip_url": "https://github.com/%s/archive/refs/heads/main.zip" % repo,
            "exe_url": "https://raw.githubusercontent.com/%s/main/dist/GH-Songsmith.exe" % repo,
            "page": "https://github.com/%s" % repo}


# Files in the laptop folder that an update may replace. songsmith.ini is never touched.
UPDATABLE = ("songsmith_worker.py", "Start-Songsmith.bat", "Update-Songsmith.bat", "songsmith.example.ini")


def install_exe_update(latest):
    """Replace GH-Songsmith.exe with the newest one. A running exe can be renamed, so the old one is moved aside first."""
    if not latest.get("exe_url"):
        print("Version %s is out, but there is no GH-Songsmith.exe for it yet. Try again later." % latest["version"])
        return 1
    print("Downloading GH Songsmith %s..." % latest["version"])
    data = http_bytes(latest["exe_url"], timeout=300)
    if data[:2] != b"MZ":
        print("That download isn't a program file. Nothing was changed.")
        return 1
    exe = sys.executable
    backup = os.path.join(HERE, "backup-" + VERSION)
    os.makedirs(backup, exist_ok=True)
    os.replace(exe, os.path.join(backup, os.path.basename(exe)))
    with open(exe, "wb") as f:
        f.write(data)
    print("Done. GH Songsmith is now version %s (the old one is in %s). Start it again." % (latest["version"], backup))
    return 0


def install_update(settings_path):
    """Download the newest release zip and replace the laptop files. Run by Update-Songsmith.bat."""
    import io
    import shutil
    import zipfile

    repo = DEFAULT_UPDATE_REPO
    if os.path.exists(settings_path):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(settings_path, encoding="utf-8")
        repo = cp.get("updates", "github_repo", fallback="").strip() or DEFAULT_UPDATE_REPO

    print("Checking GitHub (%s) for the newest GH Songsmith..." % repo)
    latest = latest_release(repo)
    if not latest:
        print("Could not find a published version. Nothing to do.")
        return 1
    if version_tuple(latest["version"]) <= version_tuple(VERSION):
        print("You already have the newest version (%s)." % VERSION)
        return 0
    if FROZEN:
        return install_exe_update(latest)
    print("Downloading GH Songsmith %s..." % latest["version"])
    data = http_bytes(latest["zip_url"], timeout=300)
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    laptop = [n for n in names if re.match(r"^[^/]+/laptop/[^/]+$", n)]
    if not any(n.endswith("/laptop/songsmith_worker.py") for n in laptop):
        print("That zip doesn't look like a GH Songsmith package. Nothing was changed.")
        return 1

    backup = os.path.join(HERE, "backup-" + VERSION)
    os.makedirs(backup, exist_ok=True)
    for n in laptop:
        base = n.rsplit("/", 1)[1]
        if base not in UPDATABLE:
            continue
        target = os.path.join(HERE, base)
        if os.path.exists(target):
            shutil.copy2(target, os.path.join(backup, base))
        with open(target, "wb") as f:
            f.write(z.read(n))
        print("  updated " + base)

    # Keep the website files and guide next to it, so you can see if they changed.
    web = os.path.join(HERE, "website-files")
    os.makedirs(web, exist_ok=True)
    changed = []
    for n in names:
        m = re.match(r"^[^/]+/(apps-script/[^/]+|SETUP\.md)$", n)
        if not m:
            continue
        base = m.group(1).rsplit("/", 1)[-1]
        target = os.path.join(web, base)
        new = z.read(n)
        old = open(target, "rb").read() if os.path.exists(target) else None
        if old != new and base == "Code.gs":
            changed.append(base)
        with open(target, "wb") as f:
            f.write(new)

    print("")
    print("Done. GH Songsmith is now version %s. Your old files are in %s." % (latest["version"], backup))
    print("The website files for this version are in the website-files folder.")
    if changed:
        print("The Apps Script file changed: " + ", ".join(changed) + ".")
        print("Paste it into your Apps Script project and deploy a new version (see SETUP.md).")
    print("Start GH Songsmith again with Start-Songsmith.bat.")
    return 0


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(os.path.join(HERE, "songsmith-worker.log"), encoding="utf-8"),
        ],
    )


def main():
    config = os.environ.get("SONGSMITH_CONFIG") or os.path.join(HERE, "songsmith.ini")
    if "--version" in sys.argv:
        print(VERSION)
        return
    if "--update" in sys.argv:
        sys.exit(install_update(config))
    setup_logging()
    try:
        worker = Worker(Settings(config))
    except SystemExit as e:
        print(e)
        if FROZEN:  # a double-clicked exe would close the window before it can be read
            input("Press Enter to close this window.")
        raise SystemExit(1)

    def on_signal(signum, frame):
        worker.stop.set()

    signal.signal(signal.SIGINT, on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, on_signal)
    try:
        worker.run()
    except KeyboardInterrupt:
        pass
    log.info("GH Songsmith worker stopped.")


if __name__ == "__main__":
    main()
