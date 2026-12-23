# Avatar 數位人、口型與 MCP 控制

## 需求目標與目前界線

截至 2026-12-20，本機已完成一次桌面及手機尺寸 Chromium 模擬的文字回合端到端驗收：LM Studio Qwen3-8B → Qwen3-TTS → Wav2Lip 有聲 MP4 → 瀏覽器口型影片播放。它只證明暖機後的短句／單輪文字輸入；瀏覽器麥克風至 STT、冷啟動、長對話／中斷、實體手機／iOS autoplay 和正式安裝重建尚未驗收。MuseTalk 仍是預設引擎；Wav2Lip 需明確設定 `AVATAR_LIPSYNC_MODULE` 才啟用。專案尚無 `.model3.json`／`.moc3` Live2D 模型。

## 本機實際端到端驗收（2026-12-20）

- 推論服務只使用 loopback：LM Studio OpenAI-compatible API `127.0.0.1:1234`（Qwen3-8B Q4_K_M、llama.cpp CUDA 12 runtime）、S2S WebSocket `127.0.0.1:8770`、Wav2Lip avatar `127.0.0.1:8771`。WebUI 回報的 S2S URL 為 `ws://127.0.0.1:8770/v1/realtime`；沒有呼叫外部 LLM/TTS API。
- WebUI 瀏覽器測試使用隔離的測試登入 fixture 與暫存 SQLite；未讀取或覆寫專案既有資料庫／私密設定。
- 以真實 Chromium WebSocket 前端，由文字輸入框送出「請用一句很短的繁體中文確認你收到訊息，並問候我。」；桌面與手機模擬均收到本機模型回覆「收到你好呀」，並觀察到 `response.output_audio.delta`。測試前模型、TTS 和口型服務均已載入／暖機；此為單輪文字輸入，不是麥克風語音輸入。

| 瀏覽器設定 | 送出至文字與完整回應 | 送出至瀏覽器 `playing` 事件 | Avatar HTTP／MP4 | 推論影片播放 |
|---|---:|---:|---|---|
| 桌面 1280×900 | 1.383 秒 | 1.424 秒 | HTTP 200；139,469 bytes；26 幀；Wav2Lip render 0.709 秒；duration 1.024 秒 | H.264 720×1080 + AAC 24 kHz mono；`readyState=4`、未靜音、播放中、`currentTime=0.292s` |
| 手機模擬 390×844 | 1.386 秒 | 1.428 秒 | HTTP 200；148,319 bytes；28 幀；Wav2Lip render 0.712 秒；duration 1.100 秒 | H.264 720×1080 + AAC 24 kHz mono；`readyState=4`、未靜音、播放中、`currentTime=0.302s` |

- 上表是各一次暖機後的瀏覽器量測：第一個時間到 assistant 文字與 avatar HTTP 回應 body 完成，第二個時間到瀏覽器 `playing` 事件；均非冷啟動或聲學設備端的首音量測。用瀏覽器實際播放的 Blob 另存 MP4 後以 ffprobe 驗證音訊／影片軌；0.12 秒與 0.82 秒影格的嘴部開合不同。桌面與手機均無 page/console error 或水平溢位；390px 手機的輸入框在 viewport 內，聊天按鈕可點開並顯示完整 assistant 回覆。
- 手機結果為 Playwright Chromium 390×844、touch emulation，不是實體手機；未測 iOS/Safari autoplay。只測一個角色、一輪短訊息，未測多輪、長對話、打斷、角色切換、長時間穩態或冷啟動。Faster-Whisper 曾以本地參考音訊做 CUDA smoke test，但尚未驗證瀏覽器收音 → STT → LLM → TTS → 口型完整路徑。
- 此次 E2E 使用既有本機 venv 的 `faster-qwen3-tts==0.3.2`、`qwen-tts==0.1.1`、`transformers==4.57.3`、`huggingface-hub==0.36.2`、`tokenizers==0.22.2`、`av==18.1.1`，不是乾淨安裝 `scripts/icon/requirements-s2s.txt`。該 requirements 目前 pin `faster-qwen3-tts==0.4.0`／`transformers==5.16.1` 等組合；乾淨環境可重現性尚未驗證，不能以本次既有 venv E2E 代替。
- 驗證結果：WebUI `npm test` 56/56 通過；WebUI proxy `testLivetalkingProxy.py` 4/4 通過；後端 `testLipsyncWav2lip.py` 13/13 通過；`ty check`（使用實際 GPU venv，忽略既有 FastAPI `on_event` deprecation）通過。Wav2Lip 權重／人物素材商用授權仍未核實；部署前應逐項確認授權。

