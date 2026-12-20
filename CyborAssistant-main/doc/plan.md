# CyborAssistant 開發進度計畫

## 2026-12-06 持續驗證：Realtime 協定與實際 TTS 人像

- Codex 以 Agents SDK WebSocket 測試為回歸案例，補上 `conversation.item.truncate`／`conversation.item.retrieve`、Realtime 工具輸出項目完成事件及 function-call output 往返；後端 Realtime service/router 測試 `123 passed`。
- WebUI Python 全套 `19 passed`、`26 subtests passed`；文字回退／音訊／Avatar 選取 Node 測試 `24 passed`。全 Node suite `53 tests` 中 `51 passed`、`2 failed`，兩項失敗皆因 Playwright 指定 Chromium 未安裝；核心 WebSocket mock-pipeline 整合測試通過，不等同真實麥克風驗收。
- 真實瀏覽器口型故障已定位：`requestAnimationFrame`／`cancelAnimationFrame` 被當作 `PortraitReaction` 的方法呼叫，瀏覽器回 `TypeError: Illegal invocation`，只執行一次 RMS 取樣；加入 RED 測試（`null !== 7`）後改用 `globalThis` 呼叫。修復後實際瀏覽器可見嘴型開合：一輪 118 個播放樣本中 18 個非零、最大開合 `0.957`；另一輪 117 個樣本中 44 個非零、最大 `0.800`。
- 在隔離的 `127.0.0.1:18765` 新 WebUI 測試程序中，經 `script/load_env.sh` 使用既有 OpenAI-compatible 設定，實際取得 DeepSeek 繁中回覆並播放 Edge TTS；未讀出或輸出憑證。一次暖機短句從 API request 到 media `playing` 約 `1.143s`、首個非零嘴型樣本約 `1.398s`，單次符合 1.5 秒目標；第一個冷啟動測試約 `74.9s` 才完成，故不能宣稱穩定達標。此隔離程序不是現行 systemd 服務。
- 現行 `cybor-assistant-web` 仍在 `127.0.0.1:18766` 回應舊版 `/api/config`（`s2sUrl` 未設、`avatar=false`），`cybor-assistant-backend`／`cybor-assistant-avatar` inactive。麥克風／STT 尚未驗收：新 WebUI 沒有 `SPEECH_TO_SPEECH_URL`；測試 Python 環境缺 `faster_whisper`、`ctranslate2`，預設 Whisper 模型快取路徑也不存在。要在不使用 GPU 的前提下繼續，需要同意安裝 CPU STT 依賴與模型，或提供可用的現成語音後端；不把 API key 貼進聊天。
- 完整後端 pytest 尚未收集成功（缺 `nltk`、`rich`、`torch`，未為此安裝大型依賴）。對 Realtime 變更檔執行 `ty check` 得 12 項型別診斷，靜態檢查未通過。

## 2026-12-06 WebUI DeepSeek 設定橋接

- 已實作：文字回覆與串流路徑在 `S2S_LLM_PROVIDER=deepseek` 時使用 `DEEPSEEK_API_KEY`、可選的 `DEEPSEEK_MODEL`（預設 `deepseek-flash`）及 DeepSeek API 位址；未設定 provider 或使用 `local`／`lmstudio` 時保留既有通用 LLM 設定。不支援的 provider 或缺少必要 key 時不就緒。
- 離線單元／mock：先新增測試並觀察失敗（5 failed、2 passed，含子測試），實作後 `pytest -q tests/test_deepseek_text_config.py tests/test_text_fallback.py` 為 11 passed、4 subtests passed；不含 avatar 圖片測試的 WebUI Python suite 為 18 passed、26 subtests passed。完整 suite 在 avatar 圖片測試停滯而中斷；單獨執行該測試 20 秒逾時（exit 124），原因未確認，完整 suite 未通過。`ty check --python /home/asu/codex/.cybor-test-314 server.py tests/test_deepseek_text_config.py` 回報既有 3 項 realtime／proxy 型別錯誤及 1 項 deprecation warning。
- 真實驗收未完成：本環境沒有已設定的 DeepSeek key，本輪未呼叫真實 API；瀏覽器、音訊／延遲及麥克風／STT 尚未以此變更完成實測。歷史紀錄不代表本輪驗收，也不能宣稱完整功能已驗收。

