# 機制 02：身份認證 (Stage 2)

**文件說明**：說明搶票系統各平台的登入機制，包含 Cookie 注入、帳密登入與 OAuth 流程
**最後更新**：2026-12-28

---

## 概述

身份認證在 `nodriver_goto_homepage()`（`src/nodriver_tixcraft.py`）中啟動：系統根據 `homepage` URL 判斷目標平台，若設定中有對應帳號則自動導向登入頁面，同時注入預設的 Session Cookie。

**核心目標**：在進入主迴圈前完成認證，讓後續購票操作擁有必要的登入狀態。

**優先度**：🟡 P2 - 重要但非核心流程（部分平台無需登入即可購票）

---

## 認證方式分類

系統支援三種認證方式，依平台特性選用：

| 認證方式 | 適用平台 | 優勢 | 限制 |
|---------|---------|------|------|
| CDP Cookie 注入 | TixCraft 系、iBon、FunOne、中職售票 | 最快，無需互動 | Cookie 會過期 |
| 帳號密碼自動填寫 | KKTIX、FamiTicket、KHAM、Cityline、中職售票 | 無需手動取得 Cookie | 部分需人工處理驗證碼 |
| Facebook OAuth | Cityline | 支援第三方登入 | 需 FB 帳密 |

---

## Cookie 注入流程（CDP）

### TixCraft 系列

`nodriver_goto_homepage()` 處理 TixCraft 家族（tixcraft.com、indievox.com、ticketmaster.sg/ph/com）的 Cookie 注入。

**Cookie 名稱依網域不同**：

| 網域 | Cookie 名稱 | Cookie Domain |
|------|------------|---------------|
| tixcraft.com | `TIXUISID` | `.tixcraft.com` |
| indievox.com | `IVUISID` | `www.indievox.com` |
| ticketmaster.sg | `TIXPUISID` | `ticketmaster.sg` |
| ticketmaster.ph | `TIXPUISID` | `ticketmaster.ph` |
| ticketmaster.com | `TIXUISID` | `.ticketmaster.com` |

**注入步驟**：
1. 刪除舊的 SID 與 Session Cookie（避免衝突）；indievox、ticketmaster.sg、ticketmaster.ph 另刪除點開頭網域（如 `.ticketmaster.ph`）上的同名 Cookie
2. 透過 `cdp.network.set_cookie()` 設定新 Cookie（`secure=True`, `http_only=True`）
3. 驗證 Cookie 是否設定成功（讀取所有 Cookie 比對）
4. 若 CDP 方式失敗，回退至 `driver.cookies.set_all()` 方法

**設定來源**：`config_dict["accounts"]["tixcraft_sid"]`

ticketmaster.ph 與 ticketmaster.sg 同為拓元引擎、同用 `TIXPUISID`；未分流前會落到 `.tixcraft.com` / `TIXUISID` 而注入無效（#337）。菲律賓站的選張數頁尚未驗證。

**實作位置**：`src/nodriver_tixcraft.py`（nodriver_goto_homepage）

### iBon

`nodriver_ibon_login()` 使用 CDP 注入 `ibonqware` Cookie：

```
Cookie: ibonqware
Domain: .ibon.com.tw
Secure: True, HttpOnly: True
```

函式會驗證 Cookie 內容是否包含必要欄位（`mem_id`, `mem_email`, `huiwanTK`, `ibonqwareverify`），並在設定後透過 `driver.cookies.get_all()` 確認寫入成功。

特殊處理：`tour.ibon.com.tw` 需要先存取 `ticket.ibon.com.tw` 完成 OAuth 取得 `_at_e` token（`nodriver_goto_homepage()` 內處理）。

**實作位置**：`src/platforms/ibon.py`（nodriver_ibon_login）

### FunOne

`nodriver_goto_homepage()` 注入 `ticket_session` Cookie 至 `tickets.funone.io` 網域，注入後自動重新載入頁面以套用。

**設定來源**：`config_dict["accounts"]["funone_session_cookie"]`

