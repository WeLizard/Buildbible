import threading
import time
import requests
import uvicorn
import pytest
from buildbible.server.app import create_app


def run_server(app, port):
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error")


def test_live_server_endpoints(tmp_path):
    port = 8799
    db_path = tmp_path / "live_test.sqlite"
    app = create_app(db_path)

    server_thread = threading.Thread(target=run_server, args=(app, port), daemon=True)
    server_thread.start()

    # Wait for server to bind
    ready = False
    for _ in range(20):
        try:
            r = requests.get(f"http://127.0.0.1:{port}/api/projects", timeout=1,
                             headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token})
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.1)

    assert ready, "Server failed to start on port 8799"

    # Ping UI root
    ui_resp = requests.get(f"http://127.0.0.1:{port}/", timeout=2)
    assert ui_resp.status_code == 200
    assert "BuildBible Studio" in ui_resp.text