## 2026-12-06 本輪串流同步與驗收阻礙

- 已以失敗測試重現 TTS 阻塞後續模型輸出與排隊表情錯位；文字讀取與逐句合成改為並行，音訊事件帶句段序號及白名單表情，前端在該段 `playing` 時套用，停止清空佇列並重設表情。此為離線測試，並非真實服務驗收。現有照片、RMS 原型、點拖與 CSS 待機動畫仍需真實瀏覽器驗證；沒有 Live2D 模型。
- 本輪本機 TCP socket 建立回報 `PermissionError: Operation not permitted`，WebUI 只能初始化而無法綁定 127.0.0.1；agent-browser CLI 的 session lock 位置為唯讀，獨立瀏覽器開啟本機服務回報 `ERR_CONNECTION_REFUSED`。因此未能重測真實 DeepSeek、Edge TTS、首段可聽延遲或麥克風 VAD／STT，不能以歷史驗證或 mock 代替。需在允許本機 TCP 與外部 API、具瀏覽器音訊及麥克風的環境重新執行完整驗收。
- `node --test tests/*.test.mjs`：13 個測試檔中 11 通過、2 失敗（WebRTC／WebSocket 整合）；後端完整 `timeout 45s ... pytest -q tests` 逾時，WebUI 完整 Python 測試中斷，不能視為通過。`ty check --python /home/asu/codex/.cybor-test-314 expression_stream.py` 與 `git diff --check` 通過。此輪測試環境及結果不覆蓋下方歷史紀錄。
- WebUI：`/home/asu/codex/.cybor-test-314/bin/python -m pytest -q tests/test_expression_stream.py tests/test_text_fallback.py tests/test_public_summary_config.py`：15 passed、22 subtests passed；`node --test tests/text-fallback.test.mjs` 通過。後端 Edge／DeepSeek 離線測試本輪 `timeout 30s` 逾時，未取得結果。

## 需求基準（2026-12-08 更新）

- 目標沿用現有三個人物模板，使用 RTX 4090 上的 MuseTalk 真實重繪嘴部並同步播放語音；LLM 可遠端、CPU 或使用較小模型，優先保留口型所需顯存。
- 模型回覆逐句輸出，每完成一句即送 Edge TTS，音訊可逐句排隊播放，不應等待整段回答與所有音訊都完成後才開始說話。首段語音目標是從送出訊息起 1.5 秒內，必須以瀏覽器實測量測。
- CPU／Web Audio RMS 嘴型僅為回退，不能代替 MuseTalk 驗收；表情由受限情緒標籤切換；語音輸入目標包含麥克風 VAD／STT，並支援角色點擊／拖曳互動。待機眨眼、呼吸等動作可預先製作，不要求 LLM 即時生成影像。
- 驗收必須區分已實作、單元／mock 驗證與真實瀏覽器／服務驗證。現有文字回覆、Edge TTS 播放與 SVG 互動原型不等同完整目標；未驗證的功能不得標成完成。

## 2026-12-06 人像反應與實際 API 驗證

