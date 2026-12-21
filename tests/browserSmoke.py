"""Optional live smoke test. Run from the project root with python -m tests.browserSmoke."""

import os
import tempfile
import base64
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread

import uvicorn
from playwright.sync_api import expect, sync_playwright

os.environ.update(
    AMY_PASS="",
    AVATAR_URL="",
    BLOCKCHAIN_PUBLIC_SUMMARY_URL="",
    LIVETALKING_URL="",
    LLM_BASE_URL="",
    LLM_MODEL="",
    LOAD_BALANCER_URL="",
    OPENAI_API_KEY="",
    S2S_LLM_PROVIDER="",
    SPEECH_TO_SPEECH_URL="",
)

from backend.main import app
from tests.authFixtures import access_headers, access_verifier, whitelist_file

_auth_tmp = tempfile.TemporaryDirectory()
os.environ.update(AUTH_WHITELIST_PATH=whitelist_file(_auth_tmp.name), AUTH_PUBLIC_ORIGIN='', FOOD_DATABASE_PATH=_auth_tmp.name + '/food.db', NUTRITION_DB='sqlite', NUTRITION_SQLITE_PATH=_auth_tmp.name + '/nutrition.db', NUTRITION_LOCAL_SYNC_ENABLED='false')
_access_fixture = access_verifier()
_access_fixture.__enter__()
_auth_headers = access_headers()


def stub_network(page):
    """Deterministic browser fixtures. Set LIVE_OUTDOORS=1 to use actual providers."""
    pixel = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
    page.route("https://tile.openstreetmap.org/**",
               lambda route: route.fulfill(content_type="image/gif", body=pixel))
    weather = {"source": "Open-Meteo", "valid_at": datetime.now(timezone.utc).isoformat(),
               "temperature_c": 22, "precipitation_mm": 0, "condition": "多雲"}
    page.route("**/api/v1/weather**",
               lambda route: route.fulfill(json={"data": weather, "request_id": "test"}))

    def plan(route):
        body = route.request.post_data_json
        lat, lon = body["lat"], body["lon"]
        place = {"point": [lat, lon], "kind": "wc", "name": "公廁",
                 "distance": 0, "hours": "", "fee": ""}
        result = {
            "route_id": "dynamic-test", "weather": weather, "agent": "規則式教練",
            "layout": "circuit", "target_km": body["distance_km"], "laps": 1,
            "distance_m": 3020, "distance_km": 3.02, "snap_m": 0,
            "geojson": {"type": "LineString", "coordinates": [
                [lon, lat], [lon + .005, lat + .005], [lon, lat]]},
            "source": "Valhalla / OpenStreetMap", "alternatives": [],
            "terrain": {"min_m": 50, "max_m": 65, "ascent_m": 15,
                        "max_grade_pct": 3, "source": "test"},
            "facilities": {"toilets": 1, "shops": 0, "corridor_m": 150,
                           "source": "test", "places": [place]},
        }
        route.fulfill(json={"data": result, "request_id": "test"})
    page.route("**/api/v1/coach/run-plans/preview", plan)


def check_facilities(page):
    page.locator("#find-facilities").click()
    expect(page.locator("#facility-status")).to_contain_text("興大周邊圖資")
    rows = page.locator("#facility-list button")
    distances = [int(s.split()[0]) for s in rows.locator("span").all_text_contents()]
    assert distances == sorted(distances) and distances[-1] <= 1000
    assert page.locator(".facility-marker.shop").count() > 0
    for kind in ("wc", "shop"):
        expect(page.locator(f".facility-marker.{kind} svg").first).to_be_visible()
        expect(page.locator(f"#facility-list svg.{kind}").first).to_be_visible()
    page.get_by_role("checkbox", name="便利商店").uncheck()
    expect(page.locator(".facility-marker.shop")).to_have_count(0)
    expect(rows.first).to_contain_text("公廁")
    rows.first.click()
    expect(page.locator(".leaflet-popup-content")).to_contain_text("距搜尋中心")
    page.locator("#clear-facilities").click()
    expect(page.locator(".facility-marker")).to_have_count(0)
    expect(page.locator("#facility-list")).to_be_hidden()
    expect(page.locator(".leaflet-popup-content")).to_have_count(0)
    page.get_by_role("checkbox", name="便利商店").check()


