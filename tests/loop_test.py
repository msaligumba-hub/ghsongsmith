import os, sys, importlib.util, threading, time
W=sys.argv[1]
spec=importlib.util.spec_from_file_location("sw", os.path.join(W,"songsmith_worker.py")); sw=importlib.util.module_from_spec(spec); spec.loader.exec_module(sw)
sw.latest_release=lambda repo: {"version":"9.0.0","zip_url":"","page":""}
class S: update_repo="a/b"
w=sw.Worker.__new__(sw.Worker); w.s=S(); w.stop=threading.Event(); w.update_available=None
t=threading.Thread(target=w.update_loop,daemon=True); t.start(); time.sleep(0.5); w.stop.set(); t.join(2)
assert w.update_available=="9.0.0"
sw.latest_release=lambda repo: {"version":"1.0.0","zip_url":"","page":""}
w.stop.clear(); t=threading.Thread(target=w.update_loop,daemon=True); t.start(); time.sleep(0.5); w.stop.set(); t.join(2)
assert w.update_available is None
# the website's "Check for updates" button: the next reply carries checkUpdate and the worker looks right away
sw.latest_release=lambda repo: {"version":"9.5.0","zip_url":"","exe_url":"","page":""}
w.update_available=None; w.update_checked=""
w.page_asked({"job":None}); assert w.update_available is None and w.update_checked==""
w.page_asked({"checkUpdate":True}); assert w.update_available=="9.5.0" and w.update_checked
sw.latest_release=lambda repo: None
w.page_asked({"checkUpdate":True}); assert w.update_available is None
# "Just describe it": a description that says "Instrumental" must not silence a song the user wants sung
class S: steps=8; model=""; use_lm=True
job={"mode":"describe","description":"Filipino OPM Alternative-Pop Instrumental at 82 BPM. Pure music feel.","duration":150,"versions":1}
q=sw.build_request(job,S())["sample_query"]
assert "instrumental" not in q.lower() and "pure music" not in q.lower() and "sung vocal" in q, q
q=sw.build_request(dict(job,instrumental=True),S())["sample_query"]
assert "Instrumental, no vocals" in q and "Instrumental at 82" in q, q
# English must be asked for in the description: ACE-Step ignores vocal_language "en"
r=sw.build_request(dict(job,language="en"),S()); assert "Sung in English." in r["sample_query"], r
r=sw.build_request(dict(job,language="tl"),S()); assert r["vocal_language"]=="tl" and "English" not in r["sample_query"], r
r=sw.build_request(dict(job,language="en",instrumental=True),S()); assert "English" not in r["sample_query"], r
print("LOOP OK")