## 目前 GPU 口型狀態與驗收（2026-12-08）

- 本次本機驗收使用 RTX 4090、LM Studio 本地 Qwen3-14B、Qwen3-TTS 與 Wav2Lip256；所有測試服務只綁 `127.0.0.1`，完成後均已停止。LM Studio 是既有服務，沒有由本次測試停止。
- WebUI 實際送出繁體文字「你好，請只用繁體中文，回覆一句話：今天也很高興見到你。」；模型回覆「今天也很高興見到你」，Qwen3-TTS 生成約 1.81 秒音訊。
- 瀏覽器收到兩段 `video/mp4`：26 幀／渲染 0.769 秒、21 幀／渲染 0.638 秒。影片元素 `readyState=4`、720×1080、未靜音且含 1 條音訊軌；瀏覽器 E2E 無 page errors，兩段請求均 HTTP 200 且有非空內容。
- 直接 `/lipsync` 輸出經 ffprobe 檢查為 720×1080 H.264 與 24 kHz mono AAC，影片 1.48 秒、音訊 1.50 秒。測試只涵蓋短句／單輪桌面瀏覽器，尚未驗證手機 autoplay、長對話、打斷／切換角色、多輪或穩態資源使用。
- Wav2Lip 口型推論的中間影格採 quality-95 JPEG 暫存；idle 影格讀取也改用 JPEG（`ffmpeg -q:v 2`），減少每個新角色首次解碼的冷延遲；最終仍由 ffmpeg 編碼 H.264/AAC MP4。Wav2Lip 權重僅限個人／研究／非商業用途，商用需另取得授權。
- 2026-12-08 更新：新增三個可在 WebUI 人像列切換的虛構男性角色「子安、柏翰、承遠」，各有 1024×1536 正面人像；三者使用本機 Qwen3-TTS 男聲參考 `TTS/ref_audio.wav`，並附逐字稿 sidecar。三個獨立桌面瀏覽器回合都完成文字→模型回覆→語音→Wav2Lip 影片；首段文字約 0.36–0.42 秒、首段語音／影片約 4.83–6.19 秒，無頁面錯誤，影片含 AAC 音軌並可播放。三段角色影片合併檔長 7.44 秒、720×1080 H.264/AAC。仍未達 1.5 秒首音目標；手機端、長對話及打斷未測。後端口型測試 13 項通過，WebUI Node 測試 56 項通過；`ty` 對 adapter/tests 通過，`service.py` 仍有既有 FastAPI `on_event` deprecation 診斷。

## 2026-12-06：文字串流與人像反應

文字回退使用同源 `/api/text-reply-stream`：要求模型在回答開頭輸出四種白名單之一的表情標籤，並可在句子邊界切換；增量解析器將控制標籤排除於顯示及 TTS 文字。這是提示要求，模型仍可能不遵守；缺少或無效標籤不保證有表情事件。文字即時更新，句末或長度達上限時送 Edge TTS（`zh-TW-HsiaoChenNeural`），每段 MP3 完整取得後由同一音訊元素依序播放。TTS 期間暫停讀取後續模型資料，並非音訊位元組串流。停止或切換角色會中止請求、清空佇列及停止音訊。

程式以 Web Audio `MediaElementAudioSourceNode → AnalyserNode → destination` 讀取播放音訊的時域樣本，計算 RMS 映射到嘴部開合；暫停、緩衝、結束、停止、取消或分析不可用時回復中性閉嘴。同一音訊元素只建立一次來源節點。單元測試已用 analyser 樣本驗證 RMS 計算，但本次實際 Edge-TTS 播放的瀏覽器探針只讀到 1 個全零樣本，嘴部開合值沒有升高，故實際播放時的音量驅動尚未驗收。每張照片以各自座標顯示本機 SVG 眉、眼、嘴圖層，happy、sad、surprised 使用不同線條與形狀；點按臉部／身體有亮度和邊框反饋，拖曳會移動人像與圖層，釋放、取消或停止時重設。表情事件在接收時套用，未與排隊音訊逐句對齊。

