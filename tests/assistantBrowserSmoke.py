"""Local PC/mobile smoke test for the integrated assistant landing page."""
from __future__ import annotations

import os
import tempfile
import socket
import sys
import time
from pathlib import Path
from threading import Thread
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
os.environ.update(
    AMY_PASS="",
    AVATAR_URL="",
    BLOCKCHAIN_PUBLIC_SUMMARY_URL="",
    DEEPSEEK_API_KEY="",
    DEEPSEEK_MODEL="",
    LIVETALKING_URL="",
    LLM_BASE_URL="",
    LLM_MODEL="",
    LOAD_BALANCER_URL="",
    OPENAI_API_KEY="",
    SERPER_API_KEY="",
    S2S_LLM_PROVIDER="",
    SPEECH_TO_SPEECH_URL="",
)
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

def run_route_fixtures() -> None:
    """Exercise actual UI assets offline; never import backend/private settings.

    Run: python -m tests.assistantBrowserSmoke --route-fixtures
    This tests conversation routing and route presentation without live providers.
    """
    import mimetypes
    from playwright.sync_api import expect, sync_playwright

    web = ROOT / "app" / "webUI"
    origin = "http://127.0.0.1:18765"
    fixture = {
        "target_km": 5, "distance_km": 5.05, "source": "fixture",
        "geojson": {"type": "LineString", "coordinates": [
            [121, 25], [121.002, 25.002], [121.004, 25], [121, 25]]},
        "facilities": {"source": "fixture", "places": [
            {"point": [25.001, 121.001], "kind": "wc", "name": "Fixture WC", "distance": 10},
            {"point": [25.001, 121.003], "kind": "shop", "name": "Fixture shop", "distance": 20},
        ]},
    }
    unexpected = []
    previews = []

    def serve(route):
        parsed = urlparse(route.request.url)
        path = parsed.path
        if parsed.netloc != "127.0.0.1:18765":
            unexpected.append(route.request.url)
            route.abort()
            return
        if path == "/api/v1/areas":
            route.fulfill(json={"data": {"items": [], "tile_url":
                "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"}})
            return
        if path == "/api/v1/coach/run-plans/preview":
            assert route.request.method == "POST"
            previews.append(route.request.post_data_json)
            route.fulfill(json={"data": fixture})
            return
        if path.startswith("/api/"):
            route.fulfill(status=503, json={"error": {"message": "fixture unavailable"}})
            return
        # Voice/avatar startup is outside this route-result regression.
        if path in ("/src/main.js", "/src/features/avatar/avatarAccess.js"):
            route.fulfill(content_type="text/javascript", body="")
            return
        if path == "/":
            asset = web / "icon/public/index.html"
        elif path == "/map.html":
            asset = web / "openStreet/index.html"
        elif path.startswith("/map-assets/"):
            asset = web / "openStreet" / path.removeprefix("/map-assets/")
        elif path in ("/runAssist.mjs", "/fitnessPanel.js", "/outdoorResult.js", "/styles/fitnessPanel.css"):
            asset = web / "dataWindow" / Path(path).name
        elif path.startswith("/src/"):
            asset = web / "icon" / path.lstrip("/")
        else:
            asset = web / "icon/public" / path.lstrip("/")
        if web not in asset.resolve().parents or not asset.is_file():
            route.fulfill(status=404, body="fixture asset unavailable")
            return
        mime = "text/javascript" if asset.suffix in (".js", ".mjs") else mimetypes.guess_type(asset)[0]
        route.fulfill(body=asset.read_bytes(), content_type=mime or "application/octet-stream")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL") or None)
        for width, height, touch in [(1280, 800, False), (701, 844, False), (700, 844, True), (390, 844, True)]:
            context = browser.new_context(viewport={"width": width, "height": height},
                                          is_mobile=touch, has_touch=touch,
                                          geolocation={"latitude": 25, "longitude": 121},
                                          permissions=["geolocation"])
            context.route("**/*", serve)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(origin, wait_until="networkidle")
            page.evaluate("""() => window.dispatchEvent(new CustomEvent('fitness-data-agent-view',
                {detail: {view: 'outdoors'}}))""")
            frame = page.frame_locator("#fitness-map-frame")
            expect(frame.locator("#pick")).to_be_enabled()
            page.evaluate("""() => {
                window.fixtureGuidance = [];
                window.addEventListener('fitness-data-guidance', event =>
                    window.fixtureGuidance.push(event.detail.text));
            }""")
            for text in ["規劃跑步路線", "規劃跑步 3 或 5 km 路線"]:
                before = len(previews)
                page.evaluate("""text => {
                    window.fixtureGuidance = [];
                    window.dispatchEvent(new CustomEvent('fitness-conversation-text', {detail: {text}}));
                }""", text)
                page.wait_for_function("window.fixtureGuidance.some(text => text.includes('多少公里'))")
                assert len(previews) == before, previews
            for text in ["規劃跑步 5km 路線，要有公廁", "規劃跑步五公里路線，要有便利商店",
                         "跑步路線 3 公里改成 5 公里"]:
                before = len(previews)
                page.evaluate("""text => {
                    window.fixtureGuidance = [];
                    document.getElementById('fitness-panel').scrollTop = 0;
                    window.dispatchEvent(new CustomEvent('fitness-conversation-text', {detail: {text}}));
                }""", text)
                page.wait_for_function("window.fixtureGuidance.some(text => text.includes('已規劃'))")
                assert len(previews) == before + 1, previews
                assert previews[-1]["distance_km"] == 5, previews[-1]
                expect(frame.locator(".facility-marker")).to_have_count(2)
                expect(page.locator("#fitness-outdoor-result")).to_contain_text("Fixture WC")
            expect(frame.locator(".running-route")).to_be_visible()
            expect(frame.locator(".facility-marker")).to_have_count(2)
            expect(page.locator("#fitness-outdoor-result")).to_contain_text("5.05 km")
            page.wait_for_function("""touch => {
                const panel = document.getElementById('fitness-panel');
                return touch ? panel.scrollTop > 0 : panel.scrollTop === 0;
            }""", arg=touch)
            if touch:
                bounds = page.evaluate("""() => {
                    const panel = document.getElementById('fitness-panel');
                    const p = panel.getBoundingClientRect();
                    const m = document.getElementById('fitness-map-frame').getBoundingClientRect();
                    const h = panel.querySelector('summary').getBoundingClientRect();
                    return {top:m.top, bottom:m.bottom, heading:h.bottom, panelBottom:p.bottom,
                            scrollTop:panel.scrollTop};
                }""")
                assert bounds["top"] >= bounds["heading"] - 1, bounds
                assert bounds["bottom"] <= bounds["panelBottom"] + 1, bounds
                frame.locator(".facility-marker.wc").tap()
                expect(frame.locator(".leaflet-popup-content")).to_contain_text("Fixture WC")
                print(f"{width}x{height} touch route visible; two facility markers; WC tap passed: {bounds}")
            else:
                print(f"{width}x{height} scrollTop remained 0; route and two markers rendered")
            # A later route without facilities must remove old markers.
            page.evaluate("""async route => (await import('/runAssist.mjs')).showRunRoute(
                {...route, facilities:null})""", fixture)
            expect(frame.locator(".facility-marker")).to_have_count(0)
            assert not errors, errors
            context.close()
        assert not unexpected, unexpected
        assert len(previews) == 12, previews
        print("12 preview POSTs and 8 no-POST clarification cases passed")
        browser.close()