- 音訊元素串接 Web Audio analyser，以時域樣本 RMS 驅動照片嘴部 SVG；暫停、結束、停止、取消及分析不可用時閉嘴並回中性。三張照片分別校準 SVG 眉、眼、嘴，白名單表情改變線條；臉部／身體點按及 pointer capture 拖曳提供反饋，釋放、取消及停止時重設。
- 串流提示要求回答開頭輸出白名單表情，允許句界變化；模型仍可能不遵守。ASGI mock endpoint 測試涵蓋表情／文字／音訊順序、TTS 與上游錯誤；前端測試涵蓋 RMS、媒體節點重用、佇列順序及取消。表情事件仍按接收時間生效，未與排隊語音逐句對齊。
- WebUI Python：`pytest -q tests/test_expression_stream.py tests/test_text_fallback.py tests/test_public_summary_config.py`：13 passed、22 subtests passed；Node 八個 avatar／播放／串流相關測試檔全通過；RMS 與互動模組 5 項測試通過。`ty check --python /home/asu/codex/.cybor-test-314 expression_stream.py` 通過；加入 `server.py` 回報既有三項 realtime／proxy 型別錯誤及一項 deprecation warning。
- 以本機瀏覽器文字框實際呼叫設定中的 DeepSeek，取得非空繁體中文；至少一次收到 `happy` 表情事件，控制標籤未進入對話文字；Edge-TTS 音訊事件到達且瀏覽器音訊元素觸發 `playing`。一次追蹤顯示首個音訊事件約在首個模型標籤後 1.7 秒，另一次完整請求約 58 秒；這不是從送出訊息到首段可聽語音的端到端量測，不能宣稱達到 1.5 秒目標。
- 目前文字串流在句界或長度門檻產生 TTS，但 TTS 等待期間會暫停讀取後續模型資料，尚未做到 LLM 與逐句 TTS 的順暢流水線。
- 修正前的瀏覽器 Web Audio 探針只讀到 1 個全零 RMS 樣本，未觀察到嘴部開合；追查發現預設動畫排程器以錯誤的 `this` 呼叫瀏覽器 API，已在本輪修正並以真實播放再驗證。SVG 表情仍屬示意，專案沒有 Live2D model bundle，不能視為完整自然人像表情。
- 後端 Edge TTS／DeepSeek 設定離線測試 11 passed；額外 Node adapter／摘要測試 3 個檔案通過。`tests/test_avatar_assets.py`：1 passed。完整 WebUI Node suite：51 tests 中 48 passed、3 failed；兩項缺少 Playwright Chromium，另一項既有測試的模擬後端不支援 `conversation.item.truncate`。下方首版串流紀錄為歷史。

## 2026-12-06 首版離線文字串流切片（歷史）

- 新增同源串流文字路徑：增量解析四種白名單表情，文字與表情分離，句子分段使用 Edge TTS，前端單一音訊元素依序播放；保留舊 API。模型串流與 TTS 均使用 mock，未進行外部 API 請求。停止、舊回覆丟棄及音訊排隊有單元測試。
- `proj` 找不到 `.model3.json`／`.moc3`；沒有 Live2D 模型或整合。現有角色圖配示意嘴部標記，依音訊播放時鐘動作，暫停／結束／停止回復中性閉嘴；顏色反映表情事件，按住圖片顯示亮度反饋。非音素同步、非音量驅動，未實作拖曳；表情與排隊片段未精確對齊。
- WebUI：`/home/asu/codex/.cybor-test-314/bin/python -m pytest -q tests/test_expression_stream.py tests/test_text_fallback.py tests/test_public_summary_config.py`：11 passed、22 subtests passed；`node --test tests/text-fallback.test.mjs tests/portrait-reaction.test.mjs tests/avatar.test.mjs tests/audio-playback.test.mjs tests/audio-chunking.test.mjs tests/chat-response.test.mjs tests/viseme-preview.test.mjs tests/viseme-timeline.test.mjs`：8 test files passed。`ty check --python /home/asu/codex/.cybor-test-314 expression_stream.py` 通過；加入 `server.py` 仍有既有三項 realtime/proxy 型別錯誤及 deprecation warning。
- 真實 DeepSeek／Edge 播放、瀏覽器互動、延遲目標和實際點擊／拖曳自然度尚未由本次自動測試驗證；無憑證與無網路下不可推論其結果。下方先前實測與舊完整回傳描述保留作歷史。
- `timeout 8s /home/asu/codex/.cybor-test-314/bin/python -m pytest -q tests/test_avatar_assets.py` 逾時（exit 124），未完成；原因尚未釐清。JavaScript 三個變更模組的 `node --check` 通過，專案 `package.json` 沒有 build script。
- 後端 `cd proj/backend/s2s && /home/asu/codex/.cybor-test-314/bin/python -m pytest -q tests/test_edge_tts_handler.py tests/test_deepseek_provider_config.py`：11 passed，均為離線測試。

## 2026-12-06 本次環境檢查

- `cd proj/backend/s2s && /home/asu/codex/.cybor-test-314/bin/python -m pytest -q tests/test_edge_tts_handler.py tests/test_deepseek_provider_config.py tests/openai_realtime/test_realtime_service.py`：104 passed。`ty check --python /home/asu/codex/.cybor-test-314 TTS/edge_tts_handler.py`：通過。
- `cd proj/webUI && node --test tests/*.test.mjs`：35 passed、3 failed，預設測試 Python 路徑不存在。設定 `S2S_PYTHON=/home/asu/codex/.cybor-test-314/bin/python` 重跑三項後，仍因缺少 Playwright 瀏覽器及本機測試請求回傳 502 而失敗。
- 使用既有環境設定及短文字「你好」實測：Edge TTS `zh-TW-HsiaoChenNeural` 取得 11232 bytes 音訊；DeepSeek HTTP 200，但回覆內容為空，未驗證成功對話。沒有輸出憑證。
- 127.0.0.1 靜態預覽伺服器已啟動，但 agent-browser MCP 開啟時連線遭拒；CLI 的 session lock 位於唯讀檔案系統，無法啟動。未驗證瀏覽器播放、停止或麥克風。未測 GPU MuseTalk。

