"""
GH Songsmith laptop app: the window version of the worker.

It does what songsmith_worker.py does (takes songs from the website's queue and has
ACE-Step make them), but shows it in a window instead of two black console windows,
and starts ACE-Step quietly in the background. Python's own tkinter only, so GH-Songsmith.exe
needs nothing installed.
"""

import contextlib
import io
import logging
import math
import os
import queue
import random
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

import songsmith_worker as sw
import tray as trayicon

HERE = sw.HERE
INI = os.environ.get("SONGSMITH_CONFIG") or os.path.join(HERE, "songsmith.ini")
SITE = "https://ghsongsmith.marksph.art/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# One quiet warm-grey ramp, one accent (the site's teal), brass for "waiting on something".
BG, SURFACE, LINE = "#111214", "#18191b", "#2a2b2d"
INK, INK2, INK3 = "#ecebe8", "#b4b3ae", "#8c8c88"
ACCENT, ACCENT_DOWN, ACCENT_SOFT = "#3dbba8", "#2f9a8a", "#173a36"
BRASS, BAD = "#d9a441", "#f0786b"
IDLE_BAR = "#2c2d2f"
RAISED, FIELD = "#202124", "#131416"
SANS, SEMI, MONO = "Segoe UI", "Segoe UI Semibold", "Consolas"

INI_TEXT = """; GH Songsmith laptop settings (written by the app)
[site]
web_app_url = {url}
worker_key = {key}

[acestep]
api_url = http://127.0.0.1:8001
api_key =
use_thinking = yes
inference_steps = 8
model =
acestep_dir = {ace}
start_acestep = yes
keep_acestep_running = no

[worker]
poll_seconds = 5
max_minutes_per_song = 15
stall_minutes = 5
laptop_name =
save_copies_to = %USERPROFILE%\\Music\\GH Songsmith

[updates]
check_for_updates = yes
github_repo =
"""


def ini_value(name, text):
    for line in text.splitlines():
        if line.strip().startswith(name + " ") or line.strip().startswith(name + "="):
            return line.split("=", 1)[1].strip()
    return ""


class QueueHandler(logging.Handler):
    def __init__(self, q):
        super().__init__(logging.INFO)
        self.q = q

    def emit(self, record):
        self.q.put((record.created, record.levelno, record.getMessage()))


def set_ini(key, value):
    """Change one line of songsmith.ini, or add it under [acestep]."""
    import re
    text = open(INI, encoding="utf-8").read()
    if re.search(r"^%s\s*=" % key, text, re.M):
        text = re.sub(r"^%s\s*=.*$" % key, lambda m: "%s = %s" % (key, value), text, flags=re.M)
    else:
        text = text.replace("[acestep]", "[acestep]\n%s = %s" % (key, value), 1)
    with open(INI, "w", encoding="utf-8") as f:
        f.write(text)


