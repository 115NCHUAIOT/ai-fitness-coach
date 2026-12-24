# AI Fitness Coach：以對話為入口的智慧慢跑教練系統

> 本文的實驗數字都來自本專案程式的實際執行結果。「設計中」表示尚未實作。現行部署為單一 Cloudflare Tunnel 連到本機 FastAPI，資料存於本機 SQLite。

## Abstract

**A. Attention Getter 動機及引題**

想慢跑的人每次出門前要查天氣、找路線、記飲食、想該吃什麼。若能在同一個對話式介面完成，使用門檻會低得多。

**B. But (However) 挑戰**

整合之後仍有三個決定不容易：照片裡是什麼食物、跑步前後該吃哪一類食物、幾條路線中哪一條比較適合。只靠固定規則或人工輸入，難以說明理由，也難以量測好壞。

**C. Cure 解藥**

AI Fitness Coach 在對話式慢跑教練網站中加入三個可量測的演算法：影像分類（MobileNetV3 特徵＋SVM／KNN）、營養分群（K-means）與路線加權評分（AHP 與敏感度分析）。

**D. Development 方法設計**

前端使用 HTML、CSS 與 Vanilla JavaScript，後端使用 FastAPI。分類器用預訓練網路取特徵後訓練 SVM 與 KNN；分群使用食藥署食品營養成分資料；路線評分把距離誤差、爬升、坡度、公廁與商店換算成 0 到 1 的分數再加權。

**E. Experiments**

分類以 Food-101 的 15 類評估（訓練 9000、驗證 150×15、測試 3750 張）；分群使用 1962 種食物；路線使用 8 組真實服務查詢與 20 組模擬資料。

**F. Findings**

SVM 測試 Macro-F1 為 0.8867，高於 KNN 的 0.8574。「不認得食物」的正確拒絕率只有 0.4840。K-means 用熱量占比分 3 群，輪廓係數 0.6139；用它找同群替換時，偏離營養目標的程度小於不同群替換。路線查詢時間中位數約 9.2 秒（量測時查不到線上設施資料）；之後用手機網路事後補查到 8 個地標中 7 個的設施，「長跑補給」有 1 組第一名和「均衡」不同；AHP 草案一致性比率 0.0119。

## I. Introduction

**G. General 現況**

健身應用與 AI 對話助理已能做運動記錄與簡單建議[2]，大型語言模型也能依工具取得的資料回答問題[1][3]。

**H. However 挑戰**

一般作法仍需使用者分別操作多個功能；天氣、路線、飲食與語音人像整合困難；由語言模型直接給建議時，依據不易檢查。

**I. In literature**

相關方法大致分為：表單式健身記錄、以語言模型與工具呼叫為核心的教練[1][2][3]、食物影像辨識[4][5][6][7]、營養資料分群[8][9]，以及多準則路線決策[10]。

**J. Judgement**

表單式記錄可靠但互動少；語言模型教練互動自然，但需要工具與資料約束；影像辨識方便，但類別有限且需讓使用者確認；分群與加權評分容易解釋，但結果受特徵與權重選擇影響。

**K. Keypoint**

本專案的目標與貢獻：(1) 對話式慢跑教練網站，整合天氣、路線與飲食；(2) 本機食物影像分類，含「不認得」判斷；(3) 以營養分群提供菜單的同群替換；(4) 可解釋的路線加權評分；(5) 可重現的實驗與自動驗收程式。

**L. List the organization**

第 II 節相關研究，第 III 節方法，第 IV 節實驗，第 V 節結論，最後是參考文獻。

## II. Related Work

**M. Methods**

