# Opens the app window against the stand-ins, queues two songs and saves screenshots to build/.
# Needs: node, python, "pip install pillow", Windows. Look at the pictures; nothing is asserted but "still running".
import ctypes, json, os, subprocess, sys, tempfile, time, urllib.request
ctypes.windll.shcore.SetProcessDpiAwareness(1)
from PIL import ImageGrab
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repo
OUT = os.path.join(R, "build"); os.makedirs(OUT, exist_ok=True)  # screenshots land here
T = tempfile.mkdtemp()
key_file = os.path.join(T, "key")
env = dict(os.environ, KEY_FILE=key_file, SONGSMITH_TEST_SITE="1", SONGSMITH_LOCK_PORT="47899", SONGSMITH_WINDOW_TITLE="GH Songsmith TEST", SONGSMITH_CONFIG=os.path.join(T, "songsmith.ini"))
procs = []
def sp(*a, **k): p = subprocess.Popen(*a, **k); procs.append(p); return p
try:
    models = os.path.join(T, "models.py")
    urllib.request.urlretrieve("https://raw.githubusercontent.com/ACE-Step/ACE-Step-1.5/main/acestep/api/http/release_task_models.py", models)
    sp(["node", os.path.join(R, "tests", "gas_mock.js"), os.path.join(R, "apps-script", "Code.gs"), "18080", "4321"], env=env)
    sp([sys.executable, os.path.join(R, "tests", "mock_acestep.py"), models, "18001", T], env=env)
    time.sleep(2.5)
    key = open(key_file).read().strip()
    open(env["SONGSMITH_CONFIG"], "w").write(f"[site]\nweb_app_url = http://127.0.0.1:18080/exec\nworker_key = {key}\n[acestep]\napi_url = http://127.0.0.1:18001\nstart_acestep = no\n[worker]\npoll_seconds = 2\nsave_copies_to =\n[updates]\ncheck_for_updates = no\n")
    app = sp([sys.executable, os.path.join(R, "laptop", "songsmith_app.py")], env=env)
    time.sleep(4)
    def shot(name):
        hwnd = ctypes.windll.user32.FindWindowW(None, "GH Songsmith TEST")
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(0.4)
        r = ctypes.wintypes.RECT() if hasattr(ctypes, "wintypes") else None
        import ctypes.wintypes as wt
        r = wt.RECT(); ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(os.path.join(OUT, name))
    shot("1-idle.png")
    def post(body):
        req = urllib.request.Request("http://127.0.0.1:18080/exec", json.dumps(body).encode(), {"Content-Type": "text/plain"})
        return json.loads(urllib.request.urlopen(req).read())
    post({"action": "create", "pin": "4321", "args": [{"mode": "write", "title": "Faithful Every Morning", "style": "Contemporary worship ballad, warm female vocal, piano", "lyrics": "[Verse]\nEvery morning", "duration": 180, "versions": 2, "language": "en"}]})
    time.sleep(5.5)
    shot("2-making.png")
    post({"action": "create", "pin": "4321", "args": [{"mode": "write", "title": "FAIL test", "style": "FAILME rock", "lyrics": "x", "duration": 60, "versions": 1, "language": "en"}]})
    time.sleep(22)
    shot("3-recent.png")
    alive = app.poll() is None
    print("alive:", alive)
    assert alive, "the app window closed"
finally:
    for p in procs[::-1]:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
