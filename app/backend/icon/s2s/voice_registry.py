# -*- coding: utf-8 -*-
"""
voice_registry.py — 角色熱切換（複刻零度 24928 的 voice_registry + 8900 面板）

功能：
  - 從 characters.json 讀角色（label / ref_audio / llm_model / system_prompt）
  - REGISTRY 全域：current 角色、切換、重載檔案（改 json 不用重啟）
  - serve_panel(REGISTRY) → 127.0.0.1:8900 深色角色列表，點擊即切換
  - 整合點：LLM/TTS handler 可讀 REGISTRY.current.* 套用 persona / 音色

純標準庫實作（不引 gradio），避免額外依賴。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

DEFAULT_FILE = Path(__file__).resolve().parent / "characters.json"

PANEL_HTML = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>角色面板</title>
<style>
 body{background:#12141c;color:#e6e6e6;font-family:system-ui;max-width:420px;margin:2rem auto;padding:0 1rem}
 h1{font-size:1.1rem}
 .role{display:block;width:100%;text-align:left;background:#1b2130;border:1px solid #2a3246;
      color:#e6e6e6;padding:.7rem .9rem;margin:.4rem 0;border-radius:10px;font-size:.95rem;cursor:pointer}
 .role:hover{border-color:#2d6cdf}
 .role.cur{border-color:#2d6cdf;background:#16224a}
 .cur-tag{color:#6ea8fe;font-size:.8rem}
 #msg{color:#8b93a7;font-size:.85rem;margin-top:.6rem}
</style></head><body>
<h1>🎭 角色切換</h1>
<div id="list"></div>
<div id="msg"></div>
<script>
const cur = %s;
async function paint(){
 const r = await fetch('/roles'); const d = await r.json();
 document.getElementById('list').innerHTML = '';
 for(const name of Object.keys(d.roles)){
   const b=document.createElement('button'); b.className='role'+(name===d.current?' cur':'');
   b.textContent = d.roles[name].label + (name===d.current?'  ← 目前':'');
   b.onclick = async ()=>{ await fetch('/switch?name='+encodeURIComponent(name));
     document.getElementById('msg').textContent='已切換：'+name; paint(); };
   document.getElementById('list').appendChild(b);
 }
}
paint();
</script></body></html>
"""


class VoiceRegistry:
    """角色登錄：current 角色 + 檔案重載。"""

    def __init__(self, characters_file: str | Path = DEFAULT_FILE):
        self.file = Path(characters_file)
        self._lock = threading.Lock()
        self.characters: dict = {}
        self.current_name: str = ""
        self.reload()

    def reload(self) -> None:
        with self._lock:
            if self.file.exists():
                with open(self.file, encoding="utf-8") as f:
                    self.characters = json.load(f)
            if not self.characters:
                self.characters = {"小助": {"label": "小助", "system_prompt": ""}}
            if self.current_name not in self.characters:
                self.current_name = next(iter(self.characters))

    def names(self) -> list:
        return list(self.characters.keys())

    def switch(self, name: str) -> bool:
        with self._lock:
            if name in self.characters:
                self.current_name = name
                return True
            return False

    @property
    def current(self) -> dict:
        with self._lock:
            return self.characters.get(self.current_name, {})

    def current_value(self, key: str, default=""):
        return self.current.get(key, default)

    def current_system_prompt(self) -> str:
        return self.current_value("system_prompt", "")

    def current_ref_audio(self) -> str:
        return self.current_value("ref_audio", "")

    def current_llm_model(self) -> str:
        return self.current_value("llm_model", "")


REGISTRY = VoiceRegistry()


def serve_panel(registry: VoiceRegistry, host: str = "127.0.0.1", port: int = 8900) -> threading.Thread:
    """背景啟動角色切換面板（http://127.0.0.1:8900/）。"""

    class PanelHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # 安靜
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/roles":
                with registry._lock:
                    body = json.dumps(
                        {"current": registry.current_name, "roles": registry.characters},
                        ensure_ascii=False)
                self._send(200, body.encode("utf-8"), "application/json; charset=utf-8")
            elif path == "/switch":
                q = self.path.split("?", 1)[1] if "?" in self.path else ""
                name = ""
                for part in q.split("&"):
                    if part.startswith("name="):
                        from urllib.parse import unquote
                        name = unquote(part[5:])
                ok = registry.switch(name)
                self._send(200, json.dumps({"ok": ok, "current": registry.current_name},
                                           ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            else:
                self._send(200, PANEL_HTML.replace("%s", json.dumps(registry.current_name,
                                                                    ensure_ascii=False)).encode("utf-8"))

    server = ThreadingHTTPServer((host, port), PanelHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    serve_panel(REGISTRY)
    print("角色面板: http://127.0.0.1:8900/  目前:", REGISTRY.current_name)
    print("角色:", REGISTRY.names())
    threading.Event().wait()