這是畫在原照片上的風格化線條和開口，不會重繪、遮蓋或自然變形原本的眼、眉、嘴；本次瀏覽器預覽可見線條與原生五官重疊，效果偏示意，不能當成自然表情。位置依現有三張照片手動校準，換照片需重新調整。音量開合不是音素同步、臉部追蹤或真實 Live2D rig/model；專案內未發現 `.model3.json` 或 `.moc3`。本次已在瀏覽器驗證表情狀態切換及臉部點按後重設；拖曳邏輯由單元測試覆蓋，但未做真實滑鼠／觸控拖曳驗收。手機、其他視窗尺寸、實際 RMS 音訊分析與 idle／speech 影片疊合仍需驗證。

本次在 loopback WebUI 以文字框實際呼叫設定中的 DeepSeek，收到非空繁體中文，並觀察到 `happy` 表情事件與 Edge-TTS 音訊事件；控制標籤沒有出現在對話文字。瀏覽器音訊元素觸發 `playing`，臉部點按事件進入 `face` hit zone 並於放開後重設。一次串流追蹤顯示首個音訊事件約在首個模型標籤後 1.7 秒；另一次完整請求約 58 秒，時間波動明顯，且並未從送出按鈕精確量到首段出聲，所以 1.5 秒目標尚未驗收。實際 Web Audio 探針只取得單一全零 RMS 樣本，沒有證明嘴部跟隨真實語音開合。SVG 表情在瀏覽器中可見但偏示意，不自然；拖曳僅有單元測試結果，未實際拖動驗收。

2026-12-06 更新：已驗證無 GPU 文字回退的 Browser 流程：選擇小夜、取得非空 LLM 回覆、Edge TTS 播放並在播放期間停止。延遲曾達 62.5 秒；麥克風／STT、MuseTalk/GPU 與正式嘴型同步尚未完成。詳見[進度計畫](plan.md)及[互動驗收紀錄](avatarInteraction.md)。

本文件說明 CyborAssistant 目前的數位人流程，並整理以 JSON／MCP 控制角色的建議。文中的「目前實作」依專案程式碼；「建議設計」尚未代表已完成或部署。

## 目前實作

```text
瀏覽器收到的 TTS 音訊片段
  → 同源前端代理：POST /api/avatar/lipsync
  → 數位人服務：POST /lipsync?character=...&start_frame=...
  → 已設定的口型引擎產生短 H.264/AAC MP4（MuseTalk 為預設；Wav2Lip 為明確 opt-in）
  → 前端依序播放口型影片與其音訊，並疊在角色待機影片上

待機：角色圖片 → LivePortrait（若設定完成）或 ffmpeg 呼吸循環 → 靜音待機影片
```

前端會依序送出片段，帶上 `character` 與 `start_frame`，利用回應中的下一個影格位置銜接。口型服務失效時，前端保留音訊播放，不會因口型影片失敗而整段無聲。

| 介面 | 用途 |
|---|---|
| `GET /api/avatar/health` | 前端經同源代理檢查數位人服務狀態 |
| `GET /api/avatar/idle/{character}` | 取得角色待機影片 |
| `POST /api/avatar/lipsync?character={id}&start_frame={n}` | 傳送 WAV 音訊，回傳口型 MP4 |
| `POST /warmup?character={id}`（數位人服務） | 預先準備角色待機畫面與口型模型 |

數位人服務的 `/lipsync` 接受 PCM WAV request body，輸出 `video/mp4`，並以 `X-Avatar-Render-Seconds`、`X-Avatar-Start-Frame`、`X-Avatar-Next-Frame`、`X-Avatar-Frame-Count` 回報渲染資訊。前端應使用 WebUI 的同源 `/api/avatar/*` 代理，不直接暴露數位人服務位址。

主要程式：

- [Avatar FastAPI 服務](../../app/backend/icon/service.py)
- [外部口型模組路徑解析](../../app/backend/icon/lipsyncPath.py)
- [WebUI 口型排程與播放](../../app/webUI/icon/src/features/avatar/avatar.js)
- [WebUI 同源代理](../../app/backend/icon/webServer/app.py)