### 中職售票（中信兄弟／味全龍／富邦悍將）

同系統的籃球隊售票網也適用：新北中信特攻（`tix.ctbcsports.com/DEA`，與中信兄弟同網域）、臺北富邦勇士（`tix.fubonbraves.com`）。

`nodriver_utk_rwd_cookie_login()` 把「中職售票 Cookie」注入目前站台（#437）。與上面幾個平台不同，它不在 `nodriver_goto_homepage()` 執行，而是 `nodriver_kham_main()` 進場時由 `nodriver_utk_rwd_ensure_login()` 判斷頁面變數 `_ul` 為 `'0'`（訪客）後觸發，每個站台只試一次：

1. `parse_cookie_string()` 解析貼上的整串 Cookie（`name=value; ...`，可帶開頭的 `Cookie:`）
2. `filter_utk_rwd_cookies()` 只留名稱開頭屬於目前站台的 Cookie：中信 `CTBC_`、味全 `WDRAGONS|`、富邦悍將 `FBGUARDIANS|`、富邦勇士 `FUBONBRAVES|`（對照表為 `CONST_UTK_RWD_TENANTS`），一串 Cookie 不會跨站混用
3. 刪除同名舊 Cookie，以 host-only 寫入目前網域（`secure=True`、`http_only=True`、`SameSite=Lax`）
4. 重新載入頁面，以 `_ul` 確認是否已登入；log 只記 Cookie 數量，不記值

Cookie 有填時優先於帳密；注入後仍是訪客，才改走下方的登入彈窗。

**設定來源**：`config_dict["accounts"]["cpbl_cookie"]`

**實作位置**：`src/platforms/kham.py`（nodriver_utk_rwd_ensure_login、nodriver_utk_rwd_cookie_login）

---

## 帳號密碼登入

### KKTIX

`nodriver_kktix_signin()` 處理 KKTIX 登入：

1. 從 URL 解析 `back_to` 參數取得登入後的跳轉目標
2. 填寫 `#user_login`（帳號）與 `#user_password`（密碼）
3. 點擊送出按鈕（選擇器降級鏈，見下）
4. 智慧輪詢：每 0.3 秒檢查 URL 是否離開 `/users/sign_in`，最多等待 10 秒
5. 登入完成後，若停留在首頁/使用者頁面，自動跳轉至 `back_to` 目標

**觸發時機**：主迴圈以 `is_kktix_login_page()` 判定登入頁時，以及 `nodriver_goto_homepage()` 中自動將首頁改為 `CONST_KKTIX_SIGN_IN_URL`。

該判定是登入頁的唯一真相源，涵蓋 kktix.com 與 kktix.cc 兩個網域，也接受不帶 query
string 的裸登入 URL（session 過期時 KKTIX 會導向這種）。過去五處各自手寫字串比對，
釘死 scheme 與 host 的漏掉 kktix.cc，要求結尾 `?` 的漏掉裸 URL。

**實作位置**：`src/platforms/kktix.py`（nodriver_kktix_signin）

#### 登入前置關卡（三道，皆早於填表）

登入路徑上有三個會讓「帳密沒被填寫」的關卡，全都不是帳密本身的問題：

| 關卡 | 偵測 | 行為 |
|------|------|------|
| Cloudflare 等候室 | `nodriver_kktix_check_queue_page`（`#cf-time`）| 直接返回不填表。頁面會自我刷新，**禁止手動 reload** |
| 訪客彈出視窗「立刻成為 KKTIX 會員」| `nodriver_kktix_check_guest_modal`（`#guestModal`）| 點 `button[data-dismiss="modal"]` 關閉 |
| 排隊後掉成訪客 session | `nodriver_kktix_redirect_to_signin_if_guest`（`li.not-signed-in:not(.hidden)`）| 導回 sign_in 頁，跳過本輪 |

第四道是 **Cloudflare Turnstile**，它現在由登入流程自己處理。

主迴圈用 `is_kktix_login_page()` 把這頁排除在 Cloudflare 偵測之外（比照 Cityline
登入頁）：那裡的 Turnstile 屬於登入表單，不是全頁阻擋，讓通用處理器插手會在填完
帳密與送出之間把 widget 消耗掉。

