#!/usr/bin/env bash
# Runs everything without a GPU: Code.gs in Node, a stand-in for ACE-Step, the real worker, the real page in jsdom.
# Needs: node, python 3, ffmpeg, and "npm install jsdom" in the repo folder. Takes about 3 minutes.
set -e
cd "$(dirname "$0")/.."
T=$(mktemp -d); export KEY_FILE="$T/key"
curl -sL -o "$T/models.py" https://raw.githubusercontent.com/ACE-Step/ACE-Step-1.5/main/acestep/api/http/release_task_models.py
test "$(tr -d "\r\n " < VERSION)" = "$(grep -oP '^VERSION = "\K[^"]+' laptop/songsmith_worker.py)" || { echo "VERSION file does not match the worker"; exit 1; }
cp -r laptop "$T/laptop" && echo "[site]" > "$T/laptop/songsmith.ini"
python tests/loop_test.py "$T/laptop"
python tests/engine_test.py
python tests/chords_test.py
python tests/tray_test.py
python tests/tray_app_test.py
python tests/upd_test.py "$T/laptop"  # last: it overwrites the copy
node tests/gas_mock.js apps-script/Code.gs 18080 4321 & P1=$!
python tests/mock_acestep.py "$T/models.py" 18001 "$T" & P2=$!
trap 'kill $P1 $P2 $P3 2>/dev/null' EXIT
sleep 2
cat > "$T/songsmith.ini" <<INI
[site]
web_app_url = http://127.0.0.1:18080/exec
worker_key = $(cat "$KEY_FILE")
[acestep]
api_url = http://127.0.0.1:18001
start_acestep = no
[worker]
poll_seconds = 2
stall_minutes = 1
save_copies_to =
[updates]
check_for_updates = no
INI
SONGSMITH_TEST_SITE=1 SONGSMITH_CONFIG="$T/songsmith.ini" python laptop/songsmith_worker.py > "$T/worker.out" 2>&1 & P3=$!
node tests/test_page.js || { tail -30 "$T/worker.out"; exit 1; }