| 文獻 | 內容 | 與本專案的關係 |
| --- | --- | --- |
| Yao 等，ReAct[1] | 讓語言模型交錯產生推理與行動，透過外部工具降低幻覺 | 教練以工具取得天氣與路線資料 |
| Jörke 等，GPTCoach[2] | 以語言模型做身體活動教練，做法包含動機式晤談；實驗室研究 16 人 | 同類應用；本專案未做使用者研究 |
| Hou 等，MCP 研究[3] | 分析 Model Context Protocol 的架構、生命週期與安全威脅 | 營養模組提供 MCP 工具 |
| Howard 等，MobileNetV3[4] | 為低資源裝置設計的影像網路 | 作為固定的特徵擷取器 |
| Bossard 等，Food-101[5] | 食物影像資料集 | 分類的訓練與測試資料 |
| Cortes 與 Vapnik[6]；Cover 與 Hart[7] | 支援向量機；最近鄰分類 | 本專案比較的兩個分類器 |
| Lloyd[8]；Rousseeuw[9] | K-means 的量化演算法；輪廓係數 | 營養分群與選 K |
| Saaty[10] | 層級結構中以兩兩比較決定優先權 | 路線權重草案與一致性檢查 |

**N. New proposed**

本專案不提出新的演算法，而是把上述成熟方法接進同一個慢跑教練流程：分類結果用來查營養表、分群結果用來建議同群替換、評分結果附上理由，並讓使用者能修正。

**O. Organize**

| 方法 | 優點 | 限制 | 本專案的取捨 |
| --- | --- | --- | --- |
| 表單式記錄 | 簡單可靠 | 輸入多 | 保留修正與確認步驟 |
| 語言模型＋工具 | 互動自然 | 需約束資料來源 | 數值由程式計算與查詢 |
| 預訓練特徵＋傳統分類器 | 一般硬體可訓練 | 類別固定 | 15 類，加上拒絕判斷 |
| K-means | 快速、可解釋 | 受特徵與 K 影響 | 只做替換建議，不影響排序與限制 |
| 加權評分 | 可說明理由 | 權重主觀 | 做敏感度分析 |

## III. Proposed Scheme (From PA to PM)

**PA. Aim = Statement 目標**

讓使用者在同一個網站查天氣與路線、記錄飲食、取得菜單建議，且每個建議都能追溯到資料與計算。

**PB. Based on 背景／基礎**

沿用 CyborAgent（語音對話）與 CyborAssistant（數位人像）的程式並併入單一儲存庫。語音與人像需另備模型，本次未在本機測試。

**PC. Cure / Cause 解法與原因**

數值類的判斷交給可量測的程式，而非語言模型：原因是需要能重現、能比較、能說明。

**PD. Design 架構**

- 前端：HTML、CSS、Vanilla JavaScript ES modules
- 後端：Python FastAPI，本機主機執行，經 Cloudflare Tunnel 對外
- 資料：本機 SQLite
- 模型：MobileNetV3 特徵＋SVM、K-means；語言與語音模型為選用服務

**PE. Paper element 重要元素**

戶外模組（天氣、路線、設施、評分）、食物模組（照片分析、熱量紀錄）、營養模組（菜單推薦、MCP）、對話與人像介面。

**PF. Formulation / Foundation**

- 分類：Macro-F1 為各類 F1 的平均，F1 = 2PR/(P+R)。SVM 使用 RBF 核 K(u,v) = exp(−γ‖u−v‖²)；KNN 的 cosine 距離為 1 − (u·v)/(‖u‖‖v‖)。
- 分群：特徵為三大營養素的熱量占比；K-means 使 Σ_k Σ_{x∈C_k} ‖x−μ_k‖² 最小；輪廓係數 s = (b−a)/max(a,b)。
- 路線：總分 S = Σ w_i x_i，Σ w_i = 1；一致性比率 CR = CI/RI，CI = (λmax−n)/(n−1)。

**PG. Graph 架構圖說明**

![系統架構](algorithm/figures/architecture.png)

① 網頁介面收集輸入與顯示結果；② 主應用組裝各模組並做存取控制；③ 戶外模組查天氣、路線、設施並評分；④ 食物模組分析照片與保存紀錄；⑤ 營養模組推薦菜單；⑥ 語音與人像服務（本機未測試）；⑦ 影像分類模型；⑧ 營養分群結果。

**PH. How**

![演算法流程](algorithm/figures/flowchart.png)