`nodriver_kktix_signin` 因此承接三件事：

| 時機 | 行為 |
|------|------|
| 找不到 `#user_login` | 先跑 `detect_cloudflare_challenge`；是挑戰就處理一次再返回，讓下一輪重進 |
| 送出前 | `_ensure_kktix_turnstile_token` 確認 token 到手，拿不到就**不送出**（見下） |
| 輪詢中途 | 仍停在登入頁且無錯誤訊息時，清一次 Cloudflare 中繼頁 |

送出後若頁面停在 `/users/sign_in` 不動，log 會是
`[KKTIX SIGNIN] Login timeout after 10s; 0/33 URL checks failed`
（`0/33` 表示 websocket 正常，純粹是頁面沒跳轉）。

#### 送出按鈕的選擇器降級鏈

送出按鈕曾以中文 `value="登入"` 繫結，非繁中 locale 會靜默失敗（找不到就什麼都不做，也不留 log）。
現改為依序嘗試：

```
form#new_user input[type="submit"]
form[action*="sign_in"] input[type="submit"]
input[type="submit"][value="登入"]
button[type="submit"]
```

命中後**用 CDP 原生點擊座標**，不用 `btn.click()`：附在這張表單上的 Cloudflare
腳本會把「頁面有沒有收到真實輸入」納入評分，而腳本點擊的 `isTrusted` 是 false。

座標取自 `getBoundingClientRect`，但取之前先 `scrollIntoView`，並檢查中心點確實落在
viewport 內。按鈕在摺線以下時 rect 仍會回傳值，對那個座標派送滑鼠事件會點到別的
元素——此時降級為腳本點擊，log 記 `Submit clicked via script`；正常路徑記
`Submit clicked via CDP at (x, y)`。全部落空才提前返回，不對註定失敗的表單空等。

#### 診斷輸出的語意

| 訊息 | 意義 |
|------|------|
| `#user_login not found; page may be a queue room or already signed in` | 欄位不存在，且已排除 Cloudflare（那條會先印 `A Cloudflare challenge is covering the login form`）。舊版此處靜默跳過，看起來就像「不填帳密」|
| `Turnstile needs a click` / `Turnstile token acquired (len=N)` | 送出前的 token 取得過程 |
| `No Turnstile token; not submitting this round` | 拿不到 token，這輪不送出（見下） |
| `Login failed: <平台訊息>` | 平台回報登入失敗，立即退出不等滿逾時 |
| `Holding off after a login failure: <訊息>` | 冷卻中，本輪直接返回 |
| `URL check failed (attempt N/33): ...` | 輪詢第一次失敗（只印一次，避免洗版）|
| `Login timeout after 10s; X/33 URL checks failed, last error: ...` | 逾時彙總。`X=0` 代表連線正常、純粹沒跳轉；`X` 接近 33 代表 websocket 有問題 |

#### 兩道不送出的閘門

**沒有 Turnstile token 就不送出**。帶著空 token 的表單伺服器一定拒絕，等於白費一次
登入嘗試，還多一次帳密曝險。拿不到就直接返回，主迴圈下一輪會因 URL 未變而重進。

**登入失敗後冷卻 60 秒**。帳密錯誤不會自己好，而主迴圈在 URL 停在登入頁時每一輪都
會重新進入這個函式——沒有冷卻就會變成對 KKTIX 連續送出錯誤帳密。

失敗訊息從 `.alert.alert-danger`、`#flash_alert`、`.flash-alert`、`.alert-error`
依序找。**這幾個選擇器尚未經真實失敗頁驗證**（要故意打錯密碼才拿得到那份 DOM），
所以邏輯寫成 best-effort：查無訊息就照常繼續等待，選擇器猜錯的後果是回到舊行為，
絕不會把「沒找到訊息」誤判成失敗。

#### 帳號啟用門檻

`is_kktix_account_configured()` 是「帳號是否已設定」的**唯一判定**（去空白後非空）。

