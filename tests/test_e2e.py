"""Browser smoke test of the demo (local and rest backends). Opt-in: PATHROUNDS_E2E=1, Node + Playwright
(NODE_PATH pointing at node_modules), optionally PW_CHROMIUM=<chromium or headless_shell binary>."""
import os
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))


@pytest.mark.e2e
@pytest.mark.skipif(os.environ.get("PATHROUNDS_E2E") != "1" or not shutil.which("node"), reason="set PATHROUNDS_E2E=1 (needs node + playwright)")
def test_demo_in_browser(tmp_path):
    import pathrounds_server as srvmod
    data = tmp_path / "demo"
    shutil.copytree(os.path.join(ROOT, "examples", "demo"), data)
    s = srvmod.make_server(str(data), db_path=str(tmp_path / "d.sqlite3"), port=0, quiet=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        url = "http://127.0.0.1:%d/" % s.server_address[1]
        shots = os.environ.get("PATHROUNDS_SHOTS", "")
        r = subprocess.run(["node", os.path.join(ROOT, "tests", "e2e", "smoke.cjs"), url] + ([shots] if shots else []),
                           capture_output=True, text=True, timeout=240)
        assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    finally:
        s.shutdown()
        s.server_close()
        s.store.close()