def check_module_reuse(page):
    """Mount the public modules in containers with no PACE page IDs."""
    page.evaluate("""async () => {
        const {createRunningMap, searchNearby, createLocationTracker, createRunRecorder} =
            await import("/map-assets/src/modules/outdoors.js?v=modules1");
        const containers = [document.createElement("div"), document.createElement("div")];
        const tileUrl = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
        const center = [24.1211, 120.6743];
        const route = {geojson:{type:"LineString", coordinates:[[120.6743,24.1211],[120.675,24.122],[120.6743,24.1211]]}};
        const maps = [];
        try {
            for (const container of containers) {
                container.style.cssText = "width:300px;height:320px";
                document.body.append(container);
                maps.push(createRunningMap({container, leaflet:window.L, tileUrl, center}));
            }
            const [first, second] = maps;
            const places = await searchNearby(...center);
            if (!places.places.some(place => place.kind === "wc")) throw Error("missing WC");
            first.drawRoute(route);
            first.drawTrack([[center,[24.1212,120.6744]],[[24.1215,120.6747]]],
                {gaps:[[[24.1212,120.6744],[24.1215,120.6747]]]});
            if (!containers[0].querySelector(".gps-gap")) throw Error("missing GPS gap");
            first.drawTrack([[center,[24.1212,120.6744]]]);
            if (containers[0].querySelector(".gps-gap")) throw Error("stale GPS gap");
            first.showFacilities(places.places);
            let receive, stopped;
            const geo = {
                watchPosition(fn) { receive = fn; return 0; },
                clearWatch(id) { stopped = id; },
            };
            const tracker = createLocationTracker({geolocation:geo, secure:true});
            let count = 0;
            tracker.startTracking(position => { count++; first.updatePosition(position); }, () => {});
            receive({coords:{latitude:center[0],longitude:center[1],accuracy:20},timestamp:Date.now()});
            tracker.stopTracking();
            receive({coords:{latitude:24,longitude:120,accuracy:20},timestamp:Date.now()});
            if (stopped !== 0 || tracker.tracking || count !== 1) throw Error("stale tracking");
            if (!containers[0].querySelector(".running-route") ||
                !containers[0].querySelector(".device-position") ||
                !containers[0].querySelector(".facility-marker") ||
                !containers[0].querySelector(".gps-track") ||
                containers[1].querySelector(".running-route, .device-position, .facility-marker")) {
                throw Error("map instances share state or missing layers");
            }
            first.destroy();
            second.drawRoute(route);
            if (!containers[1].querySelector(".running-route")) throw Error("second map stopped");
            const calls = [];
            let snapshot;
            const recorder = createRunRecorder({
                api: async (path, body) => {
                    calls.push({path, body});
                    if (path.endsWith("/start")) return {session:"test", distance_m:0, points:0};
                    return {accepted:true, distance_m:42, points:1,
                        point:{segment:1, position:[body.latitude,body.longitude]}};
                },
                tracker, onPosition:() => {}, onStatus:() => {}, onUpdate:data => {snapshot = data;},
            });
            await recorder.start("run-1");
            receive({coords:{latitude:center[0],longitude:center[1],accuracy:20},timestamp:Date.now()});
            await recorder.stop();
            if (snapshot.distance_m !== 42 || snapshot.segments[0].length !== 1 ||
                calls[1].body.session !== "test" || tracker.tracking) throw Error("GPS adapter failed");
        } finally {
            for (const map of maps) map.destroy();
            for (const container of containers) container.remove();
        }
    }""")