過去三處各判各的：主迴圈用 `> 0` 決定要不要把首頁改寫成登入頁，
`nodriver_kktix_signin` 用 `> 4` 決定要不要填表，訪客導回用 `<= 4`。
1–4 字的帳號因此會被送到一個永遠不會被填寫的登入頁，表現就是 bot 停在登入畫面不動。
新增呼叫點時務必沿用此函式，不要重新寫長度判斷。

### FamiTicket

`nodriver_fami_login()` 處理全家售票登入：

1. 檢查帳號 (`#usr_act`) 與密碼 (`#usr_pwd`) 欄位是否已有值
2. 使用 ZenDriver `send_keys` 填寫（非 JS 直接指派，模擬真人輸入）
3. 點擊 `button#btnLogin`
4. 等待 URL 變化確認登入成功（最多 10 秒）

**設定來源**：`config_dict["accounts"]["fami_account"]` / `fami_password`
**實作位置**：`src/platforms/famiticket.py`（nodriver_fami_login）

### KHAM / ticket.com.tw

`nodriver_kham_login()` 處理 KHAM 系列登入，特點是需要 OCR 驗證碼：

1. 填寫 `#ACCOUNT`（帳號）與密碼欄位
2. 使用專案內建的 OCR 模組（`ocr_engine`）辨識驗證碼圖片
3. 填入驗證碼並送出

驗證碼答錯時，頁面只換新圖並清空 `#CHK`，密碼欄保留原值。因此密碼欄已有值也視為已填好，`#CHK` 滿 4 碼就再按登入；同一張圖配同一個答案只送一次。`#CHK` 若已由通用 OCR（`nodriver_kham_captcha`）填好，登入流程不再重複辨識。細節見 `docs/04-implementation/platform-examples/kham-reference.md`「登入頁驗證碼重試」。

**實作位置**：`src/platforms/kham.py`（nodriver_kham_login）

### UDN（登入彈窗）

UDN 每一頁都帶登入彈窗 `#yd_login`（`#ID`、`#password`、`#MasterLogin_CHK`），由 `nodriver_udn_login()` 處理。首頁與選位頁都會呼叫，每次只做一步，還沒登入就等下一輪：

1. 站方變數 `_ul` 不是 `'0'` 即為已登入
2. 彈窗沒開才呼叫 `doLoginRWD()`。每次開啟都會換一張驗證碼圖，已開啟時不可重複呼叫
3. 填入帳號密碼，已有內容的欄位不覆寫
4. 站方變數 `chkType` 為 `'1'` 時是 4 碼圖片驗證碼：OCR 辨識 `#masterlogin_chk_pic`，讀到的不是 4 碼就換一張圖，是 4 碼才填入並呼叫 `doLogin()`
5. `chkType` 為 `'2'` 時是 reCAPTCHA：程式只勾選方塊，圖片題與登入由使用者完成

驗證碼答錯最多送出 5 次（`CONST_UDN_LOGIN_MAX_TRIES`）。帳號或密碼錯誤等其他拒絕只送一次就停止自動登入，避免鎖帳號。沒開 OCR，或使用者已在驗證碼欄打字時，程式不填也不送出。

> 尚未用真實帳號測試，OCR 對 UDN 驗證碼的準確率也還沒量過。

**設定來源**：`config_dict["accounts"]["udn_account"]` / `udn_password`
**實作位置**：`src/platforms/kham.py`（nodriver_udn_login）

### 中職售票（登入彈窗）

中職三隊售票網是寬宏 UTK 系統的 RWD 新版，每一頁都帶登入彈窗（`#MASTER_ACCOUNT`、`#MASTER_PASSWORD`、`#MASTER_CHK`），不走 `nodriver_kham_login()`。Cookie 沒填或注入後仍是訪客時，`nodriver_utk_rwd_ensure_login()` 改用 `nodriver_utk_rwd_login()`：

