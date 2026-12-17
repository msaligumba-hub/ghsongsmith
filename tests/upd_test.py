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
def fake_bytes(url, headers=None, timeout=120):
    calls.append(url)
    return ZIP if url.endswith(".zip") else b"9.0.0\n"
sw.http_bytes = fake_bytes
r = sw.latest_release("msaligumba-hub/ghsongsmith")
assert r["version"] == "9.0.0" and r["zip_url"] == "https://github.com/msaligumba-hub/ghsongsmith/archive/refs/heads/main.zip", r
assert r["exe_url"] == "https://raw.githubusercontent.com/msaligumba-hub/ghsongsmith/main/dist/GH-Songsmith.exe"
assert calls[-1] == "https://raw.githubusercontent.com/msaligumba-hub/ghsongsmith/main/VERSION"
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
# same version
sw.http_bytes = lambda url, headers=None, timeout=120: (sw.VERSION + "\n").encode()
assert sw.install_update(os.path.join(W, "songsmith.ini")) == 0
# a VERSION file that is not a version is ignored
sw.http_bytes = lambda url, headers=None, timeout=120: b"<html>nope</html>"
assert sw.latest_release("a/b") is None
# 404 -> None
import urllib.error
def e404(*a, **k): raise urllib.error.HTTPError("u", 404, "nf", {}, None)
sw.http_bytes = e404
assert sw.latest_release("a/b") is None
# the exe updates itself: old exe moved aside, new one written, only real programs accepted
exe = os.path.join(W, "GH-Songsmith.exe"); open(exe, "wb").write(b"MZold")
real_exe, real_here = sys.executable, sw.HERE
sys.executable, sw.HERE = exe, W
try:
    latest = {"version": "9.0.0", "exe_url": "https://raw.githubusercontent.com/x/y/main/dist/GH-Songsmith.exe", "page": ""}
    sw.http_bytes = lambda url, headers=None, timeout=120: b"not a program"
    assert sw.install_exe_update(latest) == 1 and open(exe, "rb").read() == b"MZold"
    sw.http_bytes = lambda url, headers=None, timeout=120: b"MZnew"
    assert sw.install_exe_update(latest) == 0
    assert open(exe, "rb").read() == b"MZnew"
    assert open(os.path.join(W, "backup-" + sw.VERSION, "GH-Songsmith.exe"), "rb").read() == b"MZold"
    assert sw.install_exe_update({"version": "9.0.0", "exe_url": "", "page": ""}) == 1
finally:
    sys.executable, sw.HERE = real_exe, real_here
print("UPDATE TESTS OK")