def check_gps_distance_measurement(page, context):
    """Exercise the pure distance filter and the real page using simulated positions."""
    page.evaluate("""async () => {
        const {createGpsDistanceTracker, gpsDistanceMeters} = await import("/map-assets/src/modules/gpsDistance.js");
        const originalNow = Date.now;
        const start = originalNow();
        let now = start;
        Date.now = () => now;
        try {
            const tracker = createGpsDistanceTracker();
            tracker.start();
            const make = (latitude, seconds, accuracy = 5) => {
                now = start + seconds * 1000;
                return {coords:{latitude,longitude:120.6743,accuracy},timestamp:now};
            };
            const a = tracker.append(make(24.1211,0));
            if (!a.accepted || a.distance_m !== 0) throw Error("GPS anchor");
            const jitter = tracker.append(make(24.12111,1));
            if (jitter.accepted || jitter.distance_m !== 0) throw Error("GPS stationary drift");
            const move = tracker.append(make(24.1214,7));
            if (!move.accepted || Math.abs(move.distance_m - gpsDistanceMeters([24.1211,120.6743],[24.1214,120.6743])) > .2) throw Error("GPS distance");
            const jump = tracker.append(make(24.13,8));
            if (jump.reason !== "speed" || jump.distance_m !== move.distance_m) throw Error("GPS jump");
            const poor = tracker.append(make(24.1215,9,60));
            if (poor.reason !== "accuracy" || poor.distance_m !== move.distance_m) throw Error("GPS accuracy");
            const duplicate = tracker.append(make(24.1215,9));
            if (duplicate.reason !== "duplicate") throw Error("duplicate timestamp");
            const move2 = tracker.append(make(24.1217,14));
            if (move2.distance_m < 66 || move2.distance_m > 67) throw Error("cumulative GPS distance");
            const gap = tracker.append(make(24.122,50));
            if (gap.segments.length !== 2 || gap.gaps.length !== 1 || gap.distance_m !== move2.distance_m) throw Error("GPS gap");
            tracker.stop();
            tracker.start();
            const resume = tracker.append(make(24.1225,51));
            if (resume.segments.length !== 3 || resume.gaps.length !== 1 || resume.distance_m !== move2.distance_m) throw Error("pause/resume distance");
            tracker.reset();
            if (tracker.snapshot().distance_m !== 0 || tracker.snapshot().segments.length || tracker.snapshot().gaps.length) throw Error("GPS reset");
            tracker.start();
            tracker.append(make(24.1211,52));
            const fast = tracker.append(make(24.12123,53));
            if (!fast.accepted || fast.distance_m < 14 || fast.segments.length !== 1) throw Error("fast GPS movement");
            const faster = tracker.append(make(24.12143,54));
            if (!faster.accepted || faster.segments[0].length !== 3) throw Error("GPS accuracy allowance");
            const spike = tracker.append(make(24.13,55));
            if (spike.accepted || spike.reason !== "speed") throw Error("GPS outlier");
            const recover = tracker.append(make(24.12168,56));
            if (!recover.accepted || recover.segments.length !== 1 || recover.gaps.length) throw Error("GPS recovery");
        } finally {
            Date.now = originalNow;
        }
    }""")

    context.set_geolocation({"latitude": 24.1211, "longitude": 120.6743, "accuracy": 5})
    page.locator("#gps-distance-start").click()
    expect(page.locator("#gps-distance-status")).to_contain_text("定位已就緒")
    expect(page.locator("#gps-distance-meters")).to_have_text("0")
    page.wait_for_timeout(3500)
    context.set_geolocation({"latitude": 24.12129, "longitude": 120.67436, "accuracy": 5})
    expect(page.locator("#gps-distance-status")).to_contain_text("GPS 測距中")
    expect(page.locator("#gps-distance-meters")).to_have_text("22")
    expect(page.locator("#map .gps-track")).to_be_visible()
    expect(page.locator(".running-route")).to_be_visible()
    # A second movement at about 15 m/s should extend the existing path.
    page.wait_for_timeout(2600)
    context.set_geolocation({"latitude": 24.12164, "longitude": 120.67447, "accuracy": 5})
    expect(page.locator("#gps-distance-meters")).to_have_text("63")
    expect(page.locator("#map .gps-track")).to_have_count(1)
    expect(page.locator("#map .gps-gap")).to_have_count(0)
    page.locator("#gps-distance-stop").click()
    context.set_geolocation({"latitude": 24.1217, "longitude": 120.6743, "accuracy": 5})
    expect(page.locator("#gps-distance-meters")).to_have_text("63")
    page.locator("#gps-distance-reset").click()
    expect(page.locator("#gps-distance-meters")).to_have_text("0")
    expect(page.locator("#map .gps-track")).to_have_count(0)
    expect(page.locator(".running-route")).to_be_visible()
    context.set_geolocation({"latitude": 24.1171, "longitude": 120.6741, "accuracy": 25})


def check_route_preview(page):
    page.evaluate("""async () => {
        const {createRoutePreview} = await import("/map-assets/src/modules/routePreview.js");
        const stylesheet = document.createElement("link");
        stylesheet.rel = "stylesheet";
        stylesheet.href = "/map-assets/src/modules/routePreview.css";
        document.head.append(stylesheet);
        const details = document.createElement("details");
        details.id = "preview-test";
        details.innerHTML = "<summary>Preview test</summary>";
        details.append(createRoutePreview({
            geojson:{type:"LineString",coordinates:[[120.6743,24.1211],[120.675,24.122],[120.6743,24.1211]]},
            facilities:{corridor_m:150,toilets:1,shops:0,places:[
                {point:[24.1211,120.6743],kind:"wc",name:"公廁",distance:0,hours:"",fee:""}
            ]},
        }));
        document.body.append(details);
    }""")
    preview = page.locator("#preview-test")
    preview.locator("summary").click()
    expect(preview.locator(".running-route")).to_be_visible()
    expect(preview.locator(".facility-marker.wc")).to_be_visible()
    preview.locator("summary").click()
    expect(preview.locator(".running-route")).to_have_count(0)
    preview.evaluate("(element) => element.remove()")