class Engine:
    """ACE-Step, started in the background without a window. Never started twice, and stopped when the app closes
    (unless the user chose to keep it loaded, which makes the next start instant)."""

    def __init__(self, settings):
        self.s = settings
        self.proc = None
        self.adopted = []   # leftovers of an earlier run of this app that we wait for and stop later
        self.error = ""
        self.port = int(urllib.parse.urlparse(settings.ace_url).port or 8001)

    def listening(self):
        try:
            socket.create_connection(("127.0.0.1", self.port), 1).close()
            return True
        except OSError:
            return False

    def find_running(self):
        """[(pid, parent_alive)] for ACE-Step servers already running from this folder."""
        d = self.s.ace_dir.replace("'", "''")
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
              "Where-Object { $_.CommandLine -like '*%s*api_server.py*' } | "
              "ForEach-Object { '{0},{1}' -f $_.ProcessId, [bool](Get-Process -Id $_.ParentProcessId -ErrorAction SilentlyContinue) }" % d)
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30,
                                 creationflags=NO_WINDOW).stdout
        except Exception:
            return []
        found = []
        for line in out.split():
            pid, _, alive = line.partition(",")
            if pid.isdigit():
                found.append((int(pid), alive.strip().lower() == "true"))
        return found

    def start(self):
        log = logging.getLogger("songsmith")
        if not self.s.start_ace or self.listening():
            return
        if self.proc and self.proc.poll() is None:
            return  # ours, still loading
        running = self.find_running()
        if running:
            # Already loading (earlier run, or one the user started by hand): wait for it instead of starting a second one.
            self.adopted = [pid for pid, parent_alive in running if not parent_alive]
            log.info("The song AI is already loading. Waiting for it.")
            return
        d = self.s.ace_dir
        py = os.path.join(d, "python_embeded", "python.exe")
        script = os.path.join(d, "acestep", "api_server.py")
        if os.path.isfile(py) and os.path.isfile(script):
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            path = os.path.join(HERE, "acestep.log")
            out = open(path, "wb")  # a file, not a pipe: the song AI keeps running if this app closes
            self.proc = subprocess.Popen([py, "-u", script, "--host", "127.0.0.1", "--port", str(self.port)], cwd=d, env=env,
                                         stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            out.close()
            threading.Thread(target=self._tail, args=(path,), daemon=True).start()
            log.info("Starting the song AI (ACE-Step). This usually takes about a minute.")
        elif os.path.isfile(os.path.join(d, "start_api_server.bat")):
            # An install without the embedded Python needs its own console.
            subprocess.Popen('start "ACE-Step song AI - keep this open" /D "%s" cmd /c start_api_server.bat' % d, shell=True)
        else:
            self.error = "Could not find ACE-Step in %s" % d
            log.warning("%s. Set the ACE-Step folder in Settings.", self.error)

    def _tail(self, path):
        """Pass ACE-Step's error lines to the activity log while it runs."""
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            while self.proc and self.proc.poll() is None:
                line = f.readline()
                if not line:
                    time.sleep(0.5)
                    continue
                if " | ERROR " in line and "Traceback" not in line:
                    logging.getLogger("songsmith").warning("Song AI: %s", line.rstrip().split(" | ", 2)[-1][:200])

    def stop(self):
        if self.s.keep_ace:
            return
        pids = ([self.proc.pid] if self.proc and self.proc.poll() is None else []) + self.adopted
        for pid in pids:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], creationflags=NO_WINDOW, capture_output=True)


