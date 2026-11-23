"""Take the README screenshots of the running GUI with headless Chromium (playwright).

Usage: python scripts/gui_screenshots.py [--port 8765]
Starts `bl4s gui --headless`, runs two 100-event simulations and a small sweep through the page, saves PNGs to
docs/plots/gui/ and stops the server. Needs `playwright install chromium` once.
"""
import argparse
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "plots" / "gui"


def wait_server(port, t=60):
    for _ in range(t * 2):
        try:
            urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=1)
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit("server did not start")


def run_and_wait(page, timeout=240_000):
    page.get_by_role("button", name="Run simulation").click()
    page.get_by_text("Running ").first.wait_for(timeout=30_000)
    page.get_by_text("Finished:").first.wait_for(timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    OUT.mkdir(parents=True, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-m", "bl4s", "gui", "--headless", "--port", str(port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_server(port)
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={"width": 1700, "height": 1150}, device_scale_factor=1)
            page.goto(f"http://localhost:{port}")
            page.get_by_text("Settings are valid").wait_for(timeout=60_000)
            page.wait_for_timeout(4000)  # let the 3D scene render
            page.screenshot(path=OUT / "cp13_app_geometry.png")
            for k in range(2):
                run_and_wait(page)
                page.wait_for_timeout(1500)
            page.get_by_role("tab", name="Events").click()
            page.wait_for_timeout(5000)
            page.screenshot(path=OUT / "cp13_app_events.png")
            page.get_by_role("tab", name="Results").click()
            page.wait_for_timeout(6000)
            page.screenshot(path=OUT / "cp13_app_results.png", full_page=True)
            page.get_by_role("tab", name="Compare A/B").click()
            page.get_by_role("button", name="Compare these runs").click()
            page.wait_for_timeout(8000)
            page.screenshot(path=OUT / "cp13_app_compare.png", full_page=True)
            page.get_by_role("tab", name="Sweep").click()
            page.get_by_label("Parameter").click()
            page.get_by_role("option", name="Hit x (mm)").click()
            page.wait_for_timeout(1000)
            page.get_by_label("Events per point").fill("30")
            page.get_by_label("Events per point").press("Enter")
            page.wait_for_timeout(1500)
            page.get_by_role("button", name="Start sweep").click()
            try:
                page.get_by_text("Sweep point").first.wait_for(timeout=30_000)
            except Exception:
                page.screenshot(path=OUT / "_debug.png", full_page=True)
                raise
            page.get_by_text("/out/sweep_gui_").first.wait_for(timeout=300_000)  # the caption under the finished sweep plot
            page.wait_for_timeout(5000)
            page.screenshot(path=OUT / "cp13_app_sweep.png", full_page=True)
            b.close()
    finally:
        srv.terminate()


if __name__ == "__main__":
    main()
