# The song AI must never be started twice, and leftovers of an earlier run are waited for and stopped. No GPU needed.
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "laptop"))
os.environ["SONGSMITH_CONFIG"] = os.path.join(tempfile.mkdtemp(), "x.ini")
import songsmith_app as app

d = tempfile.mkdtemp()
for rel in (r"python_embeded\python.exe", r"acestep\api_server.py"):
    os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
    open(os.path.join(d, rel), "w").close()

class S: start_ace = True; keep_ace = False; ace_url = "http://127.0.0.1:8001"; ace_dir = d
class Proc:
    pid = 111
    def poll(self): return None

spawned, killed = [], []
app.subprocess.Popen = lambda *a, **k: spawned.append(a) or Proc()
app.subprocess.run = lambda cmd, **k: killed.append(cmd[2]) or None
app.threading.Thread = lambda **k: type("T", (), {"start": lambda self: None})()
app.HERE = tempfile.mkdtemp()

e = app.Engine(S()); e.listening = lambda: False; e.find_running = lambda: []
e.start(); e.start()
assert len(spawned) == 1, "second start() must not spawn another one"

spawned.clear(); e = app.Engine(S()); e.listening = lambda: False
e.find_running = lambda: [(222, False)]
e.start()
assert not spawned and e.adopted == [222], (spawned, e.adopted)   # an orphan of an earlier run: wait for it, stop it later

e = app.Engine(S()); e.listening = lambda: False
e.find_running = lambda: [(333, True)]
e.start()
assert not spawned and e.adopted == [], "a copy the user started by hand is left alone"

e = app.Engine(S()); e.listening = lambda: False; e.find_running = lambda: []
e.start(); e.adopted = [222]; e.stop()
assert sorted(killed) == ["111", "222"], killed

killed.clear(); S.keep_ace = True; e.stop()
assert not killed, "keep_acestep_running = yes must leave the song AI running"
print("ENGINE OK")