def gpu_status():
    """(name, free MB) from nvidia-smi, or ("", None)."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        name, free = out.stdout.strip().splitlines()[0].rsplit(",", 1)
        return name.replace("NVIDIA GeForce ", "").replace(" Laptop GPU", "").strip(), int(free)
    except Exception:
        return "", None


def fmt_clock(secs):
    return "%d:%02d" % divmod(int(secs), 60)


def ago(t):
    d = time.time() - t
    return "just now" if d < 60 else "%d min ago" % (d // 60) if d < 3600 else "%d h ago" % (d // 3600)


class App:
    def __init__(self):
        import tkinter as tk
        self.tk = tk
        try:  # crisp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.root = tk.Tk()
        self.f = self.root.winfo_fpixels("1i") / 96.0
        self.root.title(os.environ.get("SONGSMITH_WINDOW_TITLE") or "GH Songsmith")  # the override is for tests
        self.root.configure(bg=BG)
        self.root.geometry("%dx%d" % (self.px(940), self.px(640)))
        self.root.minsize(self.px(820), self.px(560))
        try:
            self.root.iconbitmap(sys.executable if sw.FROZEN else os.path.join(HERE, "icon.ico"))
        except Exception:
            pass
        try:  # dark title bar to match (Windows 10 build 18985 and later)
            import ctypes
            self.root.update()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
        except Exception:
            pass
        self.logq = queue.Queue()
        self.log_lines = []
        self.worker = None
        self.engine = None
        self.thread = None
        self.paused = False
        self.tray = trayicon.Tray(paused=lambda: self.paused)
        self.has_tray = self.tray.start()
        self.update_msg = ""
        self.update_state = "idle"     # idle, checking, available, installing, done
        self.gpu = ("", None)
        self.last_sig = None
        self.wave_title = None
        self.wave = []
        self.show_log = False
        self.started_at = time.time()
        lg = logging.getLogger("songsmith")
        lg.setLevel(logging.INFO)
        lg.addHandler(QueueHandler(self.logq))
        try:
            fh = logging.FileHandler(os.path.join(HERE, "songsmith-worker.log"), encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
            lg.addHandler(fh)
        except OSError:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build_shell()
        if os.path.exists(INI):
            self.start_worker()
        else:
            self.show_connect()
        threading.Thread(target=self.gpu_loop, daemon=True).start()
        self.tick()

    # ---------- sizes and small widgets ----------

    def px(self, n):
        return int(round(n * self.f))

    def font(self, size, family=SANS):
        return (family, size)

    def label(self, parent, text="", size=10, color=INK, family=SANS, bg=None, **kw):
        kw.setdefault("anchor", "w")
        return self.tk.Label(parent, text=text, font=self.font(size, family), fg=color, bg=bg or parent["bg"], **kw)

    def card(self, parent):
        return self.tk.Frame(parent, bg=SURFACE, highlightbackground=LINE, highlightthickness=1)

    def button(self, parent, text, command, primary=False):
        tk = self.tk
        base, hover = (INK, "#ffffff") if primary else (SURFACE, RAISED)
        b = tk.Button(parent, text=text, command=command, font=self.font(10, SEMI if primary else SANS), relief="flat", bd=0,
                      bg=base, fg=BG if primary else INK, activebackground=hover,
                      activeforeground=BG if primary else INK, cursor="hand2", pady=self.px(8),
                      highlightthickness=0 if primary else 1, highlightbackground=LINE, highlightcolor=ACCENT)
        b.bind("<Enter>", lambda e: b.configure(bg=hover))
        b.bind("<Leave>", lambda e: b.configure(bg=base))
        return b

    # ---------- layout ----------

    def build_shell(self):
        tk, px = self.tk, self.px
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=px(28), pady=(px(20), px(12)))
        self.label(head, "GH Songsmith", 15, INK, SEMI).pack(side="left")
        self.label(head, "v" + sw.VERSION, 9, INK3).pack(side="left", padx=(px(8), 0), pady=(px(4), 0))
        chip = tk.Frame(head, bg=BG)
        chip.pack(side="right")
        self.dot = tk.Canvas(chip, width=px(10), height=px(10), bg=BG, highlightthickness=0)
        self.dot.pack(side="left", padx=(0, px(8)))
        self.dot_item = self.dot.create_oval(1, 1, px(10) - 1, px(10) - 1, fill=INK3, width=0)
        self.state_label = self.label(chip, "Starting", 10, INK2)
        self.state_label.pack(side="left")

        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=px(28))

        self.foot = foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=px(28), pady=(px(8), px(14)))
        self.log_btn = tk.Button(foot, text="Show activity", command=self.toggle_log, font=self.font(9), relief="flat", bd=0,
                                 bg=BG, fg=INK2, activebackground=BG, activeforeground=INK, cursor="hand2")
        self.log_btn.pack(side="left")
        self.keep_var = tk.BooleanVar(value=False)
        self.keep_box = tk.Checkbutton(foot, text="Keep the song AI loaded after I quit",
                                       variable=self.keep_var, command=self.keep_changed, font=self.font(9), bg=BG, fg=INK2,
                                       activebackground=BG, activeforeground=INK, selectcolor=SURFACE, relief="flat", bd=0, cursor="hand2")
        self.keep_box.pack(side="right")
        self.auto_var = tk.BooleanVar(value=trayicon.autostart_enabled() if sw.FROZEN else False)
        self.auto_box = tk.Checkbutton(foot, text="Start with Windows", variable=self.auto_var, command=self.auto_changed, font=self.font(9),
                                       bg=BG, fg=INK2, activebackground=BG, activeforeground=INK, selectcolor=SURFACE, relief="flat", bd=0,
                                       cursor="hand2", state="normal" if sw.FROZEN else "disabled")
        self.auto_box.pack(side="right", padx=(0, px(16)))
        self.log_box = tk.Text(self.root, height=9, font=(MONO, 9), bg=SURFACE, fg=INK2, relief="flat", wrap="word",
                               highlightbackground=LINE, highlightthickness=1, padx=px(10), pady=px(8), state="disabled")
        self.log_box.tag_configure("warn", foreground=BAD)

    def clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()
        self.last_sig = None

    def build_main(self):
        tk, px = self.tk, self.px
        self.clear_body()
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, weight=0, minsize=px(280))
        self.body.grid_rowconfigure(0, weight=1)
        left = tk.Frame(self.body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(20)))
        right = tk.Frame(self.body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        # The one rich thing on the screen: the song being made.
        now = self.card(left)
        now.pack(fill="x")
        inner = tk.Frame(now, bg=SURFACE)
        inner.pack(fill="x", padx=px(24), pady=px(22))
        self.now_kicker = self.label(inner, "Now making", 9, INK3)
        self.now_kicker.pack(fill="x")
        self.now_title = self.label(inner, "Waiting for songs", 18, INK, SEMI)
        self.now_title.pack(fill="x", pady=(px(2), 0))
        self.now_sub = self.label(inner, "", 10, INK2)
        self.now_sub.pack(fill="x", pady=(px(2), px(16)))
        self.wavebox = tk.Canvas(inner, height=px(72), bg=SURFACE, highlightthickness=0)
        self.wavebox.pack(fill="x")
        self.now_meta = self.label(inner, "", 9, INK3)
        self.now_meta.pack(fill="x", pady=(px(12), 0))

        recent = self.card(left)
        recent.pack(fill="both", expand=True, pady=(px(16), 0))
        rin = tk.Frame(recent, bg=SURFACE)
        rin.pack(fill="both", expand=True, padx=px(24), pady=px(20))
        self.label(rin, "Recent songs", 11, INK, SEMI).pack(fill="x", pady=(0, px(8)))
        self.rows = tk.Frame(rin, bg=SURFACE)
        self.rows.pack(fill="both", expand=True)

        laptop = self.card(right)
        laptop.pack(fill="x")
        lin = tk.Frame(laptop, bg=SURFACE)
        lin.pack(fill="x", padx=px(20), pady=px(18))
        self.label(lin, "This laptop", 11, INK, SEMI).pack(fill="x", pady=(0, px(8)))
        self.facts = {}
        for key, name in (("site", "Website"), ("ai", "Song AI"), ("gpu", "Graphics card"), ("version", "Version")):
            row = tk.Frame(lin, bg=SURFACE)
            row.pack(fill="x", pady=px(4))
            self.label(row, name, 10, INK2).pack(side="left")
            v = self.label(row, "", 10, INK, anchor="e")
            v.pack(side="right")
            self.facts[key] = v

        self.update_line = self.label(right, "", 9, INK2, justify="left", wraplength=px(270))
        self.update_line.pack(fill="x", pady=(px(12), 0))
        actions = tk.Frame(right, bg=BG)
        actions.pack(fill="x", pady=(px(12), 0))
        self.pause_btn = self.button(actions, "Pause", self.toggle_pause, primary=True)
        self.pause_btn.pack(fill="x")
        self.update_btn = self.button(actions, "Check for updates", self.update_clicked)
        self.update_btn.pack(fill="x", pady=(px(8), 0))
        for text, cmd in (("Open the website", lambda: webbrowser.open(SITE)), ("Songs folder", self.open_songs),
                          ("Settings", self.open_settings)):
            self.button(actions, text, cmd).pack(fill="x", pady=(px(8), 0))

    def show_connect(self):
        """First run: ask for the two values the app needs, instead of editing a file."""
        tk, px = self.tk, self.px
        self.clear_body()
        self.set_state("Not connected yet", INK3)
        box = self.card(self.body)
        box.pack(anchor="nw", pady=px(8))
        inn = tk.Frame(box, bg=SURFACE)
        inn.pack(padx=px(32), pady=px(28))
        self.label(inn, "Connect this laptop", 18, INK, SEMI).pack(fill="x")
        self.label(inn, "Paste the two values from your Apps Script setup. SETUP.md, step 3, explains where they are.", 10, INK2,
                   wraplength=px(560), justify="left").pack(fill="x", pady=(px(4), px(20)))
        self.fields = {}
        ace = r"C:\ACE-Step-1.5"
        for d in (os.path.join(HERE, "ACESTEP"), r"C:\ACE-Step-1.5", r"D:\ACE-Step-1.5"):
            if os.path.isfile(os.path.join(d, "start_api_server.bat")):
                ace = d
                break
        for key, name, default in (("url", "Web app address", ""), ("key", "Worker key", ""), ("ace", "ACE-Step folder", ace)):
            self.label(inn, name, 9, INK2).pack(fill="x", pady=(px(8), px(2)))
            e = tk.Entry(inn, font=self.font(10), relief="flat", bg=FIELD, fg=INK, insertbackground=INK,
                         highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT, width=64)
            e.insert(0, default)
            e.pack(fill="x", ipady=px(6))
            self.fields[key] = e
        self.connect_msg = self.label(inn, "", 9, BAD, wraplength=px(560), justify="left")
        self.connect_msg.pack(fill="x", pady=(px(10), 0))
        self.button(inn, "Save and start", self.save_connect, primary=True).pack(anchor="w", pady=(px(12), 0), ipadx=px(16))

    def save_connect(self):
        v = {k: e.get().strip() for k, e in self.fields.items()}
        with open(INI, "w", encoding="utf-8") as f:
            f.write(INI_TEXT.format(url=v["url"], key=v["key"], ace=v["ace"]))
        try:
            sw.Settings(INI)
        except SystemExit as e:
            os.remove(INI)
            self.connect_msg.configure(text=str(e).split("\n", 1)[-1].replace("- ", "").strip())
            return
        self.start_worker()

    # ---------- worker control ----------

    def start_worker(self):
        try:
            settings = sw.Settings(INI)
        except SystemExit as e:
            self.show_connect()
            self.connect_msg.configure(text=str(e).replace("\n- ", " ").strip())
            return
        os.environ["SONGSMITH_ENGINE_STARTED"] = "1"  # this app starts ACE-Step itself, the worker must not
        self.build_main()
        self.engine = self.engine or Engine(settings)
        self.engine.s = settings
        self.keep_var.set(settings.keep_ace)
        threading.Thread(target=self.engine.start, daemon=True).start()
        self.worker = sw.Worker(settings)
        self.started_at = time.time()
        self.paused = False

        def run():
            try:
                self.worker.run()
            except KeyboardInterrupt:
                pass
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        self.pause_btn.configure(text="Pause")

    def stop_worker(self):
        if self.worker:
            self.worker.stop.set()
        if self.thread:
            self.thread.join(15)

    def toggle_pause(self):
        if not self.paused:
            if self.worker and self.worker.current_job and not self.ask("Pause now?", "A song is being made. It goes back in line and starts again when you resume."):
                return
            self.pause_btn.configure(text="Pausing...", state="disabled")
            self.root.update_idletasks()
            threading.Thread(target=self._pause, daemon=True).start()
        else:
            self.start_worker()

    def _pause(self):
        self.stop_worker()
        self.paused = True
        self.root.after(0, lambda: self.pause_btn.configure(text="Resume", state="normal"))

    def ask(self, title, text):
        from tkinter import messagebox
        return messagebox.askokcancel(title, text, parent=self.root)

    def on_close(self):
        """The window's X: with a tray icon the app keeps working in the background. Quit is in the tray menu."""
        if self.has_tray:
            self.root.withdraw()
        else:
            self.quit_app()

    def show_window(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def quit_app(self):
        if self.worker and self.worker.current_job and not self.ask("Close GH Songsmith?", "A song is being made. It goes back in line."):
            return
        self.stop_worker()
        if self.engine:
            self.engine.stop()
        self.tray.stop()
        self.closing = True
        self.root.destroy()

    # ---------- buttons ----------

    def auto_changed(self):
        try:
            trayicon.set_autostart(self.auto_var.get(), trayicon.autostart_command())
        except Exception as e:
            self.auto_var.set(not self.auto_var.get())
            logging.getLogger("songsmith").warning("Could not change start with Windows: %s", e)

    def play_file(self, path):
        """Open a finished song in the laptop's own music player."""
        if os.path.isfile(path):
            os.startfile(path)
        else:
            logging.getLogger("songsmith").warning("That song file is no longer at %s", path)

    def open_songs(self):
        folder = os.path.expandvars(os.path.expanduser(self.worker.s.copy_folder)) if self.worker else ""
        if folder:
            os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        else:
            webbrowser.open(SITE)

    def open_settings(self):
        if os.path.exists(INI):
            subprocess.Popen(["notepad", INI])
            logging.getLogger("songsmith").info("Settings open in Notepad. Close and reopen GH Songsmith after saving.")

    def update_clicked(self):
        if self.update_state in ("checking", "installing"):
            return
        if self.update_state == "done":
            self.restart()
            return
        if self.update_state == "available":
            self.set_update("installing", "Downloading the update...")
            threading.Thread(target=self._install, daemon=True).start()
            return
        self.set_update("checking", "Checking for updates...")
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            latest = self.worker.check_now() if self.worker else sw.latest_release(sw.DEFAULT_UPDATE_REPO)
            if latest:
                self.root.after(0, lambda: self.set_update("available", "Version %s is out (you have %s)." % (latest["version"], sw.VERSION)))
            else:
                self.root.after(0, lambda: self.set_update("idle", "You have the newest version (%s)." % sw.VERSION))
        except Exception as e:
            self.root.after(0, lambda: self.set_update("idle", "Could not check: %s" % str(e)[:80]))

    def _install(self):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = sw.install_update(INI)
        except Exception as e:
            code, out = 1, io.StringIO("Update failed: %s" % e)
        if code == 0:
            self.root.after(0, lambda: self.set_update("done", "Updated. Restart to use the new version."))
        else:
            self.root.after(0, lambda: self.set_update("idle", out.getvalue().strip().splitlines()[-1][:120] if out.getvalue() else "Update failed."))

    def set_update(self, state, msg):
        self.update_state = state
        self.update_msg = msg
        self.update_btn.configure(text={"available": "Install update", "done": "Restart now", "checking": "Checking...",
                                        "installing": "Installing..."}.get(state, "Check for updates"))

    def restart(self):
        self.stop_worker()
        if self.engine:
            self.engine.stop()
        self.tray.stop()
        # A one-file exe unpacks itself to a temp folder that is deleted when it closes. The new copy must not
        # inherit the old copy's folder, or it starts with missing files (every web call then fails).
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEIPASS", "_PYI"))}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        # Start it a few seconds from now, from a separate process, so this copy has fully closed (and deleted its
        # temp folder) first. Starting it right away left the old folder in use: "Failed to remove temporary directory".
        cmd = [sys.executable] + ([] if sw.FROZEN else [os.path.abspath(sys.argv[0])])
        subprocess.Popen('ping -n 4 127.0.0.1 >nul & start "" ' + subprocess.list2cmdline(cmd), shell=True, env=env, close_fds=True,
                         creationflags=NO_WINDOW | 0x00000008)  # DETACHED_PROCESS
        self.root.destroy()

    def keep_changed(self):
        keep = self.keep_var.get()
        if os.path.exists(INI):
            set_ini("keep_acestep_running", "yes" if keep else "no")
        if self.engine:
            self.engine.s.keep_ace = keep

    def toggle_log(self):
        self.show_log = not self.show_log
        if self.show_log:
            self.log_box.pack(fill="x", padx=self.px(28), before=self.foot)
        else:
            self.log_box.pack_forget()
        self.log_btn.configure(text="Hide activity" if self.show_log else "Show activity")

    # ---------- live state ----------

    def gpu_loop(self):
        while True:
            self.gpu = gpu_status()
            time.sleep(10)

    def set_state(self, text, color):
        self.state_label.configure(text=text)
        self.dot.itemconfigure(self.dot_item, fill=color)
        self.tray.set_status({ACCENT: "green", BRASS: "amber", BAD: "red"}.get(color, "grey"), text)

    def tick(self):
        try:
            while True:
                try:
                    ev = self.tray.events.get_nowait()
                except queue.Empty:
                    break
                if ev == "show":
                    self.show_window()
                elif ev == "pause":
                    self.toggle_pause()
                elif ev == "quit":
                    self.show_window()
                    self.quit_app()
            self.drain_log()
            if self.worker and hasattr(self, "now_title") and self.now_title.winfo_exists():
                self.refresh()
        except Exception as e:  # the window must never die because of one bad refresh
            logging.getLogger("songsmith").debug("refresh failed: %s", e)
        if not getattr(self, "closing", False):
            self.root.after(250, self.tick)

    def drain_log(self):
        added = False
        while True:
            try:
                t, level, msg = self.logq.get_nowait()
            except queue.Empty:
                break
            line = time.strftime("%H:%M:%S", time.localtime(t)) + "  " + msg
            self.log_lines.append((line, level))
            added = True
        if added and self.show_log:
            self.log_lines = self.log_lines[-300:]
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            for line, level in self.log_lines[-60:]:
                self.log_box.insert("end", line + "\n", "warn" if level >= logging.WARNING else "")
            self.log_box.configure(state="disabled")
            self.log_box.see("end")

    def refresh(self):
        w, px = self.worker, self.px
        job = w.current_job
        engine_ready = w.engine_state == "ready"
        # status chip
        if self.paused:
            self.set_state("Paused", INK3)
        elif w.site_ok is False:
            self.set_state("Cannot reach the website", BAD)
        elif not engine_ready:
            self.set_state("Starting the song AI", BRASS)
        elif job:
            self.set_state("Making a song", ACCENT)
        else:
            self.set_state("Ready", ACCENT)

        # now making
        pct = None
        if job:
            prog = w.progress or {}
            pct = prog.get("pct")
            self.now_kicker.configure(text="Now making")
            self.now_title.configure(text=job.get("title") or "Untitled")
            self.now_sub.configure(text=prog.get("text") or "Starting")
            style = (job.get("style") or job.get("description") or "").strip()
            meta = ["%s" % fmt_clock(job.get("duration") or 0), "%d version%s" % (job.get("versions") or 1, "" if job.get("versions") == 1 else "s")]
            self.now_meta.configure(text=(style[:60] + " · " if style else "") + " · ".join(meta))
        else:
            self.now_kicker.configure(text="Now making")
            if self.paused:
                self.now_title.configure(text="Paused")
                self.now_sub.configure(text="New songs wait in line until you resume.")
            elif not engine_ready:
                self.now_title.configure(text="Starting the song AI")
                self.now_sub.configure(text="Loading the models, %s so far. This usually takes about a minute." % fmt_clock(time.time() - self.started_at))
            else:
                self.now_title.configure(text="Waiting for songs")
                self.now_sub.configure(text="Songs added on the website start here by themselves.")
            self.now_meta.configure(text="")
        self.draw_wave(job, pct)

        # facts
        site = {None: ("Connecting", INK3), True: ("Connected", INK), False: ("Cannot reach it", BAD)}[w.site_ok]
        self.facts["site"].configure(text=site[0], fg=site[1])
        ai = ("Stopped", INK3) if self.paused else ("Ready", INK) if engine_ready else ("Starting", BRASS)
        self.facts["ai"].configure(text=ai[0], fg=ai[1])
        name, free = self.gpu
        if name:
            low = free is not None and free < 4000
            self.facts["gpu"].configure(text="%s · %.1f GB free" % (name, free / 1000.0), fg=BAD if low else INK)
        else:
            self.facts["gpu"].configure(text="Not found", fg=INK3)
        newer = w.update_available
        self.facts["version"].configure(text=sw.VERSION + ("  (update %s)" % newer if newer else ""), fg=BRASS if newer else INK)
        if newer and self.update_state == "idle" and not self.update_msg:
            self.set_update("available", "Version %s is out (you have %s)." % (newer, sw.VERSION))
        self.update_line.configure(text=self.update_msg)

        # recent songs
        sig = tuple((h["title"], h["status"], h["at"], tuple(h.get("paths") or ())) for h in w.history[-6:])
        if sig != self.last_sig:
            self.last_sig = sig
            for c in self.rows.winfo_children():
                c.destroy()
            if not w.history:
                self.label(self.rows, "Finished songs show up here.", 10, INK3).pack(fill="x", pady=px(4))
            for h in reversed(w.history[-6:]):
                row = self.tk.Frame(self.rows, bg=SURFACE)
                row.pack(fill="x", pady=px(4))
                ok = h["status"] == "ready"
                d = self.tk.Canvas(row, width=px(8), height=px(8), bg=SURFACE, highlightthickness=0)
                d.create_oval(0, 0, px(8), px(8), fill=ACCENT if ok else BAD, width=0)
                d.pack(side="left", padx=(0, px(10)))
                title = h["title"] if len(h["title"]) <= 44 else h["title"][:43] + "…"
                self.label(row, title, 10, INK).pack(side="left")
                self.label(row, ("Ready · %s" % fmt_clock(h["secs"])) if ok else "Failed", 9, INK3 if ok else BAD, MONO if ok else SANS).pack(side="right")
                if ok and h.get("paths"):
                    play = self.tk.Button(row, text="Play", command=lambda p=h["paths"][0]: self.play_file(p), font=self.font(9, SEMI),
                                          relief="flat", bd=0, bg=RAISED, fg=INK, activebackground=ACCENT, activeforeground=BG,
                                          cursor="hand2", padx=px(12), pady=px(2))
                    play.pack(side="right", padx=(0, px(12)))
                if not ok and h["error"]:
                    self.label(self.rows, h["error"], 9, INK3, wraplength=px(480), justify="left").pack(fill="x", padx=(px(18), 0))

    def draw_wave(self, job, pct):
        c, px = self.wavebox, self.px
        W, H = c.winfo_width(), c.winfo_height()
        if W < 50:
            return
        bw, gap = px(4), px(3)
        n = max(10, W // (bw + gap))
        title = job.get("title") if job else None
        if title != self.wave_title or len(self.wave) != n:
            self.wave_title = title
            r = random.Random(title or "idle")
            ph = r.random() * 6
            self.wave = [max(0.14, min(1.0, 0.5 + 0.28 * math.sin(i * 0.23 + ph) + 0.2 * math.sin(i * 0.61 + ph * 2) + r.uniform(-0.16, 0.16)))
                         for i in range(n)]
        t = time.time()
        c.delete("all")
        for i in range(n):
            if job:
                if pct is not None:
                    lit = i < pct * n
                else:  # no number from ACE-Step yet: a slow sweep shows it is working
                    lit = abs(i - ((t * 6) % (n + 12) - 6)) < 5
                color = ACCENT if lit else IDLE_BAR
                h = self.wave[i] * H
            else:
                color, h = IDLE_BAR, H * 0.12 + (self.wave[i] * H * 0.06)
            x = i * (bw + gap)
            c.create_rectangle(x, (H - h) / 2, x + bw, (H + h) / 2, fill=color, width=0)

    def run(self, lock=None):
        if lock is not None:  # a second launch pokes this socket, and we show the window instead of opening another
            lock.listen(4)

            def listen():
                while True:
                    try:
                        lock.accept()[0].close()
                        self.tray.events.put("show")
                    except OSError:
                        return
            threading.Thread(target=listen, daemon=True).start()
        if "--background" in sys.argv and self.has_tray:
            self.root.withdraw()
        self.root.mainloop()


def lock_port():
    return int(os.environ.get("SONGSMITH_LOCK_PORT") or 47821)


def single_instance():
    """A second copy would take songs from the same queue, so only one window is allowed."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", lock_port()))
    except OSError:
        return None
    return s


def main():
    if "--version" in sys.argv:
        print(sw.VERSION)
        return
    if "--update" in sys.argv or "--console" in sys.argv:
        return sw.main()
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return sw.main()
    lock = single_instance()
    if lock is None:
        try:  # already running: ask it to show its window
            socket.create_connection(("127.0.0.1", lock_port()), 2).close()
        except OSError:
            pass
        return
    App().run(lock)
    logging.shutdown()
    os._exit(0)   # never linger because of a background thread (tray icon, workers)


if __name__ == "__main__":
    main()
