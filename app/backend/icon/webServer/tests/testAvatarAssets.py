import backend.icon.webServer.app as server
from unittest.mock import patch

import httpx
import pytest


@pytest.mark.asyncio
async def test_web_server_serves_public_frontend_and_character_portraits():
    with patch.object(server, "AUTH_PASS", ""):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://testserver"
        ) as client:
            page = await client.get("/")
            assert page.status_code == 200
            assert '/src/main.js' in page.text

            source = await client.get("/src/main.js")
            assert source.status_code == 200
            assert "features/realtime/client.js" in source.text

            stylesheet = await client.get("/styles/style.css")
            assert stylesheet.status_code == 200
            assert "assets/companion-hero.jpg" in stylesheet.text

            characters = await client.get("/characters.json")
            assert characters.status_code == 200
            assert "xiaoqing" in characters.json()

            for character in ("xiaoqing", "xiaoye", "xiaorou"):
                response = await client.get(f"/assets/avatars/{character}.png")
                assert response.status_code == 200
                assert response.headers["content-type"] == "image/png"
                assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