1. 關閉前一次驗證碼錯誤的對話方塊，點 `#userbutton` 開啟彈窗並載入驗證碼圖 `#master_chk_pic`
2. OCR 辨識驗證碼；讀到的不是 4 碼就換一張圖，本次不送出、不計次
3. 填入帳號、密碼、驗證碼，呼叫站方的 `doMasterLogin()`
4. 每個站台最多送出 5 次、間隔 3 秒（`CONST_UTK_RWD_LOGIN_MAX_TRIES`、`CONST_UTK_RWD_LOGIN_RETRY_SEC`），避免密碼錯誤時鎖帳號

沒開 OCR 時只填帳號密碼，驗證碼與登入由使用者完成，之後不再覆寫彈窗。自動登入停止後訪客仍可瀏覽，但下單頁（UTK0205、UTK0202、UTK0201_001）會停住等手動登入。帳號是身分證或護照號碼，log 不記任何片段。

> 尚未真站實測（開發時季後無賽事）。

**設定來源**：`config_dict["accounts"]["cpbl_account"]` / `cpbl_password`
**實作位置**：`src/platforms/kham.py`（nodriver_utk_rwd_ensure_login、nodriver_utk_rwd_login）

### Cityline

`nodriver_cityline_login()` 採用半自動策略：

1. 自動填寫 Email 至 `input[type="text"]`
2. 提示使用者手動輸入密碼與驗證碼
3. 監控登入按鈕（`button.login-btn.submit-btn`）的 `disabled` 屬性
4. 按鈕啟用後自動點擊送出

**實作位置**：`src/platforms/cityline.py`（nodriver_cityline_login）

### TicketPlus

`nodriver_ticketplus_account_auto_fill()` 的流程：

帳號和密碼都有填才會自動登入，由 `is_ticketplus_account_configured()` 統一判定。任一欄空白時，程式直接開活動頁，由使用者手動登入。

1. 檢查 Cookie 中是否已有 `user` Cookie（`nodriver_ticketplus_is_signin()`）
2. 若未登入，點擊帳號圖示開啟登入表單
3. 等登入視窗的欄位與區碼出現（最多 3 秒），再由 `nodriver_ticketplus_account_sign_in()` 填寫帳密
4. 登入視窗有驗證碼時（2026-12 起），`_ticketplus_read_captcha()` 直接從 SVG 的筆畫讀出 4 個字母並填入，不經過 OCR 模型。「OCR」關閉或讀不出來時，由使用者自行輸入
5. 區碼為 `+886` 時自動送出；其他區碼或讀不到區碼時只填寫，由使用者自行按登入
6. 驗證碼錯誤時換新圖重試，最多送出 5 次。帳號密碼錯誤時只送一次就停下，避免帳號被鎖

未登入時開購票頁，網站會退回活動頁並跳出登入視窗。`_ticketplus_handle_login_dialog()` 在視窗開著時讓主迴圈停住：能自動登入就在視窗裡登入，否則等使用者手動登入，不再重開購票頁。

**實作位置**：`src/platforms/ticketplus.py`（nodriver_ticketplus_is_signin、nodriver_ticketplus_account_auto_fill）

---

## Facebook OAuth

`nodriver_facebook_login()` 處理透過 Facebook 登入的平台（如 Cityline）：

1. 填寫 `#email`（帳號）與 `#pass`（密碼）
2. 模擬 Enter 鍵送出（使用 CDP `input_.dispatch_key_event`）
3. 等待 2 秒供 OAuth 跳轉完成

**觸發時機**：主迴圈偵測到 URL 為 `https://www.facebook.com/login.php?` 時。

**實作位置**：`src/platforms/facebook.py`（nodriver_facebook_login）

---

## 首頁導向與認證整合

`nodriver_goto_homepage()` 是認證的統一入口，負責將各平台導向正確的登入 URL：

