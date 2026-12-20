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

import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.app.main import app
from backend.app import auth
from auth_fixtures import seed_auth_session

_auth_tmp = tempfile.TemporaryDirectory()
os.environ.update(AUTH_DB_PATH=_auth_tmp.name + '/auth.db', AUTH_EMAIL_WHITELIST='test@gmail.com', AUTH_SECRET='t' * 32, GMAIL_USER='test@gmail.com', GMAIL_APP_PASSWORD='test', AUTH_COOKIE_SECURE='false', AUTH_PUBLIC_ORIGIN='')
_auth_token = seed_auth_session('test@gmail.com')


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
        login_context = browser.new_context(viewport={"width": 1280, "height": 800})
        login_page = login_context.new_page()
        login_page.route("https://**", lambda route: route.abort())
        login_response = login_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert login_response and login_response.status == 200
        assert urlparse(login_page.url).path == "/login", login_page.url
        expect(login_page.locator("#email")).to_be_visible()
        expect(login_page.locator("#code")).to_be_visible()
        assert login_page.title() == ""
        assert login_page.locator("h1, h2").count() == 0
        assert_no_horizontal_overflow(login_page)
        desktop_login_controls = login_page.locator("#email, #code, #send, form button[type=submit]").all()
        assert all((control.bounding_box() or {}).get("height", 0) >= 44 for control in desktop_login_controls)
        login_context.close()

        desktop = browser.new_context(viewport={"width": 1280, "height": 800})
        desktop.add_cookies([{'name': auth.COOKIE, 'value': _auth_token, 'url': base_url}])
        desktop_page = desktop.new_page()
        desktop_page.route("https://**", lambda route: route.abort())
        desktop_page.on("pageerror", lambda error: errors.append(str(error)))
        response = desktop_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert response and response.status == 200
        expect(desktop_page.locator("#avatar-card")).to_be_visible()
        panel = desktop_page.locator("details.fitness-panel")
        expect(panel).to_be_visible()
        expect(panel).not_to_have_attribute("open", "")
        summary = panel.locator("summary")
        expect(summary).to_contain_text("運動資料")
        summary.click()
        expect(panel).to_have_attribute("open", "")
        logout = panel.get_by_role("button", name="登出")
        expect(logout).to_be_visible()
        assert logout.bounding_box()["height"] >= 44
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
        mobile.add_cookies([{'name': auth.COOKIE, 'value': _auth_token, 'url': base_url}])
        mobile_page = mobile.new_page()
        mobile_page.route("https://**", lambda route: route.abort())
        mobile_page.on("pageerror", lambda error: errors.append(str(error)))
        mobile_response = mobile_page.goto(base_url, wait_until="networkidle", timeout=20000)
        assert mobile_response and mobile_response.status == 200
        expect(mobile_page.locator("#avatar-card")).to_be_visible()
        mobile_panel = mobile_page.locator("details.fitness-panel")
        mobile_summary = mobile_panel.locator("summary")
        mobile_summary.tap()
        expect(mobile_panel).to_have_attribute("open", "")
        mobile_logout = mobile_panel.get_by_role("button", name="登出")
        expect(mobile_logout).to_be_visible()
        assert mobile_logout.bounding_box()["height"] >= 44
        mobile_login_context = browser.new_context(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=1,
        )
        mobile_login = mobile_login_context.new_page()
        login_response = mobile_login.goto(base_url, wait_until="networkidle", timeout=20000)
        assert login_response and login_response.status == 200
        assert urlparse(mobile_login.url).path == "/login", mobile_login.url
        expect(mobile_login.locator("#email")).to_be_visible()
        expect(mobile_login.locator("#code")).to_be_visible()
        assert_no_horizontal_overflow(mobile_login)
        mobile_login_controls = mobile_login.locator("#email, #code, #send, form button[type=submit]").all()
        assert all((control.bounding_box() or {}).get("height", 0) >= 44 for control in mobile_login_controls)
        mobile_login_context.close()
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