目前口型端點接收的是角色、音訊和影格位置，沒有 LLM 情緒或 MCP 參數；目前也沒有找到專案內已實作的 avatar MCP server。LivePortrait 在此流程用於可選的待機眼睛動作，不是語音口型引擎。

### 無 GPU 文字回退（歷史紀錄，現況見上節）

即時 Avatar URL 未設定但後端 LLM 與 Edge TTS 可用時，WebUI 文字輸入走同源 `POST /api/text-reply`，傳送文字與所選角色 ID。後端從 `characters.json` 取角色人設，使用伺服器端 LLM 設定呼叫 Chat Completions（停用 thinking），再以 `zh-TW-HsiaoChenNeural` 產生音訊；API key 不送到瀏覽器。前端收到完整文字及 Base64 音訊後才開始播放，所以不是串流語音。停止會中止瀏覽器請求、暫停並清除音訊來源、忽略遲到回覆；切換角色也會停止舊工作。

Browser 已以小夜角色驗證非空文字回覆、真實 Edge TTS 音訊播放事件及播放期間停止。Browser 請求曾為 2.9–62.5 秒，同機直接呼叫 endpoint 為 1.37 秒；差異原因尚未隔離。角色卡的播放提示只是近似狀態（發光邊框），不會移動嘴部，也不代表逐音素同步；此路徑只支援打字互動，未驗收麥克風／STT、MuseTalk/GPU 或角色專屬聲線。

## 無 GPU 嘴型動畫：回退方向

目標是讓 LLM 負責回覆文字及可選的表情、動作，語音系統負責產生音訊及發音時間，前端以**實際音訊播放位置**查詢嘴型並顯示對應素材。LLM 不負責猜測發音時間。這是以既有圖片製作動畫，不能用它驗證 MuseTalk 的真人照片生成品質。

```text
LLM 文字／情緒／動作 → TTS 音訊 → 發音時間 → 嘴型時間表
                                             ↓
                         音訊播放時間 → 角色嘴型圖層
```

第一階段先使用固定測試音訊與人工時間表，不依賴 GPU、線上 LLM 或發音對齊服務。嘴型暫定為 `closed`、`small`、`open`、`round`；每個角色需要對齊的人像及嘴型素材。正式發音對應表須依語言及實測調整，不能假設每個音素都有唯一可見嘴型。

時間表使用相對於**單一音訊片段**的秒數，區間左閉右開，排序且不得重疊；空隙和播放結束時顯示 `closed`：

```json
[
  {"start": 0.10, "end": 0.30, "shape": "small"},
  {"start": 0.30, "end": 0.55, "shape": "open"}
]
```

目前有獨立的[示意預覽](../../app/webUI/icon/public/dev/visemePreview.html)：使用固定合成音訊、人工時間表及示意臉，依 audio 播放時間顯示嘴型；暫停、結束、中斷與切換示意角色時會閉嘴。可在允許本機 TCP 的環境執行 `cd webUI && python3 -m http.server`，再開啟 `/public/dev/visemePreview.html`。控制器已經過 mock 單元測試與瀏覽器播放和 DOM 狀態檢查；尚未接入正式播放器，現有角色也沒有嘴型圖層。接下來需完成：

1. 用測試素材建立圖層與預覽，驗證位置、縮放與圖片切換；暫無角色素材時先用明確標示的示意素材。
2. 將時間表與播放中的片段綁定，處理佇列、暫停、結束、打斷及角色切換；使用播放時鐘而非收到資料的時間。
3. 確認現用 TTS 是否提供中文發音與時間資訊；若沒有，評估 CPU 對齊工具的中文支援、延遲與授權。音量驅動只能作為簡易替代，不能當成音素對齊。
4. 驗證 LLM 結構化輸出的 schema 與白名單後再接入表情／動作；無此資料時使用中性狀態。

### 目前阻礙與需要的權限

截至 2026-12-06，依現有程式與本工作階段檢查：