if __name__ == "__main__" and "--route-fixtures" in sys.argv:
    run_route_fixtures()
    print("Offline assistant route-result smoke passed")
    raise SystemExit(0)


import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.main import app
from tests.authFixtures import whitelist_file

_auth_tmp = tempfile.TemporaryDirectory()
_whitelist = whitelist_file(_auth_tmp.name, 'test@gmail.com')
os.environ.update(AUTH_WHITELIST_PATH=_whitelist, AUTH_PUBLIC_ORIGIN='', FOOD_DATABASE_PATH=_auth_tmp.name + '/food.db', NUTRITION_DB='sqlite', NUTRITION_SQLITE_PATH=_auth_tmp.name + '/nutrition.db', NUTRITION_LOCAL_SYNC_ENABLED='false')


def assert_no_horizontal_overflow(page) -> None:
    dimensions = page.evaluate(
        "({width: innerWidth, scroll: document.documentElement.scrollWidth})"
    )
    assert dimensions["scroll"] <= dimensions["width"] + 1, dimensions


def run_pc_and_mobile(base_url: str) -> None:
    errors: list[str] = []
    screenshot_dir = os.environ.get("SCREENSHOT_DIR")
    if screenshot_dir:
        Path(screenshot_dir).mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel=os.environ.get("BROWSER_CHANNEL", "chrome")
        )
        anonymous_context = browser.new_context(viewport={"width": 1280, "height": 800})
        anonymous_page = anonymous_context.new_page()
        anonymous_page.route("https://**", lambda route: route.abort())
        anonymous_response = anonymous_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert anonymous_response and anonymous_response.status == 200
        assert urlparse(anonymous_page.url).path == "/", anonymous_page.url
        expect(anonymous_page.locator("#avatar-card")).to_be_visible()
        expect(anonymous_page.locator("#avatar-email-dialog")).to_be_visible()
        anonymous_page.locator("#avatar-email-input").fill("visitor@example.net")
        anonymous_page.get_by_role("button", name="確認白名單").click()
        expect(anonymous_page.locator("#avatar-access-status")).to_have_text("白名單未確認；語音回覆仍可使用。")
        assert_no_horizontal_overflow(anonymous_page)
        anonymous_context.close()

        desktop = browser.new_context(viewport={"width": 1280, "height": 800})
        desktop_page = desktop.new_page()
        desktop_page.route("https://**", lambda route: route.abort())
        desktop_page.on("pageerror", lambda error: errors.append(str(error)))
        response = desktop_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert response and response.status == 200
        expect(desktop_page.locator("#avatar-card")).to_be_visible()
        expect(desktop_page.locator("#avatar-email-dialog")).to_be_visible()
        desktop_page.locator("#avatar-email-input").fill("test@gmail.com")
        desktop_page.get_by_role("button", name="確認白名單").click()
        expect(desktop_page.locator("#avatar-access-status")).to_have_text("人像即時互動已啟用。")
        avatar_access = desktop_page.locator("details#avatar-access")
        avatar_access.locator("summary").click()
        change_email = desktop_page.get_by_role("button", name="輸入／更換 email")
        expect(change_email).to_be_visible()
        assert change_email.bounding_box()["height"] >= 44
        change_email.click()
        desktop_page.locator("#avatar-email-input").fill("voice-only@example.net")
        desktop_page.get_by_role("button", name="確認白名單").click()
        expect(desktop_page.locator("#avatar-access-status")).to_have_text("白名單未確認；語音回覆仍可使用。")
        panel = desktop_page.locator("details.fitness-panel")
        expect(panel).to_be_visible()
        expect(panel).not_to_have_attribute("open", "")
        summary = panel.locator("summary")
        expect(summary).to_contain_text("運動資料")
        summary.click()
        expect(panel).to_have_attribute("open", "")
        assert_no_horizontal_overflow(desktop_page)

        map_link = panel.get_by_role("link", name="地圖")
        food_link = panel.get_by_role("link", name="飲食紀錄")
        nutrition_link = panel.get_by_role("link", name="營養菜單")
        assert urlparse(map_link.get_attribute("href") or "").path == "/map.html"
        assert urlparse(food_link.get_attribute("href") or "").port == 8002
        assert urlparse(food_link.get_attribute("href") or "").path == "/food.html"
        assert urlparse(nutrition_link.get_attribute("href") or "").port == 8000
        assert urlparse(nutrition_link.get_attribute("href") or "").path == "/docs"
        summary_box = summary.bounding_box()
        assert summary_box and summary_box["height"] >= 44, summary_box
        if screenshot_dir:
            desktop_page.screenshot(
                path=str(Path(screenshot_dir) / "assistant-desktop.png"),
                full_page=True,
            )

        mobile = browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=1,
        )
        mobile_page = mobile.new_page()
        mobile_page.route("https://**", lambda route: route.abort())
        mobile_page.on("pageerror", lambda error: errors.append(str(error)))
        mobile_response = mobile_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert mobile_response and mobile_response.status == 200
        expect(mobile_page.locator("#avatar-card")).to_be_visible()
        expect(mobile_page.locator("#avatar-email-dialog")).to_be_visible()
        mobile_page.locator("#avatar-email-input").fill("test@gmail.com")
        mobile_page.get_by_role("button", name="確認白名單").tap()
        expect(mobile_page.locator("#avatar-access-status")).to_have_text("人像即時互動已啟用。")
        mobile_avatar_access = mobile_page.locator("details#avatar-access")
        mobile_avatar_access.locator("summary").tap()
        mobile_change_email = mobile_page.get_by_role("button", name="輸入／更換 email")
        expect(mobile_change_email).to_be_visible()
        assert mobile_change_email.bounding_box()["height"] >= 44
        mobile_panel = mobile_page.locator("details.fitness-panel")
        mobile_summary = mobile_panel.locator("summary")
        mobile_summary.tap()
        expect(mobile_panel).to_have_attribute("open", "")
        assert_no_horizontal_overflow(mobile_page)
        bounds = mobile_page.evaluate(
            """() => [...document.querySelectorAll(
              '.fitness-panel, .fitness-panel summary, .fitness-panel nav a'
            )].map(el => { const r = el.getBoundingClientRect(); return {
              left: r.left, right: r.right, width: r.width, height: r.height,
              visible: r.width > 0 && r.height > 0
            }; })"""
        )
        assert all(item["visible"] for item in bounds), bounds
        assert all(item["left"] >= 0 and item["right"] <= 391 for item in bounds), bounds
        assert all(item["height"] >= 44 for item in bounds[1:]), bounds
        if screenshot_dir:
            mobile_page.screenshot(
                path=str(Path(screenshot_dir) / "assistant-mobile.png"),
                full_page=True,
            )

        assert not errors, errors
        mobile.close()
        desktop.close()
        browser.close()


if __name__ == "__main__":
    host = os.environ.get("BIND_HOST", "127.0.0.1")
    with socket.socket() as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host=host, port=port, access_log=False, log_level="warning")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("local assistant test server did not start")
            run_pc_and_mobile(f"http://{host}:{port}/")
            print("Assistant PC/mobile browser smoke passed")
        finally:
            server.should_exit = True
            thread.join(timeout=5)
