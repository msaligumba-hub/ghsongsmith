import io, os, sys, zipfile, importlib.util
W = sys.argv[1]
spec = importlib.util.spec_from_file_location("sw", os.path.join(W, "songsmith_worker.py"))
sw = importlib.util.module_from_spec(spec); spec.loader.exec_module(sw)
assert sw.version_tuple("v1.10.0") > sw.version_tuple("1.9.9")
assert sw.version_tuple("1.1") == (1,1,0)
assert sw.version_tuple("1.1.0") > sw.version_tuple("1.0.0")
# fake release
buf = io.BytesIO(); z = zipfile.ZipFile(buf, "w")
P = "GH-Songsmith-9.0.0/"
z.writestr(P+"laptop/songsmith_worker.py", "# new worker\n")
z.writestr(P+"laptop/Start-Songsmith.bat", "new start\r\n")
z.writestr(P+"laptop/songsmith.ini", "EVIL\n")
z.writestr(P+"laptop/other.exe", "EVIL\n")
z.writestr(P+"apps-script/Code.gs", "code\n")
z.writestr(P+"apps-script/Index.html", "html\n")
z.writestr(P+"SETUP.md", "setup\n")
z.writestr(P+"tests/x.js", "t\n")
z.close(); ZIP = buf.getvalue()
calls = []
def fake_json(url, payload=None, headers=None, timeout=60):
    calls.append(url)
    return {"tag_name": "v9.0.0", "assets": [
        {"name": "evil.zip", "browser_download_url": "https://evil.example/a.zip"},
        {"name": "GH-Songsmith-9.0.0.zip", "browser_download_url": "https://github.com/msaligumba-hub/ghsongsmith/releases/download/v9.0.0/GH-Songsmith-9.0.0.zip"}]}
sw.http_json = fake_json
sw.http_bytes = lambda url, headers=None, timeout=120: ZIP
r = sw.latest_release("msaligumba-hub/ghsongsmith")
assert r["version"] == "9.0.0" and r["zip_url"].startswith("https://github.com/msaligumba-hub"), r
assert calls[-1] == "https://api.github.com/repos/msaligumba-hub/ghsongsmith/releases/latest"
assert sw.latest_release("bad repo/../x") is None
ini_before = open(os.path.join(W, "songsmith.ini")).read()
rc = sw.install_update(os.path.join(W, "songsmith.ini"))
assert rc == 0
assert open(os.path.join(W, "songsmith_worker.py")).read() == "# new worker\n"
assert open(os.path.join(W, "songsmith.ini")).read() == ini_before
assert not os.path.exists(os.path.join(W, "other.exe"))
assert os.path.exists(os.path.join(W, "backup-" + sw.VERSION + "", "songsmith_worker.py"))
assert open(os.path.join(W, "website-files", "Code.gs")).read() == "code\n"
assert os.path.exists(os.path.join(W, "website-files", "SETUP.md"))
# no zip attached yet
sw.http_json = lambda *a, **k: {"tag_name": "v9.1.0", "assets": []}
assert sw.install_update(os.path.join(W, "songsmith.ini")) == 1
# same version
sw.http_json = lambda *a, **k: {"tag_name": "v" + sw.VERSION, "assets": []}
assert sw.install_update(os.path.join(W, "songsmith.ini")) == 0
# 404 -> None
import urllib.error
def e404(*a, **k): raise urllib.error.HTTPError("u", 404, "nf", {}, None)
sw.http_json = e404
assert sw.latest_release("a/b") is None
# the exe updates itself: old exe moved aside, new one written, only real programs accepted
exe = os.path.join(W, "GH-Songsmith.exe"); open(exe, "wb").write(b"MZold")
real_exe, real_here = sys.executable, sw.HERE
sys.executable, sw.HERE = exe, W
try:
    latest = {"version": "9.0.0", "exe_url": "https://github.com/x/y/GH-Songsmith.exe", "page": ""}
    sw.http_bytes = lambda url, headers=None, timeout=120: b"not a program"
    assert sw.install_exe_update(latest) == 1 and open(exe, "rb").read() == b"MZold"
    sw.http_bytes = lambda url, headers=None, timeout=120: b"MZnew"
    assert sw.install_exe_update(latest) == 0
    assert open(exe, "rb").read() == b"MZnew"
    assert open(os.path.join(W, "backup-" + sw.VERSION, "GH-Songsmith.exe"), "rb").read() == b"MZold"
    assert sw.install_exe_update({"version": "9.0.0", "exe_url": "", "page": ""}) == 1
finally:
    sys.executable, sw.HERE = real_exe, real_here
r = {"tag_name": "v9.0.0", "assets": [{"name": "GH-Songsmith.exe", "browser_download_url": "https://github.com/a/b/releases/download/v9.0.0/GH-Songsmith.exe"}]}
sw.http_json = lambda *a, **k: r
assert sw.latest_release("a/b")["exe_url"].endswith("GH-Songsmith.exe")
print("UPDATE TESTS OK")
