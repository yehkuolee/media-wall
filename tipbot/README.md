# 找哏小幫手（LINE Bot）

LINE 官方帳號「ETtoday競媒監測器」（@164jhlis，輕用量免費方案）。

- 每 10 分鐘（05:00～24:00）收集訊號：競媒熱門榜、🚀 瀏覽暴衝、Google 熱搜、Threads 趨勢、PTT 八卦板
  → 同一話題串成一群 → 算熱度 → 比對 ETtoday 寫了沒 → 存成 `state/latest.json`
- LINE 傳「哏」「未寫」「暴衝」「說明」→ 回覆卡片清單（回覆不扣免費則數）；「清單」→ 純文字直列版（電腦版 LINE 卡片不好滑），可加分類或未寫：「清單 政治」「清單 未寫 政治」
- 傳「Threads」「脆」→ Threads 熱搜（`data/threads_trending.json` 前 15 名，每小時更新）；串進話題的沿用該話題的分類與 ET 比對，沒排進前 50 的另外比對；可加分類／未寫／清單（「脆 政治」「脆上有什麼沒寫的」「清單 脆」）
- 每則回覆最後附「🌐 網頁版」媒體牆連結；有分類就直接開那一類（`?cat=政治`，未寫也是開該類全部），其他開首頁（網址可用 `.env` 的 `TIPBOT_WALL_URL` 改）
- 傳「指令」或「SKILL」（skill、技能）→ 回兩則：說明＋社群貼文改寫新聞稿的 AI 指令全文（單獨一則方便長按複製，不附網址）；內容讀 `tipbot/指令.md`（**不進 git**，repo 是公開的），改檔案不用重開
- 私訊時一句話只要包含指令字就照做（「今天政治有什麼沒寫的」→ 未寫＋政治；優先序 暴衝 > 未寫/沒寫/漏 > 哏/最新，有「清單／文字」就回純文字）；群組維持完整比對，免得聊天被插嘴
- 分類查詢：傳「政治」「哏 政治」「未寫 政治」只看該類（政治、社會、生活〔含健康〕、娛樂、財經、國際〔含兩岸〕、體育、科技、寵物）。
  分類方式：先看各家網址的分類（自由、東森、壹蘋、中央社、三立娛樂），看不出來的（Yahoo、聯合、中時、Google 熱搜、Threads、PTT）每輪整批問 Gemini，問過的存 `state/categories.json`；標題有毛孩、寵物、動保等字一律歸寵物
- 超強訊號（熱度 ≥ 12、ETtoday 沒寫、沒推過）才主動推播：每天 ≤ 3 則、每月 ≤ 60 則
- ETtoday 寫了沒：整批比對（標題用字＋Gemini，候選附發稿時間；AI 判「沒寫」30 分鐘後重問）；**推播前每則再單獨複查，最多問 3 次、任一次查到就算已寫，查到的記 3 天**（ET 近 30 小時有共同三字詞的稿最多 60 則全給 AI 看；沒有再照 AI 給的短詞、同義詞如「妻子聲明」站內搜尋），已寫就不推，log 會記「推播前複查」
- 媒體牆也用同一套單則複查（`ettoday_recheck`）：整批說沒寫的由上往下（暴衝先）在背景查，每 9 分鐘最多 4 則；查到已寫一直記著、沒寫 1 小時後重查；結果下次重新整理才出現。單則複查先用 gemini-3.5-flash（較準），塞車 15 秒就退輕量版
- 第一個私訊 Bot 的人自動成為推播對象（`state/owner.json`，刪掉就能重綁）
- 資料抓取沿用 `../app.py`（所以 app.py 最後是 `if __name__ == "__main__": main()`）
- 收訊號、串話題、算熱度、分類的邏輯在 `../topics.py`，媒體牆的分類分頁（`?cat=政治`、`&et=未寫`；用 st.segmented_control 切換，不重新載入整頁）也用同一份，改規則兩邊一起變

## 舊機安裝（只要做一次）

在舊機開 Claude Code，照順序做：

1. `cd ~/LifeOS/media-wall && git pull`
2. 金鑰寫進 `tipbot/.env`（權限 600，不進 git）：
   ```
   LINE_CHANNEL_SECRET=...
   LINE_CHANNEL_ACCESS_TOKEN=...
   GEMINI_API_KEY=...      # 媒體牆那把（ETtoday 比對用）；舊機有 .streamlit/secrets.toml 也會自動讀
   ```