演算法 1：食物影像分類

```text
01: 對每張圖片 x：f(x) ← MobileNetV3(前處理(x))
02: 從官方訓練集每類分出 150 張當驗證集（random_state=42）
03: for KNN 參數 (K, 距離) in {1,3,5,7,11,15} × {euclidean, cosine}
04:     在訓練集建立模型，記錄驗證集 Macro-F1
05: for SVM 參數 in linear × C{0.1,1,10}，以及 RBF × C × gamma{scale, 0.001}
06:     在訓練集建立模型，記錄驗證集 Macro-F1
07: 各取驗證 Macro-F1 最高的參數
08: 用訓練＋驗證集重新訓練，在測試集評估一次
09: 上線模型 ← 驗證 Macro-F1 較高者
10: 以驗證集 AUC（ROC 曲線下面積）選「不認得」分數
11: 門檻 ← 已知類別驗證分數的第 10 百分位
```

演算法 2：營養分群

```text
01: X ← 三大營養素的熱量占比 (蛋白質×4, 碳水×4, 脂肪×9) ÷ 三者總和；不做標準化
02: 排除每 100 g 不到 10 kcal 的食物（占比不穩定）
03: for K = 2..10
04:     K-means(K, n_init=10, random_state=42)，記錄 inertia 與輪廓係數
05: 依輪廓係數與可解釋性選 K（至少 3 群），看中心與代表食物後命名
06: 穩定度：換 10 個隨機種子、20 次抽 80% 重分群，各自和主結果算 ARI
07: 商品用同一個模型預測所屬群
08: 菜單照營養目標排序；每個品項找同群、同角色、名稱不和菜單內品項相同且通過所有限制的商品，
    同名只留分數最好的，依換掉後整組菜單的分數取最多 2 個
```

演算法 3：路線加權評分

```text
01: C ← 最多 5 條候選路線（總時限 12 秒）；海拔與設施整批同時查，最多 10 秒；失敗的設施服務暫停使用
02: 缺海拔者以同批中位數代替；全部缺則用 0.5
03: for c in C
04:     x_距離 ← min(1, 距離誤差% / 25)
05:     x_爬升 ← min(1, 每公里爬升公尺 / 100)
06:     x_坡度 ← min(1, 最大坡度% / (12/0.7))
07:     x_公廁、x_商店 ← 沿線有則 0，否則 1（長跑補給依數量給分）
08:     S(c) ← Σ 權重_i × x_i
09: 依 S 由小到大排序，說明第一、二名的差異
```

**PI. Implementation / Interaction among elements**

拍照：上傳 → 分類 → 查營養表 → 使用者修正 → 保存。菜單：依過敏原、飲食類型、預算篩選 → 依營養目標差距排序 → 附同群替換。路線：產生候選 → 查海拔與設施 → 評分 → 回傳分數與理由。路線 API 的 `preference` 欄位可選 `balanced`、`easy`、`supply`。

跑步預測：路線算出後，用固定公式估計消耗熱量、完成時間、路線難度、補水量與最佳出發時段；營養分頁再算熱量收支。這六項是估計值，不使用語言模型，程式已完成並有本機測試，網站尚未重新部署。

| 預測 | 公式 |
| --- | --- |
| 平路攝氧量 VO2（ml/kg/min） | 0.2 × 速度（公尺／分）＋ 3.5（ACSM 跑步公式） |
| 消耗熱量（大卡） | 平路：VO2 × 分鐘 × 體重 × 5 ／ 1000；爬升：0.9 × 爬升公尺 × 體重 × 5 ／ 1000 |
| 完成時間 | 距離 × 配速，再加 0.9 × 爬升公尺 ／ VO2（分鐘），取到 5 秒 |
| 每日消耗（大卡） | (10 × 體重 ＋ 6.25 × 身高 − 5 × 年齡 ＋ 5〔男〕或 −161〔女〕) × 活動係數（Mifflin-St Jeor） |
| 熱量收支 | 每日消耗 ＋ 本次跑步 − 當天已確認攝取 |