最後整理：2026-12-06。這份文件是開發追蹤入口；狀態以可重現的測試或實測結果為準，不代表目前線上服務的狀態。

狀態：`[ ]` 待處理、`[~]` 進行中或待驗證、`[x]` 已完成。完成項目請記錄日期、驗證方式和結果；遇到阻礙請記錄原因與下一步。歷史實測請參考 [技術文件](README.md)。

## 目前基線

- `[~]` 專案目錄正進行調整：語音後端位於 `proj/backend/s2s/`、數位人服務位於 `proj/backend/`、網頁位於 `proj/webUI/`。搬移已包含於 `12ce88a`；本輪核對及限制見下方 P0 紀錄。
- `[~]` 已有語音、網頁代理、角色與口型的程式及測試；目前環境下尚未重新驗證完整流程或線上部署狀態。
- `[~]` 歷史技術文件中的「下一步」、登入方式和部署資訊可能與現況不同，需核對後更新；不可把歷史紀錄當作目前實測結果。
- `[~]` 語音公開摘要查詢預設未啟用；既有後端保守回覆及其限制見[專案說明](../README.md)。
- `[~]` 目前目標路徑是 RTX 4090 上的 MuseTalk 口型重繪及同步播放；CPU／RMS 為回退。實際 GPU 狀態、缺項及驗收條件見 [Avatar 設計](avatar.md#目前-gpu-口型狀態與驗收2026-12-08)。

## 2026-12-06 文字回退與 Browser 驗收

- WebUI 無即時 Avatar URL 時，文字輸入可走同源 `/api/text-reply`：傳送所選角色 ID，由後端套用 `characters.json` 人設、呼叫已設定的線上 LLM（停用 thinking）及 Edge TTS `zh-TW-HsiaoChenNeural`。API key 僅留在伺服器端；聲線仍非角色專屬。
- Browser 在 `http://127.0.0.1:18765/` 選擇小夜、輸入文字；畫面收到非空繁體中文回覆「你好，我是小夜，今天過得如何？」。同源 API 回 HTTP 200；Browser 的真實音訊元素觸發 `playing`，測試在播放後約 300 ms 按停止，確認音訊 `paused=true`、`src` 已清除、停止鈕隱藏、輸入狀態復原，且 Browser console 無錯誤。測試使用瀏覽器內監測包裝器自動按停止，不是 mock 回覆或 mock 音訊。
- 本次修正兩個實測問題：瀏覽器 `fetch` 以物件方法呼叫時綁錯 `this`，導致請求未送出；DeepSeek thinking 在較長提示下耗盡 token 上限而產生空文字。已分別改為以 `globalThis` receiver 呼叫及明確停用 thinking，並以回歸測試驗證。
- Browser 的 `/api/text-reply` 資源時間曾量得 2.9 秒、39.8 秒及 62.5 秒；另以同機測試 Python 直接呼叫同一 WebUI endpoint 得 HTTP 200、1.37 秒。Browser 與同機結果差異大，原因尚未隔離，不能宣稱 Browser 端穩定即時。文字與 MP3 先完整回傳後才播放，並非串流輸出。
- 新增回歸測試：前端 default `fetch` 的 global receiver、停止／丟棄遲到回覆、所選角色 ID 傳遞；後端角色人設與 DeepSeek thinking 設定。`pytest -q tests/test_text_fallback.py tests/test_public_summary_config.py tests/test_avatar_assets.py`：9 passed、22 subtests passed。`node --test tests/text-fallback.test.mjs tests/avatar.test.mjs`：12 passed。
- 完整 WebUI Node suite：43 項中 40 passed、3 failed；兩項缺少 Playwright Chromium，另一項既有 WebSocket 測試收到不支援的 `conversation.item.truncate`。`ty check server.py` 仍有 3 個 realtime/proxy 型別錯誤及 1 個既有 deprecation warning，錯誤位置不在新增文字回退程式。
- 本次已在隔離新 WebUI 實測打字 → DeepSeek → Edge TTS → Browser 播放及 RMS 嘴型開合；麥克風／STT、Live2D／逐音素嘴型、角色專屬聲線與穩定低延遲仍未驗收。

## 優先工作

### CPU／輕量人像回退：實作及 UI／UX 驗收

- 互動設計和逐項驗收方式見 [無 GPU 人像互動：設計與驗收](avatar-互動驗收.md)。
- `[~]` 舊 `/api/text-reply` 完整回傳文字與 MP3 後才播放；新 `/api/text-reply-stream` 已在隔離本機瀏覽器以 DeepSeek／Edge TTS 實測。暖機短句有一筆 request→`playing` 1.143 秒，但首個冷啟動約 74.9 秒，現行 systemd 仍服務舊版，不能稱穩定可用或已部署；Edge TTS 聲線非角色專屬。
- `[~]` 無 GPU 文字 LLM + Edge TTS 已完成 Browser 文字互動；麥克風 VAD／STT 尚未完成驗收。
- `[~]` 已顯示思考、播放、停止與失敗狀態；錯誤提示仍通用，需改善可診斷性與重試流程。
- `[~]` 已驗證角色人設傳遞、角色圖片、播放中停止及真實音訊 RMS 嘴型開合；表情視覺仍屬示意，沒有 Live2D 模型，點擊／拖曳尚未在這輪真實瀏覽器驗收。
- `[~]` 隔離本機新 WebUI 已驗證打字 → 非空 DeepSeek 回覆 → Edge TTS `playing` → RMS 嘴型開合；一次 request→`playing` 1.143 秒、首個非零嘴型約 1.398 秒，首次冷啟動約 74.9 秒。未驗收麥克風／STT；暖機單次結果不能代表穩定達到 1.5 秒。

### P0：確認基線與目錄重整

- [~] 已核對提交的搬移、資產與腳本並修正發現的舊路徑；依賴缺失使執行驗證尚未完成。
- [~] 已執行可用檢查並記錄結果；缺少依賴的測試與型別檢查待於備妥環境重跑。
- [x] 核對 [技術文件](README.md) 的目錄、登入與部署描述，修正路徑並標明歷史狀態（2026-12-08）。
- 驗收：新路徑可被啟動腳本與測試使用；未解決問題及驗證限制均有紀錄。

### P1：文字對話與人像反應

- [ ] 以文字輸入、已設定的雲端 DeepSeek API 與 Edge TTS 完成可重現的瀏覽器流程；LLM 持續產生後續句子時，已完成句子應立即送 TTS 並排入播放，不等待整段回答。由送出訊息到首段可聽語音目標 ≤1.5 秒，記錄各階段實測，不以單次結果宣稱穩定達標。
- [ ] 驗證角色切換、人設、表情事件、嘴型反應、點擊／拖曳回饋及中斷／停止；真實互動驗收與單元測試分開記錄。
- [ ] 確認實際播放音訊可驅動嘴型；若使用 RMS 等近似方式，明確標註為音量反應，不宣稱音素／viseme 同步。
- [ ] 麥克風／STT 是額外語音輸入路徑，另行驗收權限、辨識、重連及錯誤處理，不作為文字回退驗證的前置條件。
- 驗收：至少記錄一輪 DeepSeek → Edge TTS → 人像反應的實際瀏覽器測試，包含端到端延遲、停止行為及未覆蓋項目；此回退驗收不代表 GPU 目標完成。

### P1：角色動畫與播放同步

- [ ] 以本地角色素材／Live2D 方向完成輕量畫面反應；先驗證角色顯示、切換與音訊播放時鐘同步。
- [ ] 使用固定非敏感測試音訊驗證嘴型素材、播放／暫停／緩衝／結束／中斷及新回覆取消；mock 結果與真實音訊結果分開記錄。
- [ ] 評估 TTS 發音時間資料或 CPU 中文對齊方法；若只使用音量驅動，將其列為近似動畫而非準確嘴型。
- MuseTalk/CUDA 照片重繪是主要目標；依 [GPU 驗收條件](avatar.md#目前-gpu-口型狀態與驗收2026-12-08) 完成實際渲染、同步與資源量測。
- 驗收：瀏覽器實測角色、音訊與互動狀態一致；不能以 mock 或 Live2D 示意素材宣稱自然人像表情已完成。

### P2：部署與公開摘要

- [ ] 檢查登入、WebSocket 認證、同源代理、設定與服務啟動方式，並在適當的測試環境驗證；部署變更另行安排。
- [ ] 驗證公開摘要的有效期限、格式錯誤與無法取得等畫面；確認資料來源及限制與文件一致。
- [ ] 若要啟用語音摘要查詢，先確定可信資料來源、網路存取限制與發話前驗證流程，再設計及測試整合。
- 驗收：登入和代理的測試結果可重現；摘要不可用時行為清楚，啟用語音查詢前完成上述條件。

### 後續評估：角色控制介面

- [ ] 視需求定義角色、表情與動作的 JSON schema、狀態及取消語意，先用 mock 測試。
- [ ] 確有跨 Agent 控制需求時，再評估認證後端與 MCP 工具；目前屬設計提案，尚非既有功能。

## 進度紀錄

| 日期 | 項目 | 狀態與證據 | 下一步 |
|---|---|---|---|
| 2026-12-08 | P0 目錄重整 | `bash -n script/*.sh`、`git diff --check` 通過；安裝 WebUI 的鎖定依賴後，`cd proj/webUI && node --test tests/*.test.mjs` 共 53 項，50 項通過、3 項失敗：WebRTC／WebSocket 測試需要 `/home/sev/dev/cybor/proj/backend/s2s/.venv/bin/python` 啟動 `tests.openai_realtime.agents_sdk_server`，但該解譯器不存在。因未安裝 pytest，本輪沒有執行任何 Python 測試套件。`ty check proj/webUI/server.py` 8 項缺少依賴的 import 診斷；`ty check proj/backend/render_idle.py` 2 項缺少 `cv2`、`numpy` 的 import 診斷。檢查提交搬移：唯一刪除的追蹤檔為舊操作說明，已有 `doc/manual.md`；角色圖片及參考音檔有追蹤。 | 在具既有依賴的環境重跑失敗檢查；未啟動服務或驗證真實瀏覽器。 |
| 2026-12-06 | 建立計畫 | 依工作區及現有文件整理；未執行功能測試或部署驗證 | 從 P0 核對目錄重整與測試基線 |
| 2026-12-06 | P0 搬移與測試基線 | 對照 Git 受追蹤檔：後端 135 個檔案均在新位置；網頁三張角色圖移至 `proj/avatar/images/`，由 WebUI 掛載供應。`bash -n script/*.sh` 通過；修正即時通訊測試輔助程式的後端路徑 | 繼續核對啟動流程與文件，確認角色圖片的實際 HTTP 供應 |
| 2026-12-06 | 自動測試 | Node 的 adapter、audio-chunking、avatar、blockchain-conversation、blockchain-public-summary 五個測試檔通過；Python 以既有 Python 3.14 測試環境執行 tool_call、deepseek 設定、realtime runtime 設定共 88 項通過，WebUI 摘要設定 3 項及 22 個子測試通過 | 在專案 Python 3.12 環境重跑完整測試；上述結果不代表 GPU 或端到端驗證 |
| 2026-12-06 | 測試阻礙 | WebRTC／WebSocket 測試引用缺失的 `tests.openai_realtime.agents_sdk_server`；後端完整測試因環境缺少 nltk、rich、torch 而無法收集。另一組較廣的後端測試出現錯誤後停滯，已中斷，結果未完成。環境中沒有 `ty` | 補齊或重建測試伺服器、準備專案依賴及型別檢查工具後重跑；調查停滯測試 |
| 2026-12-06 | 環境條件 | 使用者確認目前沒有 GPU | 優先處理 CPU 可執行的測試、mock 與協定；GPU 實測延後 |
| 2026-12-06 | 即時連線測試 | `pytest -x -q tests/openai_realtime/test_openai_client.py` 的第一項在建立 TCP socket 時被目前沙箱拒絕（`PermissionError`），無法驗證連線 | 在允許本機 socket 的測試環境重跑；繼續使用不需 socket 的測試 |
| 2026-12-06 | 無 GPU 嘴型原型 | 新增嘴型時間表驗證與依播放時間查詢的獨立模組；尚未接入播放器或顯示 | 準備示意素材，實作預覽與播放同步，驗證中斷及切換 |

| 2026-12-06 | TCP 與嘴型示意預覽 | 當時建立 IPv4 TCP socket 遭 `PermissionError` 拒絕。新增獨立示意預覽與固定合成音訊；`node --test proj/webUI/tests/viseme-preview.test.mjs` 通過 | 進行瀏覽器實測；正式角色素材與播放器整合尚未完成 |
| 2026-12-06 | 本機 TCP 與 SDK 重新驗證 | 本次環境成功在 `127.0.0.1` 綁定、監聽、連線及傳送資料。移除本次測試程序的 HTTP、HTTPS、ALL、WS、WSS 代理環境變數後，`test_openai_client.py` 以 Python 3.14 測試環境執行，15 項通過 | 繼續驗證瀏覽器與其他即時通訊測試；本結果不代表 GPU 或完整語音流程通過 |
| 2026-12-06 | Avatar 示意預覽 | 緩衝時閉嘴、恢復播放時按音訊時鐘更新；角色切換可見並重設播放。`cd proj/webUI && node --test tests/viseme-preview.test.mjs tests/viseme-timeline.test.mjs tests/avatar.test.mjs`：10 項通過。先前瀏覽器啟動或連線嘗試失敗，原因未確定 | 繼續正式播放器整合 |
| 2026-12-06 | Avatar 瀏覽器實測 | agent-browser MCP 開啟 `127.0.0.1:8000/viseme-preview.html`，2 秒音訊實際播放時，觀察到 small 0.10、open 0.41、round 0.81、small 1.21、closed 1.60 秒；暫停時閉嘴，角色切換時停止並重設。以程式觸發媒體播放並讀取 DOM，非聽覺或視覺品質驗收 | 測試正式播放器整合、素材和裝置相容性；不代表真實語音對齊或 GPU 驗收 |
| 2026-12-06 | 角色圖片路徑 | 修正靜態伺服器圖片 404：三張圖移至 `proj/webUI/assets/avatars/`，WebUI 與數位人服務共用。三張圖 HTTP 200 並經瀏覽器解碼；切換小夜時顯示對應圖片。Node avatar 測試 7 項及 FastAPI 圖片測試通過 | 如有執行中的舊版 Web 或數位人服務，重新啟動以載入新路徑 |
| 2026-12-06 | 無 GPU 即時互動準備 | 完成 UI／UX 與驗收規格；既有 avatar、嘴型預覽及時間表測試共 10 項通過。LLM 設定變數已存在，但使用既有 Python 測試環境呼叫時因 SOCKS 支援套件缺失發生 `ImportError`；未獲得模型回覆。測試環境缺少 Edge TTS、音訊解碼器及 STT 依賴 | 安裝依賴並實測 LLM、Edge TTS、STT 和完整瀏覽器互動；目前不能視為完成 |
| 2026-12-06 | 依賴安裝阻礙 | 建立隔離 Python 3.14 環境後執行 `pip install edge-tts imageio-ffmpeg`，執行環境回報 `pypi.org` 不在網域允許清單；本機快取未找到相關套件。使用者已授權安裝 | 執行環境需提供允許的套件來源或預先安裝依賴；不可將 mock 測試當成真人語音互動驗證 |
| 2026-12-06 | 即時連線測試啟動器 | 修正啟動逾時計時器在成功後仍會終止伺服器，以及程序已退出時清理等待的問題；Git 歷史中未找到缺失的 `agents_sdk_server.py`。`node --check tests/helpers.mjs` 通過；avatar、viseme 和 adapter 測試共 16 項通過 | 補齊測試伺服器後，驗證 WebSocket 和 WebRTC 整體流程；上述測試未涵蓋啟動器與真實語音 |
| 2026-12-06 | 即時連線測試伺服器 | 新增僅綁本機的測試伺服器，使用實際 WebSocket 後端及模擬管線；後端新增 `realtime` 子協定協商與 `session.updated`。針對兩項行為的 pytest 2 項、Python SDK 測試 15 項與指定環境 `ty check` 通過 | Node WebSocket 整合測試到中斷時發現後端不支援 `conversation.item.truncate`；瀏覽器測試缺少 Playwright 指定的瀏覽器，WebRTC 伺服器及其測試依賴尚未實作。這些測試尚未通過，亦非真實語音驗證 |
| 2026-12-06 | 音訊中斷後恢復 | 修正工作處理器清空舊音訊後，立即到達的新片段可能因殘留淡出狀態停住；更新 worklet 快取版本。`cd proj/webUI && node --test tests/audio-playback.test.mjs tests/audio-chunking.test.mjs tests/avatar.test.mjs tests/agents-adapter.test.mjs tests/viseme-preview.test.mjs tests/viseme-timeline.test.mjs`：22 項通過 | 仍需瀏覽器及真實語音驗證；清除時立即靜音，可能有短暫聲音接縫 |
| 2026-12-06 | 文字對話顯示 | 回覆文字只出現在 `response.done` 時也會顯示；回覆失敗或未收到語音時提示使用者。`node --test tests/chat-response.test.mjs tests/agents-adapter.test.mjs tests/avatar.test.mjs tests/audio-playback.test.mjs`：17 項通過 | 未完成真實文字 → LLM → 語音 → 人像端到端測試；目前無 GPU、Edge TTS 與解碼依賴，本機瀏覽器 CLI 無法啟動，瀏覽器工具無法連接本次本機測試伺服器 |
| 2026-12-06 | Edge TTS 接入 | 新增 `--tts edge`，預設 `zh-TW-HsiaoChenNeural`；使用 PyAV 解碼為 16 kHz PCM，支援取消等待與丟棄未播放片段。測試環境安裝 edge-tts 7.4.2、av 19.0.2；`pytest -q tests/test_edge_tts_handler.py` 4 項及 `ty check --python /home/asu/codex/.cybor-test-314 TTS/edge_tts_handler.py` 通過 | 固定文字實際呼叫被執行環境的 `speech.platform.bing.com` 網域限制阻擋，尚未產生真實語音或端到端驗證；每個文字片段完整下載後解碼，非即時音訊串流。失敗目前僅有管線記錄與前端無語音提示 |
| 2026-12-06 | Edge TTS 佇列與協定 | TTS 佇列記錄取消代次，中斷後不再將已排入 TTS 的舊文字送往服務；以模擬 Edge 回應及本機產生的 MP3 驗證解碼和 realtime 24 kHz 輸出。`pytest -q tests/test_edge_tts_handler.py` 6 項通過；再次呼叫實際服務仍被網域限制擋下 | 仍需驗證上游 LLM 佇列的跨中斷行為及完整瀏覽器流程；真實 Edge 聲音尚未取得 |
| 2026-12-06 | 無 GPU 文字 Avatar Browser 驗收 | 小夜角色文字輸入取得非空 LLM 回覆，Edge TTS 音訊觸發播放；播放中停止後確認音訊暫停、來源清除、停止鈕隱藏及輸入狀態復原。詳見本節「文字回退與 Browser 驗收」 | 延遲曾達 62.5 秒；降低並穩定延遲，完成麥克風／STT 與正式嘴型同步後，才可視為完整 Avatar 驗收 |

### 本機 TCP 測試紀錄

`test_openai_client.py` 會在 `127.0.0.1` 的動態連接埠啟動測試伺服器，並由本機 SDK 連線。先前工作階段建立 socket 時遭拒絕，本次工作階段已成功。可先確認：

```bash
python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print("loopback bind OK", s.getsockname()); s.close()'
```

確認可用後，在具備專案測試依賴的環境執行：

```bash
cd /home/asu/dev/CyborAssistant/proj/backend/s2s
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
  -u WS_PROXY -u WSS_PROXY -u ws_proxy -u wss_proxy \
  /home/asu/codex/.cybor-test-314/bin/python -m pytest -x -q tests/openai_realtime/test_openai_client.py
```

上面的 Python 是這台機器目前可用的測試環境；換機時使用已安裝相應依賴的 Python。該測試通過不代表所有前端即時通訊測試也通過：後者仍缺少 `tests.openai_realtime.agents_sdk_server`。若環境限制無法變更，繼續以不需 TCP 的單元與 mock 測試開發，真實 SDK／WebSocket 連線留待允許 loopback 的環境驗證。

每次完成工作時，更新對應核取方塊並在表格補上具體測試指令、結果、相關提交或文件連結；未完成與受阻項目保留下一步。
