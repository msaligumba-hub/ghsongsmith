"""Stand-in for ACE-Step 1.5's REST API, shaped after its source:
acestep/api/http/query_result_service.py and release_task_models.py.

Request keys are checked against the field names of GenerateMusicRequest,
read (not run) from the real source with the ast module.
"""
import ast
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SRC = sys.argv[1]  # path to acestep/api/http/release_task_models.py
PORT = int(sys.argv[2])
OUT = sys.argv[3]  # folder for generated audio and the request log

tree = ast.parse(open(SRC, encoding="utf-8").read())
FIELDS = set()
for node in ast.walk(tree):
    if isinstance(node, ast.ClassDef) and node.name == "GenerateMusicRequest":
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                FIELDS.add(item.target.id)
assert "prompt" in FIELDS and "sample_query" in FIELDS, FIELDS

os.makedirs(OUT, exist_ok=True)
TONE = os.path.join(OUT, "tone.mp3")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-b:a", "128k", TONE], check=True)

jobs = {}
LOG = os.path.join(OUT, "requests.jsonl")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def wrap(self, data, code=200, error=None):
        return {"data": data, "code": code, "error": error, "timestamp": int(time.time() * 1000), "extra": None}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/health":
            return self.send(200, self.wrap({"status": "ok", "service": "ACE-Step API", "version": "1.0"}))
        if u.path == "/v1/audio":
            p = urllib.parse.parse_qs(u.query)["path"][0]
            data = open(p, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/release_task":
            unknown = sorted(set(body) - FIELDS)
            with open(LOG, "a") as f:
                f.write(json.dumps({"body": body, "unknown": unknown}) + "\n")
            if unknown:
                return self.send(200, self.wrap(None, 400, "unknown fields: %s" % unknown))
            tid = str(uuid.uuid4())
            fail = "FAILME" in (body.get("prompt", "") + body.get("sample_query", ""))
            jobs[tid] = {"body": body, "polls": 0, "created": time.time(), "fail": fail}
            return self.send(200, self.wrap({"task_id": tid, "status": "queued", "queue_position": 1}))
        if self.path == "/query_result":
            out = []
            for tid in body.get("task_id_list", []):
                j = jobs[tid]
                j["polls"] += 1
                b = j["body"]
                if "KVFAIL" in b.get("prompt", "") and b.get("thinking"):
                    res = [{"file": "", "wave": "", "status": 2, "progress": 0.0, "stage": "failed",
                            "error": "RuntimeError: Insufficient KV cache to schedule sequence. Free blocks: 2/2"}]
                    out.append({"task_id": tid, "result": json.dumps(res), "status": 2, "progress_text": ""})
                elif "STALLME" in b.get("prompt", "") and b.get("thinking"):
                    res = [{"file": "", "wave": "", "status": 0, "progress": 0.0, "stage": "lm_thinking", "error": None}]
                    out.append({"task_id": tid, "result": json.dumps(res), "status": 0, "progress_text": "thinking"})
                elif j["polls"] < 4:
                    res = [{"file": "", "wave": "", "status": 0, "create_time": int(j["created"]), "env": "development",
                            "prompt": "", "lyrics": "", "metas": {}, "progress": j["polls"] * 0.25,
                            "stage": "dit_diffusion", "error": None}]
                    out.append({"task_id": tid, "result": json.dumps(res), "status": 0, "progress_text": "step"})
                elif j["fail"]:
                    res = [{"file": "", "wave": "", "status": 2, "create_time": int(j["created"]), "env": "development",
                            "prompt": "", "lyrics": "", "metas": {}, "progress": 0.0, "stage": "failed",
                            "error": "CUDA out of memory"}]
                    out.append({"task_id": tid, "result": json.dumps(res), "status": 2, "progress_text": ""})
                else:
                    res = []
                    for i in range(int(b.get("batch_size") or 2)):
                        path = os.path.join(OUT, "%s_%d.mp3" % (tid, i))
                        if not os.path.exists(path):
                            with open(TONE, "rb") as src, open(path, "wb") as dst:
                                dst.write(src.read())
                        res.append({"file": "/v1/audio?path=" + urllib.parse.quote(path, safe=""), "wave": "", "status": 1,
                                    "create_time": int(j["created"]), "env": "development",
                                    "prompt": b.get("prompt") or "AI-written style for: " + b.get("sample_query", ""),
                                    "lyrics": b.get("lyrics") or "[Verse]\nAI-written lyrics",
                                    "metas": {"bpm": 72, "duration": b.get("audio_duration"), "genres": "",
                                              "keyscale": "G major", "timesignature": "4"}})
                    out.append({"task_id": tid, "result": json.dumps(res), "status": 1, "progress_text": "done"})
            return self.send(200, self.wrap(out))
        self.send(404, {})


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