以下數值是**小組自訂的規則，不是官方標準**。

| 規則 | 數值 |
| --- | --- |
| 距離難度 | 未滿 5 公里輕鬆；5 到未滿 10 公里中等；10 公里以上吃力 |
| 爬升難度 | 未滿 50 公尺輕鬆；50 到未滿 150 公尺中等；150 公尺以上吃力 |
| 氣溫難度 | 未滿 25°C 輕鬆；25 到未滿 30°C 中等；30°C 以上吃力；低於 5°C 算中等 |
| 整體難度 | 輕鬆、中等、吃力記 0、1、2 分相加：0–1 分輕鬆、2–3 分中等、4 分以上吃力；任一項吃力時至少中等 |
| 流汗率（60 公斤，公升／小時） | 未滿 20°C：0.5；20–25°C：0.6；25–30°C：0.7；30°C 以上：0.9；濕度 80% 以上加 0.1；依體重等比例 |
| 補水 | 跑前 200 毫升；45 分鐘以上途中補流汗量的 60%；跑後補（流汗量 − 途中量）× 1.25，至少 200 毫升 |
| 出發時段 | 比較 05–21 時尚未過去的整點，剩不到 3 個改看明天；罰分 = 3 × 超出 15–20°C 的度數 ＋ 0.2 × 降雨機率，取最低者 |
| 不建議出發 | 雷雨、氣溫 35°C 以上、體感 40°C 以上 |
| 提醒 | 氣溫 32°C 以上或體感 40°C 以上標高溫；降雨機率 50% 以上標可能下雨 |
| 活動係數（不含這次跑步） | 久坐 1.2；偶爾走動 1.375；經常走動 1.55 |

ACSM 跑步公式經由兩篇同儕審查論文引用[13][14]，不是直接引自 ACSM 原書。

預測的限制：

- 只計上坡，不計下坡。
- ACSM 是跑步公式，配速很慢（接近走路）時會高估。
- Koutlianos 等人發現用這個公式推估運動員的最大攝氧量時，平均高估 14.6%。那是最大攝氧量的推估誤差，不是本系統熱量估算的誤差，兩者不要混為一談。
- 跑步熱量包含安靜時的消耗，加到每日消耗時會稍微重複計算。
- Mifflin-St Jeor 的原始研究對象是 19 到 78 歲的健康成人；本系統接受 18 到 100 歲，範圍外更不可靠。
- 沒有用真人資料驗證任何一項預測的準確度。
- 不是醫療建議；懷孕、慢性病或有疾病者應詢問專業人員。

**PJ. Jump to an example**

使用者指定出發點與 5 公里，系統產生候選路線並排序：

![範例路線](algorithm/figures/routeExample.png)

**PK. Key points contribution**

三個演算法接入實際功能、結果可重現、限制如實列出。

**PL. Later how to do simulation**

以固定亂數種子重跑 `scripts/ml/` 的程式，再用 `verifyAll.py` 檢查文件數字與結果檔一致。

**PM. Math proof**

在海拔資料齊全時，`balanced` 的新分數 = (原公式分數 + 6)/63。由於加常數與除以正數不改變大小順序，排序與原公式相同；測試另以 2000 組隨機候選確認。

## IV. Simulation

**Q. Quality and Quantity**

指標：Accuracy、Macro-F1、單張推論時間、AUC、正確拒絕率、誤拒率、inertia、輪廓係數、一致性比率、第一名不變比率。

**R. Related method to compare**

SVM 對 KNN 對隨機猜；五種拒絕分數；K=2 到 10；三種路線偏好。

**S. Simulation Setup**

Windows 11、GTX 1650、Python 3.11。Food-101 取 15 類，沿用官方切分；另取 10 類做拒絕實驗。營養資料 1962 種食物（食藥署資料[11]）。路線 8 組真實查詢、20 組模擬。`random_state=42`。測試集只用於最後評估。

**T. Tuning what parameters**