| 平台 | 觸發條件 | 登入 URL 常數 |
|------|---------|--------------|
| KKTIX | `kktix.c` in homepage + 有帳號 | `CONST_KKTIX_SIGN_IN_URL` |
| FamiTicket | `famiticket.com` + 有帳號 | `CONST_FAMI_SIGN_IN_URL` |
| KHAM | `kham.com` + 有帳號 | `CONST_KHAM_SIGN_IN_URL` |
| ticket.com.tw | `ticket.com.tw` + 有帳號 | `CONST_TICKET_SIGN_IN_URL` |
| UDN | `udnfunlife.com` + 有帳號 | `CONST_UDN_SIGN_IN_URL` |
| URBTIX | `urbtix.hk` + 有帳號 | `CONST_URBTIX_SIGN_IN_URL` |
| Cityline | `cityline.com` + 有帳號 | `CONST_CITYLINE_SIGN_IN_URL` |
| HKTicketing | `hkticketing.com` + 有帳號 | Type01/Type02 兩種 |
| TicketPlus | `ticketplus.com.tw` + 有帳號 | 導向首頁 `ticketplus.com.tw/` |

中職售票不在此表：不另導向登入頁，Cookie 與登入彈窗都在 `nodriver_kham_main()` 進場時處理（見上方兩節）。

---

## 相關檔案

| 檔案 | 說明 |
|------|------|
| `src/nodriver_tixcraft.py` | 認證統一入口（`nodriver_goto_homepage`、Cookie 注入、登入 URL 常數） |
| `src/platforms/*.py` | 各平台登入函式（`nodriver_kktix_signin`、`nodriver_ibon_login` 等） |
| `src/settings.py` | 帳號欄位定義（`get_default_config` 中的 `accounts` 區塊） |

---

## 故障排除

### Cookie 認證失敗
**症狀**：Cookie 注入後仍被要求登入
**原因**：Cookie 過期、格式錯誤、或平台更新了 Cookie 名稱
**解法**：重新從瀏覽器取得最新 Cookie 值，確認 Cookie 名稱與網域正確

### 中職售票填了 Cookie 仍未登入
**症狀**：log 出現 `[CPBL COOKIE] 中職售票 Cookie has no cookie for <網域>`，或 `Logged in after cookie: False`
**原因**：貼上的 Cookie 不屬於目前站台（例如開中信兄弟網站卻貼了味全龍 Cookie），或已過期
**解法**：在要搶票的那一站登入後，從 Request Headers 重新複製整串 Cookie

### 帳號密碼登入失敗
**症狀**：帳密填寫後頁面無反應或提示錯誤
**原因**：帳密錯誤、帳號鎖定、驗證碼辨識失敗
**解法**：先手動登入確認帳號狀態，檢查 OCR 模型準確率

### KKTIX 看起來沒有自動填入帳密
**症狀**：畫面停在登入頁，帳密欄位是空的，log 只有 `nodriver_kktix_signin:` 一行
**原因**：多數情況不是填寫失敗，而是根本沒走到填寫——見上方「登入前置關卡」三道。
先看 log 有沒有 `#user_login not found`（欄位不存在）或 `No clickable submit button found`（按鈕沒找到）。
**解法**：確認是否卡在 CF 等候室或 challenge；帳號長度 1–4 字者請確認已升級至含
`is_kktix_account_configured` 的版本

### Bot 不動也不結束，log 只有 [URL DIAG] empty url 反覆出現
**症狀**：畫面停住，終端機每 2 秒印一次 `[URL DIAG] empty url, skipping dispatch`，
且 `silent_ws_errors` 持續增加
**原因**：CDP websocket 已中斷。`no close frame received or sent` 原本被歸類為正常關閉而靜默，
主迴圈取不到 URL 就跳過所有平台分派，形成既不工作也不退出的空轉
**解法**：連續 15 次後會出現 `[URL ERROR] Browser connection lost`，依提示關閉瀏覽器並重啟程式。
細節見 `12-error-handling.md`

### tour.ibon.com.tw 登入異常
**症狀**：Cookie 注入成功但 tour.ibon 頁面仍未登入
**原因**：未先存取 ticket.ibon.com.tw 完成 OAuth
**解法**：確認 `nodriver_goto_homepage()` 中的 tour.ibon 特殊處理流程正確執行