3. 試跑一次：`/usr/bin/python3 tipbot/agent.py --once`（印出哏清單就對了）
4. Cloudflare 通道多開一個網址（跟工作站 news.etwriter-ai.com 共用同一條 tunnel）：
   - `~/.cloudflared/config.yml` 的 `ingress:` 在 news 那條**下面**、最後的 `http_status:404` **上面**加：
     ```
     - hostname: tip.etwriter-ai.com
       service: http://127.0.0.1:8790
     ```
   - `~/LifeOS/bin/cloudflared tunnel route dns fb-news-tool tip.etwriter-ai.com`
   - `launchctl kickstart -k gui/$(id -u)/com.lifeos.fb-news-tunnel`
   - **不要**把 tip 加進 Cloudflare Access（LINE 伺服器要能直接連；程式自己驗 LINE 簽章）
5. 開機自動啟動：
   ```
   cp launchd/com.lifeos.tipbot.plist ~/Library/LaunchAgents/
   launchctl load ~/Library/LaunchAgents/com.lifeos.tipbot.plist
   ```
6. 確認：`curl https://tip.etwriter-ai.com` 回 `tipbot ok`
7. LINE Official Account Manager → 設定 → Messaging API → Webhook 網址填
   `https://tip.etwriter-ai.com/callback` → 儲存；回應設定 → Webhook 打開
   （LINE Developers Console 也可以按 Verify 測試）
8. 手機 LINE 傳「哏」給 Bot

## 日常

- log：`~/Library/Logs/tipbot.log`
- 重開：`launchctl kickstart -k gui/$(id -u)/com.lifeos.tipbot`
- 改門檻：`.env` 加 `TIPBOT_PUSH_MIN_SCORE=10`（越小推越多），重開
- 本月推了幾則：`cat tipbot/state/pushed.json`
- 誰加了好友、問過幾次：管理者（推播對象）私訊 Bot 傳「名單」；完整資料在 `tipbot/state/members.json`（LINE 名稱一週更新一次，封鎖的會標 🚫；別人傳「名單」只會看到說明）
- 誰問了什麼：管理者私訊傳「紀錄」（最近 50 則）或「紀錄 名字」（只看那個人）；存在 `tipbot/state/asks.jsonl`（私訊全記，群組只記指令，閒聊不記）

## 手機／電腦推播（ntfy，規則全程式比對、不用 AI）

- 規則在 `../notify.py`（網頁版的 `../notify.js` 是同一套，改門檻兩邊一起改）：名次 30 分鐘升 5 名以上、ETtoday 未寫且熱度 ≥ 5、空降前 N、多家同時上榜、熱度門檻；每天上限 20 則、0～7 點安靜（結束後補發）、同則 24 小時內不重推、第一次啟動只記錄不推
- 開啟：`tipbot/.env` 加一行 `NTFY_TOPIC=一組難猜的英數字`（等於頻道密碼，**不要進 git**），重開 Bot；手機／電腦裝 ntfy App（或開 https://ntfy.sh/頻道名）訂閱同一個頻道名
- 改門檻：建立 `tipbot/state/notify_cfg.json`，只寫要改的，例如 `{"hotNo": {"minScore": 7}, "jump": {"on": false}, "dailyCap": 10}`
- 「ETtoday 未寫」推播前沿用原本的單則複查（Gemini），查不出來就下輪再說；已推紀錄 `tipbot/state/ntfy_sent.json`

## Muse 社群熱門（`POST /api/social-trends`）

Meta Muse 用自訂 API 連接器把 Threads／FB／IG 熱門話題推進來。資料存 `state/muse.json`（原始內容在 `state/muse_raw/`），**不進 git**。程式在 `../social.py`。

- `POST`：Header `X-API-Key` = `MUSE_API_KEY`。成功回 `{"ok": true, "received": N, "stored": M}`；金鑰錯 401，格式錯 400 並指出欄位
- `GET`：Header `X-API-Key` = `MUSE_READ_KEY`，媒體牆「👥 社群熱門」分頁用
- 同日、同平台、同話題以最新一次為準；只顯示、計分 24 小時內的
- 計分：過門檻 +2、跨平台再 +1；Threads 爬蟲算過的同一題不重複計分；只有 Muse 在熱的不會推播
- 門檻：`.env` 的 `MUSE_MIN_THREADS`（2000）、`MUSE_MIN_FACEBOOK`（500）、`MUSE_MIN_INSTAGRAM`（500）
- 只有 Muse 在熱的話題分數低，通常排不進 LINE「哏」清單，要看請開媒體牆分頁

### 啟用步驟
1. `tipbot/.env` 加兩把**不同**的金鑰（各用 `openssl rand -hex 32` 產生）：`MUSE_API_KEY=`、`MUSE_READ_KEY=`
2. `git pull` 後 `launchctl kickstart -k gui/$(id -u)/com.lifeos.tipbot`
3. Streamlit Cloud → App settings → Secrets 加 `MUSE_READ_KEY = "..."`
4. Muse 建連接器：`https://tip.etwriter-ai.com/api/social-trends`，金鑰（`MUSE_API_KEY`）填在安全輸入框