KNN 的 K 與距離；SVM 的核、C、gamma；Logistic Regression 的 C；拒絕門檻；K-means 的 K；路線權重。全部只依訓練集與驗證集決定。

**U. Useful results**

分類模型比較：

<!-- results:models -->
| 模型 | 最佳參數 | 驗證 Macro-F1 | 測試 Accuracy | 測試 Macro-F1 | 分類毫秒／張 | 模型 MB |
|---|---|---|---|---|---|---|
| SVM | kernel=rbf，C=10，gamma=0.001 | 0.8429 | 0.8861 | 0.8867 | 6.1761 | 31.8447 |
| KNN | k=11，metric=cosine | 0.8145 | 0.8560 | 0.8574 | 36.6087 | 37.9507 |
| 隨機猜 | — | — | 0.0667 | — | — | — |
<!-- /results -->

![混淆矩陣](algorithm/figures/confusionMatrix.png)

![SVM 與 KNN 混淆矩陣](algorithm/figures/confusionMatrixSvmKnn.png)

上圖（測試集）並排比較兩個模型：牛排判成烤鮭魚的張數，SVM 是 24、KNN 是 38。

![學習曲線](algorithm/figures/learningCurve.png)

學習曲線（驗證集，沿用已選參數）：每類 25 張時 KNN 較高，每類 100 張以上 SVM 較高；到每類 600 張時 SVM 為 0.8429、KNN 為 0.8145，兩者仍在上升。

最常搞混的類別：

<!-- results:confusions -->
| 實際 | 被判成 | 張數 |
|---|---|---|
| 牛排 | 烤鮭魚 | 24 |
| 烤鮭魚 | 牛排 | 15 |
| 總匯三明治 | 薯條 | 11 |
<!-- /results -->

不認得食物的判斷：

<!-- results:rejection -->
| 選用分數 | 門檻 | 測試 AUC | 正確拒絕率 | 誤拒率 |
|---|---|---|---|---|
| logreg_probability | 0.4877 | 0.8731 | 0.4840 | 0.0776 |
<!-- /results -->

營養分群：