| 項目 | 狀態與下一步 | 需要的條件或權限 |
|---|---|---|
| 無 GPU 原型 | 獨立示意預覽已接入固定音訊與人工時間表，並完成瀏覽器播放狀態檢查；仍缺少正式角色嘴型圖層及播放器整合。 | 現有工作區寫入權限足夠；不需要 GPU 或 TCP 才能開發及執行不使用 socket 的測試。 |
| 中文發音時間 | 尚未確認現有 TTS 能否提供可用的中文發音時間；人工時間表只能驗證播放機制。 | 需要可用的 TTS 時間資料或經驗證的 CPU 對齊工具與測試音訊；這是技術及素材需求，不一定是權限問題。 |
| 本機整合測試 | IPv4 loopback TCP 已驗證可用；agent-browser MCP 已能連線並測試示意預覽，先前失敗原因未確定。 | 測試服務及瀏覽器需可互相連線；不需要對外開放埠。 |
| 實際 MuseTalk 驗收 | 此列為 2026-12-06 歷史狀態；目前 RTX 4090 與缺項見上方狀態。 | 仍需備妥相容環境、模型與口型模組並實測。 |
| 真實語音與瀏覽器驗收 | 尚未完成端到端的收音與播放測試。 | 真實收音時需要瀏覽器的麥克風權限；使用外部模型服務或公開部署時，另行確認服務存取權與部署授權。 |

可在預期允許本機 TCP 的環境先執行下列檢查；通過只代表可建立並綁定本機 socket，不代表完整整合測試已通過：

```bash
python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print("loopback bind OK", s.getsockname()); s.close()'
```