def check_browser(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL", "chrome"))
        context = browser.new_context(
            permissions=["geolocation"],
            geolocation={"latitude": 24.1171, "longitude": 120.6741, "accuracy": 25},
            viewport={"width": 1440, "height": 1000},
        )
        context.set_extra_http_headers(_auth_headers)
        page = context.new_page()
        if os.getenv("LIVE_OUTDOORS") != "1":
            stub_network(page)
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
        try:
            expect(page.locator("#pick")).to_be_enabled()
        except AssertionError:
            raise AssertionError({
                "errors": errors, "location": page.locator("#location-status").inner_text(),
                "map": page.locator("#map-status").inner_text(),
                "load": page.locator("#load-error").inner_text(),
            })
        expect(page.locator("#location-status")).to_contain_text("已取得裝置位置")
        expect(page.locator("#mapRegionLabel")).to_contain_text("興大康橋")
        expect(page.locator("#forecast a")).to_be_visible(timeout=20000)
        expect(page.locator("#map .leaflet-tile-loaded").first).to_be_visible(timeout=15000)
        expect(page.locator("#options")).to_have_count(0)
        page.wait_for_timeout(500)
        snapshot(page, "desktop")
        check_module_reuse(page)
        check_route_preview(page)
        check_facilities(page)
        page.locator("#area").select_option("nchu")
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
        assert page.evaluate("window.outdoor.requested_distance_km") == 3
        page.locator("#plan-run").click()
        expect(page.locator("#plan-status")).to_contain_text("已顯示本次動態路線", timeout=60000)
        expect(page.locator("#name")).to_contain_text("路線規劃")
        assert 2.25 <= float(page.locator("#total").inner_text()) <= 3.75
        page.locator("#copy").click()
        expect(page.locator("#copy-status")).to_have_text("已複製路線資訊")
        assert "undefined" not in page.evaluate("window.copiedRoute")
        page.locator("#live").click()
        expect(page.locator("#location-status")).to_contain_text("即時定位中")
        context.set_geolocation({"latitude": 24.1211, "longitude": 120.6743, "accuracy": 35})
        expect(page.locator(".running-route")).to_be_visible()
        expect(page.locator(".device-position")).to_be_visible()
        page.locator("#live").click()
        expect(page.locator("#location-status")).to_contain_text("已停止")
        context.set_geolocation({"latitude": 24.1171, "longitude": 120.6741, "accuracy": 25})
        expect(page.locator(".device-position")).to_have_count(0)
        expect(page.locator(".running-route")).to_be_visible()
        check_gps_distance_measurement(page, context)
        page.locator("#locate").click()
        expect(page.locator("#area")).to_have_value("kangqiao")
        expect(page.locator("#pick")).to_be_enabled()
        page.wait_for_timeout(500)
        snapshot(page, "river")
        page.locator("#time").select_option(index=2)
        expect(page.locator("#forecast a")).to_be_visible(timeout=20000)
        context.set_geolocation({"latitude": 25.03, "longitude": 121.55, "accuracy": 20})
        page.locator("#locate").click()
        expect(page.locator("#location-status")).to_contain_text("已設為出發點")
        expect(page.locator("#area")).to_have_value("")
        expect(page.locator("#mapRegionLabel")).to_have_text("目前位置")
        assert all("lat=" not in u and "lon=" not in u for u in urls if "/api/v1/" in u)
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator("#area").select_option("nchu")
        expect(page.locator("#pick")).to_be_enabled()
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
        expect(page.locator("#map-status")).to_contain_text("底圖無法載入")
        expect(page.locator("#condition")).to_contain_text("請先定位")
        page.locator("#locate").click()
        expect(page.locator("#location-status")).to_contain_text("未授權")
        page.locator("#area").select_option("kangqiao")
        expect(page.locator("#area")).to_have_value("kangqiao")
        expect(page.locator("#condition")).to_contain_text("無法使用")
        assert all("/api/v1/routes?" not in request_url for request_url in urls)
        assert not errors, errors
        browser.close()


def snapshot(page, name):
    if directory := os.environ.get("SCREENSHOT_DIR"):
        page.screenshot(path=Path(directory) / f"pace-{name}.png", full_page=True)


if __name__ == "__main__":
    # Keep this public-map check independent of personal credentials.
    os.environ.update(OPENAI_API_KEY="",ROUTE_AGENT_MODEL="",ROUTE_AGENT_API_KEY="",CWA_API_KEY="",OUTDOORS_API_BASE_URL="",GEOAPIFY_API_KEY="")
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
            check_browser(f"http://127.0.0.1:{port}/map.html")
            print("Browser smoke passed")
        finally:
            server.should_exit = True
            thread.join(timeout=5)