<!-- results:clusters -->
| 群 | 名稱 | 數量 | 蛋白質熱量占比 | 脂肪熱量占比 | 碳水熱量占比 | 平均熱量 kcal/100 g | 代表食物 |
|---|---|---|---|---|---|---|---|
| 0 | 蛋白質為主 | 352 | 0.7924 | 0.1508 | 0.0568 | 104.4659 | 日本花鱸((8月)、黃鱔、泰勃圓鰺 |
| 1 | 脂肪為主 | 503 | 0.2681 | 0.5838 | 0.1482 | 277.4076 | 百頁豆腐、蒸蛋平均值、玉桂西瓜子 |
| 2 | 碳水為主 | 1107 | 0.1479 | 0.0840 | 0.7681 | 134.1581 | 乾猴頭菇、青辣椒平均值、角椒 |
<!-- /results -->

![分群 PCA](algorithm/figures/clusterPca.png)

同群替換與不同群替換（分數增加越少越接近營養目標）：

<!-- results:substitution -->
| 分群方法 | 換成 | 替換次數 | score 增加（平均） | score 增加（中位數） | 有得換的品項比例 |
|---|---|---|---|---|---|
| 新（熱量占比） | 同群同角色 | 340 | 0.3573 | 0.2311 | 0.9333 |
| 新（熱量占比） | 不同群同角色 | 136 | 0.6584 | 0.5954 | 0.4000 |
| 舊（每 100 g） | 同群同角色 | 278 | 0.3377 | 0.1935 | 0.8933 |
| 舊（每 100 g） | 不同群同角色 | 198 | 0.5916 | 0.5078 | 0.6000 |
<!-- /results -->

第一版的問題與修正：原本以每 100 g 含量分群並對偏好群加分，結果熟飯麵和蔬果同群，且加分只會讓菜單偏離營養目標。現在改用熱量占比分群，只用於同群替換。路線查詢原本約 34 秒，改為整批查詢與 10 秒上限後中位數 15.73 秒，再加上備用服務與失敗後暫停後約 9.2 秒，代價是公用服務慢的時候沒有設施資料。之後用手機網路事後補查了 7 個地標的設施（學術網路連不到主服務），路線與海拔沿用先前的結果；上面的規劃秒數是沒有線上設施資料時量到的。補查後「新手」與「長跑補給」在 8 組真實路線上各有 1 組第一名和「均衡」不同，權重沒有調整。

路線權重：

<!-- results:weights -->
| 準則 | 均衡 | 新手 | 長跑補給 | AHP 草案 |
|---|---|---|---|---|
| 距離誤差 | 0.3968 | 0.3000 | 0.3200 | 0.3989 |
| 平均爬升 | 0.3175 | 0.3800 | 0.2400 | 0.2772 |
| 最大坡度 | 0.1905 | 0.2400 | 0.1400 | 0.1857 |
| 公廁 | 0.0476 | 0.0400 | 0.1500 | 0.0691 |
| 便利商店 | 0.0476 | 0.0400 | 0.1500 | 0.0691 |
<!-- /results -->

權重敏感度：

<!-- results:sensitivity -->
| 均衡權重中調整的準則 | -50% | -20% | +20% | +50% |
|---|---|---|---|---|
| 距離誤差 | 0.6071 | 0.9286 | 1.0000 | 0.9643 |
| 平均爬升 | 0.9286 | 1.0000 | 0.9643 | 0.9286 |
| 最大坡度 | 0.9643 | 0.9643 | 1.0000 | 0.8929 |
| 公廁 | 1.0000 | 1.0000 | 0.9643 | 0.8929 |
| 便利商店 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
<!-- /results -->

真實 8 組的敏感度：

<!-- results:sensitivityReal -->
| 均衡權重中調整的準則 | -50% | -20% | +20% | +50% |
|---|---|---|---|---|
| 距離誤差 | 0.6250 | 1.0000 | 1.0000 | 0.8750 |
| 平均爬升 | 1.0000 | 1.0000 | 0.8750 | 0.8750 |
| 最大坡度 | 0.8750 | 0.8750 | 1.0000 | 0.8750 |
| 公廁 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| 便利商店 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
<!-- /results -->

模擬 20 組的敏感度：

<!-- results:sensitivitySimulated -->
| 均衡權重中調整的準則 | -50% | -20% | +20% | +50% |
|---|---|---|---|---|
| 距離誤差 | 0.6000 | 0.9000 | 1.0000 | 1.0000 |
| 平均爬升 | 0.9000 | 1.0000 | 1.0000 | 0.9500 |
| 最大坡度 | 1.0000 | 1.0000 | 1.0000 | 0.9000 |
| 公廁 | 1.0000 | 1.0000 | 0.9500 | 0.8500 |
| 便利商店 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
<!-- /results -->

三種偏好比較：

<!-- results:preferences -->
| 偏好 | 與均衡同一第一名 | 每公里爬升 m | 最大坡度 % | 有公廁比率 | 有商店比率 | 距離誤差 % |
|---|---|---|---|---|---|---|
| 均衡 | 1.0000 | 17.4823 | 8.6429 | 0.6296 | 0.9259 | 2.6814 |
| 新手 | 0.8929 | 16.2212 | 8.3143 | 0.6667 | 0.9259 | 3.3771 |
| 長跑補給 | 0.8214 | 18.4856 | 7.9893 | 0.7778 | 0.9630 | 3.6971 |
<!-- /results -->

**V. Verify the effectiveness**

端到端驗收：15 類各一張經上傳到讀取結果，猜對 14 張；3 張不認得的照片有 1 張標為低信心。核心測試 134 項中 133 項通過（另 1 項在修改前就因 Windows 上的 bash 行為失敗）；營養測試 7 項全通過；網頁測試 197 項中 194 項通過（3 項需語音後端環境，未測試）。未做使用者研究。

## V. Conclusion

**W. What proposed**

一個對話式慢跑教練網站，並以影像分類、營養分群與路線評分支援飲食與路線決定。

**X. eXcel**

方法簡單、可解釋、一般 GPU 即可訓練；分類與分群在沒有付費 API 的情況下可執行。

**Y. Yields**

SVM 測試 Accuracy 0.8861、Macro-F1 0.8867，分類 6.1761 ms（另取特徵 17.2149 ms）。分群輪廓係數 0.6139。路線 `balanced` 權重單一調整 ±50% 時，第一名不變比率最低 0.6071。限制：只認得 15 類；超過一半的未知食物未被擋下；熱量占比分群分不出飯和蔬果；同群替換只用 33 項商品試算；AHP 矩陣尚未經組員確認。

**Z. Zen**

未來工作（設計中）：跑步紀錄與歷史統計、增加台灣常見食物與多食物辨識、比較 Logistic Regression 分類器（驗證 Macro-F1 0.8690）、雲端資料庫。

## References

1. S. Yao, J. Zhao, D. Yu, N. Du, I. Shafran, K. Narasimhan, Y. Cao. ReAct: Synergizing Reasoning and Acting in Language Models. 2022. <https://arxiv.org/abs/2210.03629>
2. M. Jörke, S. Sapkota, L. Warkenthien, N. Vainio, P. Schmiedmayer, E. Brunskill, J. A. Landay. GPTCoach: Towards LLM-Based Physical Activity Coaching. 2024. <https://arxiv.org/abs/2405.06061>
3. X. Hou, Y. Zhao, S. Wang, H. Wang. Model Context Protocol (MCP): Landscape, Security Threats, and Future Research Directions. 2025. <https://arxiv.org/abs/2503.23278>
4. A. Howard 等. Searching for MobileNetV3. ICCV, 2019. <https://arxiv.org/abs/1905.02244>
5. L. Bossard, M. Guillaumin, L. Van Gool. Food-101 – Mining Discriminative Components with Random Forests. 2014. <https://doi.org/10.1007/978-3-319-10599-4_29>
6. C. Cortes, V. Vapnik. Support-vector networks. Machine Learning, 1995. <https://doi.org/10.1007/BF00994018>
7. T. Cover, P. Hart. Nearest neighbor pattern classification. IEEE Trans. Information Theory, 1967. <https://doi.org/10.1109/TIT.1967.1053964>
8. S. Lloyd. Least squares quantization in PCM. IEEE Trans. Information Theory, 1982. <https://doi.org/10.1109/TIT.1982.1056489>
9. P. Rousseeuw. Silhouettes: A graphical aid to the interpretation and validation of cluster analysis. J. Computational and Applied Mathematics, 1987. <https://doi.org/10.1016/0377-0427(87)90125-7>
10. T. L. Saaty. A scaling method for priorities in hierarchical structures. J. Mathematical Psychology, 1977. <https://doi.org/10.1016/0022-2496(77)90033-5>
11. 衛生福利部食品藥物管理署. 食品營養成分資料集. <https://data.gov.tw/dataset/8543>
12. Mifflin MD, St Jeor ST, Hill LA, Scott BJ, Daugherty SA, Koh YO. A new predictive equation for resting energy expenditure in healthy individuals. Am J Clin Nutr, 1990, 51(2):241-7. <https://doi.org/10.1093/ajcn/51.2.241>
13. Koutlianos N, Dimitros E, Metaxas T, Cansiz M, Deligiannis AS, Kouidi E. Indirect estimation of VO2max in athletes by ACSM's equation: valid or not? Hippokratia, 2013, 17(2):136-140. <https://pmc.ncbi.nlm.nih.gov/articles/PMC3743617/>
14. Jang WY, Kang DO, Park Y, Lee J, Kim W, Choi JY, Roh SY, Jang Y, Park SH, Kim WS, Na JO, Choi CU, Rha SW, Park CG, Seo HS, Kim EJ. Validation of FRIEND and ACSM Equations for Cardiorespiratory Fitness: Comparison to Direct Measurement in CAD Patients. J Clin Med, 2020, 9(6):1889. <https://doi.org/10.3390/jcm9061889>
