# CyborAssistant — freedidi 24928 複刻專案

效仿零度解說「本地 AI 賽博女友」24928 教學（https://www.freedidi.com/24928.html）的 speech-to-speech
複刻改造。**定位：照教學/官方套件安裝再談客製**；與自研的 CyborAgent（8765 瀏覽器助教）是兩個不同專案。

## 目前目標（2026-12-08 更新）

目前目標是使用 RTX 4090 執行 MuseTalk 嘴部重繪，讓人像與播放語音同步；CPU／RMS 動畫是回退，不構成 GPU 口型驗收。LLM 可採遠端、CPU 或較小模型，優先保留口型所需顯存。逐句合成及首段語音 ≤1.5 秒等互動目標仍需實測。現況及驗收見 [Avatar 設計](avatar.md#目前-gpu-口型狀態與驗收2026-12-08) 和[進度計畫](plan.md)。

本文件後續 GPU／MuseTalk、模型容量及部署紀錄均為歷史，未在目前 checkout 驗證；其中效能和顯存數字不能當作現況或容量保證。

## 目錄
- `app/webUI/icon/` — 網頁前端與共用角色圖片
- `app/backend/icon/` — 數位人服務與 WebUI API 伺服器
- `app/backend/icon/s2s/` — **複刻工作區**：speech-to-speech @ commit `788135e`
  （root 佈局、內建 `--tts qwen3` CUDA；複刻檔：characters.json / voice_registry.py / s2s_pipeline.py / TTS/qwen3_tts_handler.py 四處接線，
  詳見 `app/backend/icon/s2s/CYBORAGENT-24928-README.md`）
- `app/backend/icon/webServer/` — 登入、WebSocket／Avatar 代理及 FastAPI 路由
- `scripts/icon/` — downloadMsBase.sh（Qwen3-TTS Base 下載）、mkcertSetup.bat
- `doc/` — 本文件；`avatar.md` 說明數位人、MCP/JSON 控制與口型方案，`manual.md` 為使用者版操作說明
- `certs/` — mkcert 憑證（供 LAN HTTPS；CyborAgent 與本專案共用同一 LAN 憑證）

## 環境（Windows 端，24928 桌面收音需要）
- Python 僅 3.11.16：`C:\Users\shaun\AppData\Roaming\uv\python\cpython-3.11.16-windows-x86_64-none\python.exe`
  （uv 管理；pip 走阿里雲鏡像）
- WSL 無麥克風輸入 → 桌面收音模式只能在 Windows 端跑；但 repo 支援
  `--mode websocket`（瀏覽器收發音訊）→ 亦可在 WSL 跑 + 網頁端訪問

## 模型進度
- Qwen3-TTS-12Hz-1.7B-Base ✅ 4.3GB `/mnt/d/models/qwen3-tts-base`（嘴巴）
- faster-whisper large-v3-turbo ✅（耳朵，WSL/Windows 皆可用）
- Qwen3-14B Q4_K_M 🟡 ~9GB 續傳中（大腦備選；可先用 LM Studio 172.17.64.1:1234）
- 小助參考音 ✅ `app/backend/icon/s2s/voices/tutor_ref.wav`（13s）+ full 25s（ref_text 已入 characters.json）

## 下一步
> 以下為 2026-09 的歷史規劃，現況尚待重新驗證。請以[開發進度計畫](plan.md)追蹤目前工作。

1. 卸載 gemma → 跑 `scripts/icon/runS2sWebsocket.sh` 做 GPU 端到端語音對話驗證
2. nginx TLS 反代 → s2s WebSocket（憑證已有），對接前端協定
3. 角色面板 http://127.0.0.1:8900（已實測可切換；hot-switch 深度整合待做）

## 進度（2026-09-10）
- ✅ WSL 端 venv `~/.venvs/s2s` 依賴裝妥、角色面板與耳朵（whisper）已實測
- ✅ 啟動腳本 `scripts/icon/runS2sWebsocket.sh`（含 OPENAI_API_KEY/HF_HOME/模型路徑）
- ⏳ 進度與踩坑詳見 `app/backend/icon/s2s/CYBORAGENT-24928-README.md`「實測狀態」

## 上線狀態（2026-09-10，歷史紀錄）

以下登入方式、網址與服務狀態為歷史紀錄，本輪未檢查或變更部署；目前設定請以實際環境為準。
**對外網址 https://amy.hackmad.net**（Cloudflare Tunnel `cybor` → 本機 8766，HTTP Basic 登入
`Shaun` / 密碼同 CyborAgent）。與 CyborAgent（8765 / cybor.hackmad.net）是兩條獨立服務。

```
瀏覽器 ──https──> Cloudflare 邊緣 ──tunnel──> WSL:8766 (demo 前端, Basic Auth)
                                              └─ /v1/realtime WS 代理 → WSL:8770 (s2s realtime 後端)
                                                                          → LM Studio gemma(LLM) + whisper(STT) + Qwen3-TTS(CUDA)
```

| systemd --user 服務 | 內容 | 埠 |
|---|---|---|
| `cybor-assistant-backend` | `s2s_pipeline.py --mode realtime` | 8770（僅本機/tunnel 內） |
| `cybor-assistant-web` | 官方 demo UI（`webUI`） | 8766（公開入口） |

管理：`systemctl --user restart cybor-assistant-backend cybor-assistant-web`、
`journalctl --user -u cybor-assistant-backend -f`

### 踩坑（已修）
1. **模型目錄缺 `vocab.json`** → Qwen3-TTS tokenizer 建不起來（`vocab and merges must be both be from
   memory or both filenames`）。官方 repo 有 `vocab.json`，補下載即解。
2. **demo 是 OpenAI Realtime 協定**，不是 `--mode websocket` 的原始 PCM：後端要用 `--mode realtime`，
   前端用官方 demo（`npm ci` 後由 `app/backend/icon/webServer/app.py` 供應 UMD bundle）。
3. **SPEECH_TO_SPEECH_URL 會送到瀏覽器** → 必須填公開位址 `wss://amy.hackmad.net/v1/realtime`；
   demo server 需自建 `/v1/realtime` WS 代理（含 subprotocol 轉發）才能一邊驗登入、一邊接到 8770。
4. **Basic Auth 只擋 HTTP 會漏掉 WebSocket** → WS 端點也要檢查 `Authorization` 標頭。
5. GPU：gemma(18GB) + whisper(1.6GB) + Qwen3-TTS(4GB) ≈ 22.5GB，剛好塞進 24GB；若要跑大量其他模型需先卸載 gemma。

## 數位人（女像 + 口型）2026-09-10

零度原教學（24928）**沒有女像**——它只有 VAD/STT/LLM/TTS 四層 + 8900 角色面板。帶數位人的版本是另一支
分支：`~/dev/ai-girlfriend`（github.com/qinsg/ai-girlfriend），但它**只支援 Apple Silicon（MLX）**。
本專案把它移植到 CUDA 並接進現有部署。

### 架構
```
待機：角色立繪 → ffmpeg 呼吸循環 mp4（8s、無縫、720x1152）→ 瀏覽器持續播放
說話：後端 TTS 音訊 → avatar 服務(/lipsync) → MuseTalk CUDA 只重繪下半臉
      → 疊在待機畫面上連續播放（短片自帶聲音，所以前端會延後播音）
```

| 服務 | 埠 | 說明 |
|---|---|---|
| `cybor-assistant-avatar` | 8771（僅本機） | `app/backend/icon/service.py`；`/idle/{角色}`、`/lipsync`、`/warmup`。關鍵環境變數：`AVATAR_BATCH_SIZE=8`、`MUSETALK_MOUTH_FPS=6`（batch 越大吃越多顯存） |
| 前端代理 | 8766 | `app/backend/icon/webServer/app.py` 的 `/api/avatar/*` 轉發（瀏覽器只打同源，服務位址不外洩） |
| `lmstudio-idle-unload.timer` | — | WSL systemd timer（每 5 分鐘）：兩個助理都沒在用 LLM 時 `lms unload --all`，把 gemma 的顯存放給口型服務用（下次對話自動載回） |

### DeepSeek API（可選，環境變數啟用）

本機語音管線仍預設使用既有 LLM 設定。設 `S2S_LLM_PROVIDER=deepseek` 後，`provider_config.py` 會在 CLI 參數整理完畢後覆蓋為 `open_api`、`deepseek-flash`、Responses API 串流與 `https://api.deepseek.com`；Key 只從 `DEEPSEEK_API_KEY` 環境變數讀取，不記錄、不輸出。DeepSeek 只取代文字 LLM，不取代本機 STT、Qwen3-TTS 或 MuseTalk。低延遲模式以 Responses API 的 `reasoning.effort=none` 關閉 reasoning。使用方式與 HTTPS LAN 試跑指令見根目錄 README「內網 HTTPS 試跑」。

### 待機動作（眨眼／視線）2026-09-11

零度原版（`qinsg/ai-girlfriend`，MLX）的待機動作不是縮放動畫，而是**用 LivePortrait 把一段驅動影片
（官方 `d14.mp4`）的「眼睛動作」轉移到角色立繪上**，再用 ffmpeg 正放+倒放拼成無縫循環。本專案已移植到 CUDA：

```
立繪 + d14.mp4（4 秒，眨眼/視線）──LivePortrait(CUDA)──▶ 眼睛動作轉移
   ──▶ ffmpeg 正+倒放拼接（8 秒無縫循環、720 寬、25fps）──▶ 待機 mp4（快取，每個角色只做一次）
```

- 產生器：`app/backend/icon/renderIdle.py`（呼叫官方 LivePortrait `inference.py`，參數照原版：
  `--animation_region eyes --flag_relative_motion --flag_do_crop --flag_pasteback --flag_stitching
  --flag_crop_driving_video --driving_multiplier 0.9`）
- **眼睛合成（2026-09-11 修正，很重要）**：LivePortrait 的生成器固定用 512×512 重繪整張臉，而立繪
  臉部有 ~800px，被放大 ~3.5 倍後**整張臉會糊掉**（實測嘴巴帶清晰度 424 → 33，使用者回報「嘴型變成
  模糊的一塊」）。所以 `renderIdle.py` 現在只取「會動的眼睛區」（逐像素時間變異 > 門檻 → 用臉框限制在
  眼睛帶 → 膨脹＋羽化）覆蓋回**原始銳利的立繪**，並對眼睛區做輕度 unsharp。實測合成後嘴巴清晰度
  419（≈原圖 421），眼睛動作完整保留。
- 服務端：`app/backend/icon/service.py` 的 `_ensure_idle()` 會優先用 LivePortrait；**需要三個環境變數**
  `AVATAR_LIVEPORTRAIT_PY` / `AVATAR_LIVEPORTRAIT_REPO` / `AVATAR_IDLE_DRIVER`（都設在
  `~/.config/systemd/user/cybor-assistant-avatar.service`）。任何一步失敗都會印 traceback 並**自動退回**
  ffmpeg 呼吸循環，服務不會掛掉（`/health` 的 `engine` 欄位會顯示目前用哪一種）。
- 環境：repo `/home/user/dev/liveportrait`、venv `~/.venvs/liveportrait`、驅動影片
  `<repo>/assets/examples/driving/d14.mp4`（536 帧，取前 4 秒）。
- 量測工具：`app/backend/icon/checkIdleMotion.py`（靜止像素比例、眼睛/嘴巴動作比、跳格率、**嘴巴清晰度
  對照原始立繪**）。實測：LivePortrait 合成版「靜止像素 97%、眼睛/嘴巴動作比 121~453、嘴巴清晰度
  為原圖的 0.81~0.89」；舊的 ffmpeg 呼吸循環則是「整張臉都在動」。**兩個坑**：(1) 眼睛帶要用臉框高度的
  0.32~0.58（太窄只量到眉毛，會誤判成「眼睛沒動」）；(2) 只看「動作」不夠，**一定要一起看清晰度**，
  否則整張臉糊掉也會被判成通過。
- 換角色立繪或驅動影片後：刪掉 `app/icon/.runtime/avatar-idle/<角色>-idle.*`、重啟 avatar 服務重新產生
  （約 20~25 秒/角色），並**把前端 `ui/avatar.js` 的 `?v=idle-stream-vN` 版號往上跳**（否則手機快取舊影片）。

### 對話怪問題（2026-09-11 修）
1. **回覆牛頭不對馬嘴、只講一句無關的話（例如 "Hello there!"）**：前端把「陪伴工具」（web_search／
   camera_snapshot）**開啟**後送到 session，本地 gemma-3-12b 的工具呼叫不穩 —— 實測宣告工具時模型只發出
   `function_call`、**回覆文字是空的**，TTS 就退回講 `"Hello."` 這種罐頭語。修法：
   - 前端 `STORAGE_KEYS.tools` 改版號 `s2s.ws.tools.v2` → 舊的「已開啟」狀態自動重置成預設關閉
   - `qwen3_tts_handler.process()`：沒有文字時**不再退回講 "Hello."**，改為直接不出聲並記 log
     （純工具呼叫的回合本來就不該出聲）
2. **角色聲音不是自己的**：前端只在 localStorage 沒有 voice 時才套用角色預設，而舊值留著
   `"Serena"`（不在 roles 清單裡）→ 後端每次都記 `Ignoring Qwen3-TTS session voice override ... 'Serena'`，
   實際用的是後端預設參考音。修法：`loadCharacterPresets()` 發現存的 voice 不是任何角色的 voice 就用
   角色預設覆蓋；`selectCharacter()` 同步寫入 `settings.voice`／`settings.instructions` 並存檔
   （原本只改 UI 下拉選單，連線時用的 `settings` 沒被改到）。

**移植核心**：`~/dev/ai-girlfriend/avatar/lipsyncCuda.py`（MuseTalk v1.5 官方 CUDA 實作），
權重放 `/mnt/d/models/musetalk`（unet.pth 3.2G + sd-vae 320M + whisper-tiny 149M）。

### 歷史實測（本 checkout 未驗證）
- 口型：3 秒音訊 → 2.19 秒生成（**0.73× 實時**，比播放快）；峰值 VRAM ~4.7GB
- 服務常駐後三方共存 22.3 / 23.0 GB

### 串流口型切點
- 前端過去每累積固定 1 秒 PCM 就送一次 MuseTalk；若剛好切在音節中間，短片邊界可能出現嘴型跳動。
- 現在用 24 kHz mono PCM16 的 20 ms RMS 視窗，在 850–1150 ms 範圍內選音量最低的切點（每 10 ms 搜尋；能量相同時偏向 1 秒目標）。最多等待約 1.16 秒取得完整搜尋窗，最終不足一窗的尾段仍在 response 結束時送出。
- 這只減少 MuseTalk 片段在語音中的任意切斷，不改變模型本身的 6 fps 嘴型取樣，也不等同音素／viseme 級校準。沒有明顯停頓時，只能選搜尋窗內相對低能量的位置，不能保證切在音節邊界。測試：`cd webUI && npm run test:audio-chunking`。

### 為了塞進 24GB 的取捨
| 項目 | 調整 |
|---|---|
| LLM | `gemma-4-26b-a4b-it`(18G) → **`gemma-3-12b@q4_k`**（ctx 4096） |
| STT | whisper `float16` → `int8_float16` |
| 口型 | batch 16、嘴型關鍵帧 6fps（原本 32 / 8fps） |

### 踩坑（給未來的自己）
1. **MuseTalk 權重一定要驗 sha256**。HF 的 `.incomplete` 不是「從 0 開始的連續位元組」，用
   `curl -C -` 續傳會產出損壞檔（症狀：`PytorchStreamReader failed reading file data/2`）。
   正確做法：8 條並行 range 下載 → 併接 → 比對 `x-linked-etag` 的 sha256。
2. **hf_hub 下載會卡**（Xet 未裝 hf_xet 時走 HTTP，速度掉到 0）；用 curl 並行反而穩。
3. `whisper.encoder(...).hidden_states` 回傳的是**每層一個 tensor 的 tuple**，要先
   `torch.stack(hidden_states, dim=2)`，不能直接 append。
4. **libx264 需要偶數寬高**；立繪 1145×1374 會讓 ffmpeg 直接失敗（裁 1px 成偶數）。
5. 用 `importlib` 從檔案載入模組時**必須先寫進 `sys.modules`**，否則模組內的 `@dataclass`
   會爆 `AttributeError: 'NoneType' object has no attribute '__dict__'`。
6. 起始按鈕是 `#main-circle`（`.orb-wrap button` 會點到靜音鈕）。
7. **臉框不要自己算**。立繪的臉框要交給 `lipsync_cuda.detect_face_box()`（Haar + 向上擴 35%、
   下緣停在下巴）。自製的「1.6 倍正方形」框會框到胸口，重繪區域會低到畫面高度 0.36~0.72
   （正確約 0.31~0.58），看起來就像「人像沒反應」。
8. **待機影片動作要夠明顯**。縮放 1.2% 幾乎看不出來（會被當成靜止照片）；用 2.8% + 0.5% 垂直
   浮動（餘弦、首尾同相位 → 無縫），桌機/mobile 都看得出「活著」，且 0 GPU 成本。
9. **iOS 會擋掉「帶音訊的影片」自動播放**（口型短片是在等伺服器生成後才 `play()`，不在手勢內）。
   解法：`#avatar-speech-video` 加 `muted`（靜音影片任何瀏覽器都允許自動播放），聲音改由
   `c.playPcm16()` 走 AudioContext（點圓球時已解鎖）。兩者同源同時起播 → 嘴型與聲音同步。
   另加保險：`play()` 若仍被拒就只播聲音（至少聽得到）。
10. **改前端要跳快取版號**（`?v=audio-24k-v5` → `?v=avatar-muted-v1`），否則手機還是舊檔。
11. **「人像不會動嘴」＝ 顯存被吃滿**（2026-09-11 實際踩到）：
    - **第一層原因**：MuseTalk 是第一次說話才載入，那時要向 GPU 要空間；若顯存已被其他模型
      （LM Studio gemma／whisper／Qwen3-TTS）占滿，載入失敗並回
      `Lip-sync failed: Cannot copy out of meta tensor; no data!`，之後每次 `/lipsync` 都立刻 500，
      必須重啟服務才會好。已改成**服務啟動時預載**（日誌 `[warmup] MuseTalk 預載完成`）。
    - **第二層原因（真正的大戶）**：PyTorch 快取配置器。MuseTalk 權重只有 **1.9 GiB**
      （vae 0.16 + unet 1.58 + whisper-tiny 0.07），但 warmup／渲染會讓 `torch.cuda.memory_reserved()`
      膨脹到 **8.36 GiB 且永不歸還**（空閒時仍是 8.36）。三個服務＋gemma 一起就把 23GB 吃光 →
      GPU 100% 空轉 → 口型渲染從 1 秒變 **47 秒**甚至逾時（前端看起來就是「嘴巴不動」）。
      修法：`app/backend/icon/service.py` 的 `_free_cuda_cache()`，在預載完成後與**每次渲染結束後**
      呼叫 `torch.cuda.empty_cache()` → 常駐降到 **2.42 GiB（省 ~5.9 GiB）**，渲染速度不變。
      另把 `AVATAR_BATCH_SIZE` 由 16 降到 8（再省約 0.8 GiB）。
    - **輔助**：`lmstudio-idle-unload.timer`（WSL，每 5 分鐘）在兩個助理都沒在用 LLM 時
      `lms unload --all`，把 gemma 的顯存放掉；下次對話 LM Studio 會自動載回（約 5 秒）。
    - 排查指令：`curl -s http://127.0.0.1:8771/health`（看 `museTalkLoaded`）、
      `/mnt/c/Windows/System32/nvidia-smi.exe --query-gpu=memory.used,memory.free,utilization.gpu --format=csv`、
      `journalctl --user -u cybor-assistant-avatar -n 50`。

### 自我檢測
`app/webUI/icon/tests/manual/avatarE2eCheck.mjs`：用 Playwright + 假麥克風跑一次完整流程（待機 → 點圓球 → WS →
口型片段連續生成 → 播放），會印出 avatar API 呼叫與錯誤。
```bash
read -rsp 'AMY_PASS: ' AMY_PASS; echo; export AMY_PASS
PATH=~/.nvm/versions/node/v24.14.1/bin:$PATH node app/webUI/icon/tests/manual/avatarE2eCheck.mjs
```

### 角色與登入（2026-09-11）

**三個角色**（要三處一起加：`app/webUI/icon/public/characters.json`、`app/backend/icon/service.py` 的 `PORTRAITS`、
`app/backend/icon/s2s/voices/<id>_ref.wav`）：

| 角色 | 人設 | 參考音（`voices/`） | 聲線來源 |
|---|---|---|---|
| 小晴 | 開朗 | `xiaoqing_ref.wav` | edge-tts `zh-CN-XiaoxiaoNeural` |
| 小夜 | 沉靜 | `xiaoye_ref.wav` | edge-tts `zh-TW-HsiaoChenNeural` |
| 小柔 | 體貼 | `xiaorou_ref.wav` | edge-tts `zh-TW-HsiaoYuNeural` |

> 2026-09-11：舊批次（09-10 建的小滿 `xiaoman`、小雪 `xiaoxue`）已移除，只留 09-11 06:31 這批新模型。
> 備份在 `D:\dev\_removed\20260911-xiaoman-xiaoxue\`（立繪／參考音／待機影片），git 歷史也還在。

參考音規格：24kHz 單聲道 wav、約 14–20 秒，**必須附同名 `.txt` 逐字稿**（缺逐字稿時模型會拿別的角色文字
去配這把聲音 → 生成異常冗長，實測 14 字回覆會變成 28.8 秒音訊）。重新產生用 edge-tts
（venv：`~/dev/intel-station/.venv`）＋ `ffmpeg -ar 24000 -ac 1`。新增角色後要
`POST /warmup?character=<id>` 生成待機影片＋預處理，前端才會順。

**人像選擇 UI**：頭像卡下方 `#avatar-strip`，可左右拖曳／滑動，**滑動停止後最靠近中央者自動選取**，
點頭像也可直接切（`main.js` 的 `selectCharacter()` / `syncAvatarStrip()` / `renderAvatarStrip()`）。
切換人像立即生效；**人設與聲線要下次開始對話才套用**。

**登入**：已由 HTTP Basic 彈窗改為**網頁登入表單＋簽章 cookie**（`/login`、`/logout`）。
原因：App 內建瀏覽器（LINE/Discord）會封鎖 Basic 彈窗，手機上看起來像「完全沒反應」。
Basic 認證仍保留給腳本／工具。cookie 金鑰由帳密推導 → 改密碼即讓所有登入失效。
**測試腳本密碼改由環境變數 `AMY_PASS` 提供**（原本硬編在 5 支 `*-check.mjs` 裡，已清除）：
執行 `app/webUI/icon/tests/manual/loginCheck.mjs`；未設定 `AMY_PASS` 會直接報錯結束。
⚠️ **測試腳本要用 `extraHTTPHeaders: {Authorization: ...}`**，不能用 Playwright 的
`httpCredentials`（因為未登入時回 303 而非 401，Playwright 不會送出憑證）。

### 尚未做
- ~~**眨眼/視線**（LivePortrait）：只有 MLX 版，CUDA 版待移植~~ → **2026-09-11 已完成**，見下方「待機動作」。
- **音色對齊**：Amy 的聲音仍來自後端角色註冊表的「小助」音色，人設文字是「小滿」。

## Git 版本（2026-09-11）

本目錄已建立獨立 private repo，遠端 `AWEOFIJ/CyborAssistant`。

| 不入庫（需自行準備） | 原因 |
|---|---|
| `certs/` | 含 CA 私鑰 → 用 `scripts/icon/mkcertSetup.bat` 重產 |
| `scripts/icon/mkcert.exe` | 4.9MB 第三方二進位 → 自行下載 |
| `app/webUI/icon/node_modules/` | `npm ci` 還原 |
| `app/icon/.runtime/`、`*.log`、`demo.bak.20260910/` | 執行期產物與開發備份 |
| `.env` | 本機設定，可能包含金鑰 |

`app/backend/icon/s2s` 原本是上游 clone（`speech-to-speech/.git`）的 **linked worktree**，
為建立獨立 repo 已移除其 `.git` 連結（worktree 紀錄也已 prune）。
上游來源為 `huggingface/speech-to-speech` @ `788135e`；現在的專案不需要上游 worktree。
密碼一律走環境變數（`AMY_PASS`、CyborAgent 用 `TUTOR_PASS`），程式與文件不留明碼。

## 相關
- 24928 原文：https://www.freedidi.com/24928.html（需登入制夸克 zip 內含零度改造檔；本專案採自行複刻替代）
- CyborAgent（自研 8765）：`D:\dev\CyborAgent\doc\README.md`