通過後，依[開發進度計畫的測試指令](plan.md#本機-tcp-測試紀錄)執行即時連線測試；其他測試仍可能受瀏覽器執行環境、缺少測試伺服器或依賴影響。

## JSON 與 MCP：建議分工

MCP 可以讓支援工具呼叫的 Agent 以工具方式操作角色，但它不是口型渲染器，也不適合每個音素或影格呼叫一次。建議由模型輸出受 schema 約束的語意資料，再由應用程式負責 TTS、口型生成和同步播放：

```json
{
  "text": "你好，今天想聊些什麼？",
  "avatar": {
    "character": "xiaoqing",
    "emotion": "happy",
    "gesture": "nod"
  }
}
```

處理原則：

1. `text` 交給 TTS 產生音訊。
2. `emotion`、`gesture` 僅使用後端白名單；由前端切換表情圖層／預製動作或後續表情引擎處理。
3. 嘴形時間由音訊對齊或口型引擎取得，不要要求 LLM 猜每個 viseme 的時間點。
4. 前端用同一個 response/session ID 對齊語音與影片片段；新的回覆或中斷時取消舊工作。

若需要讓外部 Agent 控制已登入的 CyborAssistant，可另設 MCP 工具，例如：

- `avatar_speak(text, character, emotion)`：提交一段發話工作，回傳工作／session ID。
- `avatar_set_expression(emotion)`：切換允許的表情狀態。
- `avatar_stop(session_id)`：取消指定中的發話。

MCP server 應呼叫受認證的應用後端，不應讓瀏覽器或外部 Agent 直接連到 CUDA 服務。若只有 CyborAssistant 自己的 LLM 和 WebUI，直接在語音管線傳遞結構化 JSON 或呼叫內部 API 會更簡單；只有需要跨 Agent 暴露工具時才增加 MCP。MCP 的工具呼叫與音訊串流是不同層次，逐音素／逐影格事件應透過應用程式的 WebSocket／WebRTC 或內部佇列傳遞。

## 可參考的開源方案

| 專案 | 可用方向 | 限制／注意 |
|---|---|---|
| [Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync) | 從已生成的音訊辨識 2D 嘴形，輸出含時間的 JSON cue；可由瀏覽器排程切換嘴形素材。MIT 授權。 | 適合 2D／sprite 頭像；不會把真人照片直接合成逼真說話影片，通常要先取得音訊再分析。 |
| [MuseTalk](https://github.com/TMElyralab/MuseTalk) | 以音訊驅動人臉口型；與本專案現有 CUDA 口型服務的方向相符。 | 推論需要相容的 GPU 執行環境；官方標示的即時效能以 NVIDIA GPU 為基準。程式、權重、資料集及第三方元件要分別核對授權。 |
| [LiveTalking](https://github.com/lipku/LiveTalking) | Cybor 採用其 WebRTC 服務與 Wav2Lip256 後端；本地橋接只處理 signaling／音訊上傳，不呼叫 LiveTalking 內建 LLM/TTS API。 | Apache-2.0 僅涵蓋 LiveTalking 程式碼，不涵蓋第三方模型權重。服務會綁定網路介面，應限制可連線範圍；host-only ICE 需瀏覽器與服務可直接互通。 |
| [Wav2Lip](https://github.com/Rudrabha/Wav2Lip) | 以音訊驅動嘴部動畫；Cybor 使用 LiveTalking 的 Wav2Lip256 路徑。 | 上游開源模型僅限個人／研究／非商業用途；商用需另取得許可，且不得散布權重。 |
| [LivePortrait](https://github.com/KwaiVGI/LivePortrait) | 由驅動影片轉移頭部／臉部動作，可研究待機動作或表情動畫。 | 不是音訊口型同步的替代品。其程式碼為 MIT，但官方指出 InsightFace 模型有非商業研究限制，商用需替換相應偵測模型。 |

CyborAssistant 已接入 LiveTalking/Wav2Lip256 的本地橋接程式，並取得官方 README 所連的權重與範例形象；權重已記錄 SHA-256，且以 PyTorch `weights_only=True` 在 CPU 安全載入檢查（380 個 state_dict 張量）。2026-12-08 已在 RTX 4090 實際執行 Wav2Lip 推論，並完成短句文字→本地 LLM→Qwen3-TTS→Wav2Lip MP4→桌面瀏覽器播放的端到端驗收；MuseTalk 仍是預設引擎。此單輪驗收不代表長對話、手機或正式部署已驗證。Wav2Lip 開源權重只限個人／研究／非商業用途；部署前仍須核對當下的上游 LICENSE、模型卡、資料集條款及依賴授權。

## CPU／輕量即時人像的開發路線

1. **先驗證逐句文字互動**：以文字框呼叫伺服器端 DeepSeek API；LLM 每完成一句即送 Edge TTS 並排入播放，後續句子應可在前段播放時繼續生成／合成。從送出訊息至首段可聽語音目標 ≤1.5 秒，需用真實瀏覽器端到端量測，不能用 mock 或模型首 token 時間代替。
2. **在本地呈現角色素材**：沿用三個角色模板，以 2D／Live2D 角色資產承擔表情和動作，使用播放中的音訊時鐘同步嘴型；眨眼、呼吸等候機動畫可預先製作。不為每個影格呼叫 LLM，也不以即時生成整段人物影片作為核心。
3. **分級驗證嘴型**：先用固定音訊與人工 cue 驗證播放、暫停、中斷及角色切換，再接入可取得的 TTS 發音時間資料或 CPU 對齊方法。RMS 音量驅動只能標示為近似開合，不等於音素／viseme 同步。
4. **完成語音及互動驗收**：以實際設定的雲端 API、Edge TTS 和非敏感測試文字／音訊檢查模型回覆、VAD／STT、TTS 播放、表情、嘴型、點擊／拖曳和停止；mock／單元測試只證明相應程式邏輯，不能替代瀏覽器實測。

DeepSeek API 可將 LLM 移至雲端，以保留本機 GPU 資源供口型使用；API key 僅由伺服器端秘密設定讀取。Live2D 角色模型、素材授權與實際同步品質仍需另行確認；完成相關資產和瀏覽器測試前，不應把 SVG 示意原型描述成已完成的 Live2D 數位人。

## 安全與資料邊界

- MCP／API 只接受固定角色 ID、情緒枚舉、長度有限的文字及有大小限制的音訊；拒絕任意檔案路徑、任意模型名稱與外部 URL。
- 公開 WebUI 的登入與工作階段驗證必須在應用後端／代理端完成；不可把 GPU 服務埠直接公開給瀏覽器。
- API key、MCP token 與雲端 GPU 憑證只放伺服器端秘密設定，不回傳到前端，也不要寫進日誌。
- 上傳人物照片與語音到第三方 GPU 服務前，確認資料保存、刪除與用途條款；預設避免長期保存原始素材。
