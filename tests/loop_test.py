import os, sys, importlib.util, threading, time
W=sys.argv[1]
spec=importlib.util.spec_from_file_location("sw", os.path.join(W,"songsmith_worker.py")); sw=importlib.util.module_from_spec(spec); spec.loader.exec_module(sw)
sw.latest_release=lambda repo: {"version":"1.2.0","zip_url":"","page":""}
class S: update_repo="a/b"
w=sw.Worker.__new__(sw.Worker); w.s=S(); w.stop=threading.Event(); w.update_available=None
t=threading.Thread(target=w.update_loop,daemon=True); t.start(); time.sleep(0.5); w.stop.set(); t.join(2)
assert w.update_available=="1.2.0"
sw.latest_release=lambda repo: {"version":"1.0.0","zip_url":"","page":""}
w.stop.clear(); t=threading.Thread(target=w.update_loop,daemon=True); t.start(); time.sleep(0.5); w.stop.set(); t.join(2)
assert w.update_available is None
print("LOOP OK")
