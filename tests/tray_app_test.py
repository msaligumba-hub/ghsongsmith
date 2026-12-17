# Starts the real app hidden (--background), then checks: no window; a second launch shows it; the X hides it again; the app keeps running.
import ctypes, os, subprocess, sys, tempfile, time
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
T = tempfile.mkdtemp()
ini = os.path.join(T, "s.ini")
open(ini, "w").write("[site]\nweb_app_url = http://127.0.0.1:9/exec\nworker_key = x\n[acestep]\napi_url = http://127.0.0.1:9\nstart_acestep = no\n[worker]\nsave_copies_to = %s\n[updates]\ncheck_for_updates = no\n" % T)
env = dict(os.environ, SONGSMITH_CONFIG=ini, SONGSMITH_LOCK_PORT="47898", SONGSMITH_WINDOW_TITLE="GH Songsmith TEST")
app = [os.environ["APP_EXE"]] if os.environ.get("APP_EXE") else [sys.executable, os.path.join(R, "laptop", "songsmith_app.py")]
u = ctypes.windll.user32
def visible(): h = u.FindWindowW(None, "GH Songsmith TEST"); return bool(h and u.IsWindowVisible(h)), h
def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond(): return True
        time.sleep(0.3)
    return False
p = subprocess.Popen(app + ["--background"], env=env)
try:
    time.sleep(4)
    assert p.poll() is None and not visible()[0], "should be running but hidden"
    subprocess.run(app, env=env, timeout=20)               # second launch: asks the first to show itself, then exits
    assert wait(lambda: visible()[0]), "second launch should bring the window up"
    u.PostMessageW(visible()[1], 0x0010, 0, 0)              # WM_CLOSE = the X button
    assert wait(lambda: not visible()[0]), "X should hide the window"
    assert p.poll() is None, "the app must keep running after X"
    print("TRAY APP OK")
finally:
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
