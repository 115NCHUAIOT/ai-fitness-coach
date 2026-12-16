"""Optional live smoke test. Run from the project root with python -m tests.browser_smoke."""

import os
import socket
import time
from pathlib import Path
from threading import Thread

import uvicorn
from playwright.sync_api import expect, sync_playwright

from app import app


def check_browser(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL", "chrome"))
        context = browser.new_context(
            permissions=["geolocation"],
            geolocation={"latitude": 24.1171, "longitude": 120.6741, "accuracy": 25},
            viewport={"width": 1440, "height": 1000},
        )
        page = context.new_page()
        page.add_init_script("""
            Object.defineProperty(navigator, 'clipboard', {
              value: { writeText: async text => { window.copiedRoute = text; } }
            });
            document.addEventListener('pace:outdoor-context', e => { window.outdoor = e.detail; });
            document.addEventListener('pace:route-selected', e => { window.plan = e.detail; });
        """)
        errors, urls = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda request: urls.append(request.url))
        page.goto(url)
        expect(page.locator("#name")).to_have_text("中興湖環湖步道")
        expect(page.locator("#forecast a")).to_be_visible(timeout=20000)
        expect(page.locator("#map .leaflet-tile-loaded").first).to_be_visible(timeout=15000)
        expect(page.locator("#map .leaflet-overlay-pane path")).to_have_count(3)
        page.wait_for_timeout(500)
        snapshot(page, "desktop")
        page.locator("#distance").select_option("3")
        expect(page.locator("#total")).to_have_text("3.072")
        page.locator("#options button").nth(1).click()
        expect(page.locator("#name")).to_have_text("興大園道折返")
        page.locator("#copy").click()
        expect(page.locator("#copy-status")).to_have_text("已複製路線資訊")
        assert "興大園道折返" in page.evaluate("window.copiedRoute")
        assert page.evaluate("window.plan.nutrition") == {
            "occasion": "before_run",
            "distance_km": 2.371,
        }
        page.locator("#pick").click()
        page.locator("#map").click(position={"x": 200, "y": 150})
        pin = page.locator(".pin-icon").bounding_box()
        x, y = pin["x"] + pin["width"] / 2, pin["y"] + pin["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 30, y + 12, steps=6)
        page.mouse.up()
        assert page.locator(".pin-icon").bounding_box()["x"] > pin["x"] + 15
        page.locator("#confirm-pin").click()
        expect(page.locator("#pin-status")).to_contain_text("自訂出發點")
        assert page.evaluate("window.outdoor.location.source") == "map_pin"
        assert page.evaluate("window.outdoor.candidates[0].straight_line_to_start_m") >= 0
        assert page.evaluate("window.outdoor.requested_distance_km") == 3
        page.locator("#plan-run").click()
        expect(page.locator("#plan-status")).to_contain_text("已顯示本次動態路線", timeout=60000)
        expect(page.locator("#name")).to_contain_text("教練規劃")
        assert 2.25 <= float(page.locator("#total").inner_text()) <= 3.75
        page.locator("#copy").click()
        expect(page.locator("#copy-status")).to_have_text("已複製路線資訊")
        assert "undefined" not in page.evaluate("window.copiedRoute")
        page.locator("#live").click()
        expect(page.locator("#location-status")).to_contain_text("即時定位中")
        context.set_geolocation({"latitude": 24.1211, "longitude": 120.6743, "accuracy": 35})
        expect(page.locator("#area")).to_have_value("nchu")
        page.locator("#live").click()
        expect(page.locator("#location-status")).to_contain_text("已停止")
        context.set_geolocation({"latitude": 24.1171, "longitude": 120.6741, "accuracy": 25})
        assert page.evaluate("window.outdoor.location.source") == "manual_area"
        page.locator("#locate").click()
        expect(page.locator("#area")).to_have_value("kangqiao")
        expect(page.locator("#name")).to_have_text("康橋西岸環線")
        page.wait_for_timeout(500)
        snapshot(page, "river")
        page.locator("#time").select_option(index=2)
        expect(page.locator("#forecast a")).to_be_visible(timeout=20000)
        context.set_geolocation({"latitude": 25.03, "longitude": 121.55, "accuracy": 20})
        page.locator("#locate").click()
        expect(page.locator("#location-status")).to_contain_text("超出")
        assert all("lat=" not in u and "lon=" not in u for u in urls if "/api/v1/" in u)
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("#area").select_option("nchu")
        expect(page.locator("#name")).to_have_text("中興湖環湖步道")
        page.wait_for_timeout(800)
        snapshot(page, "mobile")
        for width in (320, 375, 760, 768, 1024, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

        # Simulate failed dependencies without fetching more map tiles.
        page.route("**/api/v1/weather?*", lambda route: route.fulfill(status=503, json={}))
        page.route("**/leaflet.js", lambda route: route.abort())
        page.add_init_script("""Object.defineProperty(navigator, 'geolocation', {
          value: {getCurrentPosition: (_, fail) => fail({code: 1})}
        })""")
        page.reload()
        expect(page.locator("#outline svg")).to_be_visible()
        expect(page.locator("#condition")).to_contain_text("無法使用")
        page.locator("#locate").click()
        expect(page.locator("#location-status")).to_contain_text("未授權")
        page.locator("#area").select_option("kangqiao")
        expect(page.locator("#name")).to_have_text("康橋西岸環線")
        page.locator("#options button").nth(1).click()
        expect(page.locator("#total")).to_have_text("1.056")
        assert not errors, errors
        browser.close()


def snapshot(page, name):
    if directory := os.environ.get("SCREENSHOT_DIR"):
        page.screenshot(path=Path(directory) / f"pace-{name}.png", full_page=True)


if __name__ == "__main__":
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            check_browser(f"http://127.0.0.1:{port}")
            print("Browser smoke passed")
        finally:
            server.should_exit = True
            thread.join(timeout=5)
