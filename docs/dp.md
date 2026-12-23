# Cloudflare Pages 與 Tunnel 部署評估

本文件以 [115NCHUAIOT/ai-fitness-coach](https://github.com/115NCHUAIOT/ai-fitness-coach.git) 為對象。範例網域均須換成自己的網域；部署前須將本文使用的設定與程式變更推送至要部署的分支。

## 評估結論

Cloudflare Pages 可從 GitHub 建置並發布靜態檔案，但目前不能直接執行本專案的 Python FastAPI、SQLite、AI 模型或語音服務。Deploy Hook 只會觸發 Pages 重新建置，**不會更新或重啟自架後端**。

建議先用 **Tunnel 發布整個現有應用**，維持前後端同源；Pages 則可先作靜態預覽。若要讓 Pages 成為正式的完整應用入口，還需要實作和測試同源反向代理、驗證與 WebSocket 等整合，不能只填入 Pages 建置設定。

| 項目 | 目前程式與部署影響 |
| --- | --- |
| 主入口 | `scripts/icon/runWeb.sh` 執行 `backend.main:app`，預設監聽 `127.0.0.1:8067`。它整合助理、地圖、飲食、營養與認證路由。 |
| 靜態資源 | 主畫面位於 `app/webUI/icon/public`，另需 `icon/src`、`dataWindow`、KaTeX 和 Agents SDK；地圖、飲食另有資源目錄。直接發布 `public` 會缺檔。 |
| API 與認證 | 前端使用同源 `/api/*`、`/auth/*`，另有 `/login`、`/logout` 及可能的 OAuth 路由。靜態 Pages 不會執行這些服務。 |
| 即時語音 | `/v1/realtime` 為 WebSocket；也可能由瀏覽器直接連到設定的 S2S 位址。外網必須使用可連線的 `wss://`，且代理須支援 WebSocket。WebRTC 的媒體路徑還需另行處理 NAT、ICE/TURN，Tunnel 的 HTTP 路由不代表媒體已可連通。 |
| 使用者資料 | 主應用的食物與營養依賴覆寫為 `local-profile`，並非多使用者資料隔離。不要以公開 SaaS 或多人隱私隔離服務部署目前版本。 |

## 方案一：用 Tunnel 發布現有完整應用

### 1. 準備主機與應用

準備持續開機的主機、可用的 Cloudflare 帳號、已加入 Cloudflare DNS 的網域，以及此儲存庫的 Git 存取權。依專案安裝流程執行 `install.py`，並安裝前端套件；如需 AI、語音或數位人，還須依各模組文件準備模型及服務。確認 Python 環境與 `scripts/icon/runWeb.sh` 預設的 `app/.venv` 相符，或設定 `WEB_PYTHON`。

```bash
git clone https://github.com/115NCHUAIOT/ai-fitness-coach.git
cd ai-fitness-coach
python3 install.py
npm ci --prefix app/webUI/icon
```

依 `config/config.yaml.example`、`config/.env.example` 與相關模組文件建立主機端私有設定；不要將私有設定、資料庫、API 金鑰或 Tunnel token 提交到 Git。認證與 Gmail 設定請參考 `config/config.yaml.example`；依實際功能設定 `config/whiteList.txt`。公開 HTTPS 入口假設是 `https://coach.example.com`，在主機設定：

```bash
export AUTH_PUBLIC_ORIGIN=https://coach.example.com
export AUTH_COOKIE_SECURE=true
export WEB_HOST=127.0.0.1
export WEB_PORT=8067
./scripts/icon/runWeb.sh
```

正式執行應將這些設定放在服務管理器的受保護環境檔，並設定固定、隨機的 `AUTH_SECRET`；`config/config.yaml` 也可設定對應欄位。`AUTH_PUBLIC_ORIGIN` 供 Origin 檢查使用，須與瀏覽器網址的 scheme、主機與連接埠一致。上述 `export` 只對目前 shell 有效。設定是否生效以實際載入的環境及 YAML 為準。

在主機另開終端機確認：

```bash
curl -fsS http://127.0.0.1:8067/healthz
```

應回傳 `{"ok":true}`。這只證明主應用有回應，並不證明模型、外部 API 或語音服務正常。實際上線應使用 systemd 等管理應用行程、開機啟動及重啟，並備份持久化的 SQLite 與所需資料。

### 2. 建立 Tunnel

1. 登入 Cloudflare Dashboard，進入 **Networking → Tunnels → Create Tunnel**，建立例如 `fitness-coach` 的 tunnel。
2. 選擇主機作業系統及架構，依畫面提供的命令安裝並執行 `cloudflared` connector。需要常駐時，依畫面或 [官方說明](https://developers.cloudflare.com/tunnel/get-started/)安裝系統服務；token 等同連線憑證，請妥善保管。
3. 確認 Tunnel 狀態為 Healthy。在該 Tunnel 的 **Routes → Add route → Published application** 設定 hostname `coach.example.com`，Service URL 設為 `http://localhost:8067`，儲存路由及 DNS 設定。
4. `localhost` 指的是 **cloudflared 所在的網路環境**；若它位於獨立容器或不同主機，應改成該環境實際能連到的內網位址。避免將源站綁定至公開介面；此例假設 connector 與應用在同一主機。
5. 使用 HTTPS 開啟 `https://coach.example.com/`，檢查 `https://coach.example.com/healthz`、登入、API、地圖、食物與語音。瀏覽器麥克風和定位需要安全環境；對外頁面應使用 HTTPS。

Tunnel 是對外發布，不自動提供使用者授權。建議在公開入口前設定 [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/)，限制測試者，並實際測試登入、API 與 WebSocket；Access 不能取代應用本身的授權和資料隔離。確認所有瀏覽器可直接連線的 S2S 或其他服務入口也受到適當保護。`AMY_PASS` 空白時助理舊版密碼保護關閉；即使設定該密碼，也不代表所有主應用 API 都有使用者隔離。

外網語音使用時，檢查 `/api/config` 回傳的連線位址及瀏覽器 Network：若瀏覽器直接使用 `SPEECH_TO_SPEECH_URL`，其值必須從瀏覽器所在網路可達，不能使用伺服器本機的 `localhost`。如另開 S2S Tunnel，需個別配置 hostname、存取控制及 `wss://` URL；核對 Origin、WebSocket 升級與實際語音傳輸。WebRTC 的 SDP、ICE 與媒體連線須另外端到端驗證。

## 方案二：Pages 靜態預覽與 Deploy Hook

以下會組合現有靜態檔供版面預覽，**尚未實作 API 代理，因此不是完整可用的正式部署**。Pages 及 Tunnel 的 hostname 是不同 origin；即使 Tunnel 已啟動，Pages 上的 `/api/*` 仍會請求 Pages 自己。Cloudflare Pages `_redirects` 的 200 rewrite 不支援代理至外部網域。

### 1. 連接 GitHub 並設定建置

1. 在 Cloudflare Dashboard 的 **Workers & Pages** 建立 **Pages** 專案，選擇 Git integration，授權並選取 `115NCHUAIOT/ai-fitness-coach`。確認 Cloudflare GitHub App 有此 repo 的讀取權。
2. 選實際的正式部署分支，例如團隊的 `main`；若使用 `dev` 先確認該分支已推送且要作為正式分支。不要假設本機分支等於遠端正式分支。
3. Root directory 留在儲存庫根目錄，Framework preset 選 None，設定 Node.js 版本 `20` 或以上（例如 Pages build variable `NODE_VERSION=24`），Build output directory 填 `dist`。Build command 使用下列單行：

```bash
npm ci --prefix app/webUI/icon && mkdir -p dist/src dist/vendor/katex dist/styles dist/map-assets dist/food && cp -R app/webUI/icon/public/. dist/ && cp -R app/webUI/icon/src/. dist/src/ && cp -R app/webUI/icon/node_modules/katex/dist/. dist/vendor/katex/ && cp app/webUI/icon/node_modules/@openai/agents-realtime/dist/bundle/openai-realtime-agents.umd.js dist/vendor/ && cp app/webUI/dataWindow/fitnessPanel.js app/webUI/dataWindow/runAssist.mjs app/webUI/dataWindow/outdoorResult.js dist/ && cp app/webUI/dataWindow/fitnessPanel.css dist/styles/ && cp -R app/webUI/openStreet/. dist/map-assets/ && cp app/webUI/openStreet/index.html dist/map.html && cp -R app/webUI/foodCaleries/. dist/food/
```

建置成功後檢查 `/`、`/src/main.js`、`/vendor/katex/katex.min.css`、`/vendor/openai-realtime-agents.umd.js`、`/map.html` 與 `/food/food.html`。靜態檔案成功不代表 API、登入或語音可用。Pages 發布來源為遠端分支的 commit，尚未推送的本機改動不會進入建置。

### 2. 建立並使用 Deploy Hook

在 Pages 專案的 **Settings → Build → Add deploy hook** 建立 hook，設定名稱及要建置的遠端分支。取得 URL 後可從受信任的自動化流程或終端機送出 POST：

```bash
curl --fail-with-body -X POST "$CLOUDFLARE_PAGES_DEPLOY_HOOK_URL"
```

先以安全方式在執行環境設定 `CLOUDFLARE_PAGES_DEPLOY_HOOK_URL`。Hook URL 本身就是憑證，切勿寫入儲存庫、公開 log 或前端；洩漏時刪除並重建。POST 成功只表示接受觸發，仍須到 Pages **Deployments** 檢查建置狀態、Source、分支及 commit，並開啟部署網址測試。

Git integration 預設已在 push 時自動部署；若再由 GitHub Actions 或其他流程 POST hook，可能對同一次變更建置兩次。若要「測試通過後才部署」，在 Pages 的 Git 部署設定停用所需分支的自動部署，再由受保護的 CI 在測試通過後呼叫 hook，並驗證正式與預覽分支設定。Hook 建置的是指定分支觸發時的版本，不保證等於先前測試的 commit；需要嚴格版本一致時，須另設計 commit 固定與部署機制。Hook 不會同步更新 Tunnel 主機，後端仍需獨立的拉版、測試、重啟與回滾流程。

### 3. 完整 Pages + Tunnel 上線前的待辦

- 增加並測試 Pages Functions 或其他同源代理，明確路由 `/api/*`、`/auth/*`、登入登出、OAuth、`/v1/realtime` 等所有動態路徑至 Tunnel 源站；維持 HTTP 方法、查詢字串、body、狀態碼、串流、Cookie 和 WebSocket 升級，並避免開放式代理。靜態資源仍由 Pages 提供。
- 確認 Origin／Host／轉送標頭及 HTTPS 認知與 `AUTH_PUBLIC_ORIGIN` 相符，驗證登入 Cookie、CSRF／Origin 檢查、WebSocket 及 Access 保護；尤其注意 Pages 預覽網址會改變 origin。不要把 Pages 公開預覽直接指向正式使用者資料。
- 建置前端時依上述目錄映射產出所有檔案，明確設定靜態資源與動態回應的快取；認證與個人資料回應不可被共用快取。
- 在公開前完成資料隔離、權限、備份、用量與資源限制，並確認費用及平台限制。Pages 的 Variables and Secrets 不會自動變成 Tunnel 主機的環境變數。

## 故障排查

| 現象 | 檢查方向 |
| --- | --- |
| Tunnel 顯示 Healthy 但 502 | 從 connector 所在網路測試 `http://localhost:8067/healthz`；檢查主應用行程、連接埠、網路命名空間及路由 Service URL。 |
| Pages 顯示畫面但 API 回傳 HTML／404 | 檢查是否尚未建立同源代理；不要把 SPA fallback 的 200 HTML 誤認為 API 成功。 |
| 登入或 WebSocket 被拒 | 檢查公開 origin、Cookie Secure、Access、主機名稱及 `AUTH_PUBLIC_ORIGIN`；查看伺服器與瀏覽器日誌。 |
| 有畫面但語音失敗 | 檢查 HTTPS、麥克風權限、`/api/config`、瀏覽器連線 URL、`wss://`、S2S 程序與 WebSocket；WebRTC 另查 ICE/TURN。 |
| Hook 已送出但網站沒更新 | 查 Pages Deployments 的 Source、分支、commit 與建置 log；後端更新需另行處理。 |

## 官方參考

- [Pages Git integration](https://developers.cloudflare.com/pages/configuration/git-integration/)；[Build configuration](https://developers.cloudflare.com/pages/configuration/build-configuration/)
- [Pages Deploy Hooks](https://developers.cloudflare.com/pages/configuration/deploy-hooks/)；[Pages redirects 與 proxy 限制](https://developers.cloudflare.com/pages/configuration/redirects/)
- [Cloudflare Tunnel 設定](https://developers.cloudflare.com/tunnel/get-started/)；[Pages Functions routing](https://developers.cloudflare.com/pages/functions/routing/)
