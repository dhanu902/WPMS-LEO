"""
Shared fixtures for the opt-in browser tests (WPMS_E2E=1).

Imported explicitly by each browser test module (not a conftest.py, so it
never shadows tests/conftest.py, which the other tests import helpers from).

Each test module gets its own isolated test backend (in-memory database,
fictional users) and a Vite dev server proxied to it, on free ports.
Playwright is imported lazily so a normal `pytest` run never needs it.
"""
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(url, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status < 500:
                    return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError(f"{url} did not come up")


@pytest.fixture(scope="module")
def base_url():
    api_port, web_port = free_port(), free_port()
    backend = subprocess.Popen(
        [sys.executable, str(BACKEND_DIR / "tests" / "e2e" / "serve_test_app.py"), str(api_port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    # Own process group, so stopping it also stops the node child that npx starts.
    vite = subprocess.Popen(
        ["npx", "vite", "--port", str(web_port), "--strictPort"],
        cwd=FRONTEND_DIR, env=dict(os.environ, VITE_PROXY_TARGET=f"http://127.0.0.1:{api_port}"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        wait_for(f"http://127.0.0.1:{api_port}/api/v1/health")
        wait_for(f"http://127.0.0.1:{web_port}/")
        yield f"http://localhost:{web_port}"
    finally:
        try:
            os.killpg(os.getpgid(vite.pid), signal.SIGTERM)
        except ProcessLookupError:
            pass
        backend.terminate()
        for proc in (vite, backend):
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


@pytest.fixture(scope="module")
def browser():
    playwright_api = pytest.importorskip("playwright.sync_api")
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, base_url=base_url)
    pg = ctx.new_page()
    pg.requests_seen = []
    pg.on("request", lambda r: pg.requests_seen.append(r.url))
    yield pg
    if os.getenv("WPMS_E2E_SHOTS"):
        pg.screenshot(path=f"/tmp/e2e-last-{int(time.time()*1000)}.png")
    ctx.close()
