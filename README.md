# Tickets Hunter 搶票機器人 🎫

[![GitHub release](https://img.shields.io/github/v/release/bouob/tickets_hunter?style=flat-square)](https://github.com/bouob/tickets_hunter/releases)

開放原始碼的多平台搶票自動化系統，支援台灣及海外主要票務網站。

**📖 前言**：原專案 MaxBot（max32002/tixcraft_bot）已停止更新，本專案為後續延伸產品。

**🎯 目標**：讓一般民眾與代購黃牛有相同的起跑線，用魔法對抗魔法；各位都能順利搶到大巨蛋棒球票！

**🚨 嚴正警告**：使用本程式當黃牛或有任何加價轉售牟利行為，本人代表各粉絲祝福您，**早生貴子胎胎都三胞胎**！本程式僅供個人合法使用，嚴禁商業牟利。

> **⚖️ 使用前必讀**：本軟體僅供教育研究用途，使用者需自行承擔法律責任。台灣地區禁止用於文化創意產業發展法涵蓋之票券（演唱會、戲劇、展覽等）；體育賽事票券與鐵路車票另有加價轉售罰鍰與不正方式購票的刑責。完整條文與適用範圍見[法律聲明](#️-法律聲明)。

---

## 🚀 快速開始

| 使用方式 | 適用對象 | 教學連結 |
|----------|----------|----------|
| **🟢 Windows 執行檔** | 一般使用者（推薦） | [安裝與首次執行](guide/installation.md) |
| **🍎 macOS 版** | Apple Silicon Mac | [macOS 使用指南](guide/macos.md)（首次需解除 Gatekeeper 限制） |
| **🔴 Python 原始碼** | 開發者、進階使用者 | [快速入門指南](guide/quick-start.md)（含 Python 版本需求） |

### 最簡步驟

**Windows 執行檔**：[下載最新版](https://github.com/bouob/tickets_hunter/releases/latest) → 解壓縮 → 雙擊 `settings.exe` → 設定 → 搶票

**Python 原始碼**：`pip install -r requirement.txt` → `python src/settings.py` → 設定 → 搶票

### 📚 使用者手冊

所有教學文件的入口是[使用者手冊](guide/README.md)，設定前建議先看：

| 文件 | 說明 | 適用對象 |
|------|------|----------|
| [關鍵字與回退機制](guide/keyword-mechanism.md) | 深入理解搶票邏輯 | 所有使用者 |
| [詳細設定說明](guide/settings-guide.md) | settings.json 完整欄位參考 | 進階使用者 |
| [ibon Queue-IT 常見問題](guide/ibon-queue-it-faq.md) | ibon 虛擬等候室排隊說明 | ibon 使用者 |

---

## 🎪 平台支援狀態

| 地區 | 支援平台 |
|------|----------|
| 🇹🇼 台灣 | 拓元 TixCraft、添翼 Teamear、獨立音樂 Indievox、KKTIX、遠大 TicketPlus、ibon、寬宏 KHAM、年代售票、UDN 售票網、全網 FamiTicket、FANSI GO、FunOne |
| 🌏 海外 | Ticketmaster SG、Cityline 買飛、HKTicketing 快達票、澳門銀河、Ticketek |

🧪 **已支援、尚未真站實測**：中職售票（中信兄弟、味全龍、富邦悍將）與同系統的籃球隊售票（中信特攻、富邦勇士）、Ticketmaster PH（選張數頁未驗證）

---

## ⚖️ 法律聲明

**🚨 重要提醒**：本軟體僅供教育研究用途，使用者需自行承擔法律責任。

<details>
<summary><code><b>詳細法律聲明</b>（點擊展開）</code></summary>

作者沒有意圖要他人購得的票券進行加價轉售或使用在違法事情上。使用此程式即表示您同意[法律聲明](https://github.com/bouob/tickets_hunter/blob/main/LEGAL_NOTICE.md)。

**📍 台灣地區重要法規告知**：

<details>
<summary><code><b>🚨 文化創意產業發展法第10-1條</b>（點擊展開檢視完整條文）</code></summary>

**第 10-1 條** （[法規來源](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=H0170075&flno=10-1)）

政府應致力於保障民眾近用文化創意活動之權益，確保藝文表演票券正常流通。

**第二項**：將藝文表演票券以超過票面金額或定價販售者，按票券張數，由主管機關處票面金額或定價之十倍至五十倍罰鍰。

**第三項**：**以虛偽資料或其他不正方式，利用電腦或其他相關設備購買藝文表演票券，取得訂票或取票憑證者，處三年以下有期徒刑，或科或併科新臺幣三百萬元以下罰金。**

第四項：主管機關為調查或取締前二項違規事實，得洽請警察機關派員協助。

第五項：主管機關對於檢舉查獲第二項、第三項規定之行為，除應對檢舉人身分資料嚴守秘密外，並得酌予獎勵。對於檢舉人身分資料之保密，於訴訟程序，亦同。

第六項：前項主管機關受理檢舉案件之管轄、處理期間、保密、檢舉人獎勵及其他應遵行事項之辦法，由中央主管機關定之。

</details>

<details>
<summary><code><b>🚨 運動產業發展條例第24-1條</b>（點擊展開檢視完整條文）</code></summary>

**第 24-1 條** （[法規來源](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=H0120056&flno=24-1)）

政府應致力於保障民眾觀賞運動賽事或活動之權益，確保運動賽事或活動票券正常流通。

**第二項**：將公開販售之運動賽事或活動票券，以超過票面金額或將該運動賽事或活動無票面金額票券定價販售者，按票券張數，由主管機關處每張票面金額或無票面金額票券區域對照所應販售票面金額之十倍至五十倍罰鍰。將全面或部分免費入場之運動賽事或活動免費票券定價販售者，按票券張數，由主管機關處每張票券新臺幣一萬八千元以下罰鍰。

**第三項**：**以虛偽資料或其他不正方式，利用電腦或其他相關設備購買運動賽事或活動票券，取得訂票或取票憑證者，處三年以下有期徒刑，或科或併科新臺幣三百萬元以下罰金。**

第四項：主管機關為調查或取締前二項違規事實，得洽請警察機關派員協助。

第五項：主管機關對於檢舉查獲第二項、第三項規定之行為，除應對檢舉人身分資料嚴守秘密外，並得酌予獎勵。對於檢舉人身分資料之保密，於訴訟程序，亦同。

第六項：前項主管機關受理檢舉案件之管轄、處理期間、保密、檢舉人獎勵及其他應遵行事項之辦法，由中央主管機關定之。

</details>

<details>
<summary><code><b>🚨 鐵路法第65條</b>（點擊展開檢視完整條文）</code></summary>

**第 65 條** （[法規來源](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=K0030001&flno=65)）

車票加價出售或換取不正利益圖利者，按車票張數，處其運價之十倍至五十倍罰鍰。加價出售取票憑證圖利者，亦同。

**第二項**：**以不正方法將虛偽資料或不正指令輸入電腦或其相關設備而購買車票、取得訂票或取票憑證者，處五年以下有期徒刑或科或併科新臺幣三百萬元以下罰金。**

</details>

**⚠️ 台灣地區適用範圍說明**：

**❌ 禁止用於文創法涵蓋之文化創意產業票券**：
- 🎭 **音樂及表演藝術**：演唱會、音樂劇、舞台劇、戲劇、舞蹈表演等
- 🎨 **視覺藝術**：美術展覽、藝術博覽會等
- 🏛️ **文化資產應用及展演設施**：博物館、展覽館特展等
- 🎬 **電影產業**：電影首映會、影展等
- 🎵 **流行音樂及文化內容**：演唱會、音樂節等
- 📺 **廣播電視產業**：電視節目錄製、廣播活動等
- 🎪 **創意生活產業**：文創市集、藝術節慶等
- 📱 **數位內容產業**：遊戲展、動漫展等
- 其他文創法第3條所列15項產業相關活動

**✅ 適用範圍**：
- 🏀 **體育競技**：職棒、職籃、桌球、網球、足球等純體育賽事（受運動產業發展條例第24-1條規範）
- 🚌 **交通運輸**：高鐵、台鐵、客運、捷運等交通票券（高鐵、台鐵車票受鐵路法第65條規範）
- ✈️ **旅遊服務**：機票、飯店、遊樂園等旅遊票券
- 🏢 **商業活動**：商展、會議、講座等非文創商業活動
- 🌍 **海外活動**：非台灣地區舉辦之各類活動票券

**🚨 列在適用範圍不代表免責**：體育賽事票券與鐵路車票同樣禁止加價轉售，以虛偽資料或不正方式利用電腦購票另有刑責。使用前請先閱讀上方條文，並自行確認行為合法。

**使用原則**：
- 勿以身試法，了解當地法規
- 不得用於商業牟利或惡意囤票
- 尊重售票平台使用條款

</details>

---

## 💬 需要協助或回報問題

- 💬 [加入 Discord 社群](https://discord.gg/GCE5s6W6dV) - 即時討論、問答交流、經驗分享
- 🔍 [檢視已知問題](https://github.com/bouob/tickets_hunter/issues?q=is%3Aissue) - 搜尋是否有人遇到相同問題
- 🐛 [回報 Bug](https://github.com/bouob/tickets_hunter/issues/new?template=bug_report.md) - 確定是程式錯誤請開 Issue
- 🚀 [提出新功能建議](https://github.com/bouob/tickets_hunter/issues/new?template=feature_request.md) - 想要新功能請點這裡
- 📝 [更新紀錄](CHANGELOG.md) - 檢視版本更新歷史

---

## 🤖 AI 輔助開發

本專案是一項 AI 輔助軟體工程實驗：主要以自然語言指令與 AI 協作開發、除錯與維護，不手寫任何程式碼。從架構設計、功能實作到 PR 審查，皆由 AI 協助完成。

> **🔬 對 AI 開發有興趣？** 歡迎 Fork 本專案，用不同的 AI / LLM 工具開發與研究學習，探索各種 AI 輔助開發的可能性！

---

## 🏗️ 專案架構

```
tickets_hunter/
├── src/
│   ├── nodriver_tixcraft.py    # 主迴圈與 URL 路由（搶票引擎入口）
│   ├── nodriver_common.py      # 共用瀏覽器基礎設施（DOM 工具、暫停、Cloudflare）
│   ├── util.py                 # 共用工具函式（文字比對、關鍵字解析、DebugLogger）
│   ├── settings.py             # 設定綱要與網頁設定介面
│   ├── chrome_downloader.py    # 自動下載 Chrome
│   ├── NonBrowser.py           # 不經瀏覽器取得驗證碼圖片
│   ├── platforms/              # 各平台獨立模組
│   ├── www/                    # 設定介面前端
│   └── assets/                 # 驗證碼模型、音效、圖示
├── guide/                      # 使用者手冊
├── docs/                       # 技術文件
├── build_scripts/              # 打包腳本
├── AGENTS.md                   # AI 編碼工具與貢獻者的專案規則
├── CONTRIBUTING.md             # 貢獻指南
├── CHANGELOG.md                # 更新紀錄
├── LEGAL_NOTICE.md             # 法律聲明
├── LICENSE                     # 授權條款
└── requirement.txt             # Python 相依套件
```

設定檔 `src/settings.json` 在執行後產生，不納入版本控制。各平台對應的模組見 [AGENTS.md](AGENTS.md)，技術文件索引見 [docs/](docs/README.md)，想參與開發請先看[貢獻指南](CONTRIBUTING.md)。

---

## ⭐ Star History

<a href="https://www.star-history.com/#bouob/tickets_hunter&type=date&legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=bouob/tickets_hunter&type=Date&theme=dark&legend=top-left" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=bouob/tickets_hunter&type=Date&legend=top-left" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=bouob/tickets_hunter&type=Date&legend=top-left" />
  </picture>
</a>

![Alt](https://repobeats.axiom.co/api/embed/26c8cdbc93817a90a4a12b0cc0b79bc0dc3459fd.svg "Repobeats analytics image")

---

## 📄 授權條款

本專案採用 [GNU GPL v3.0](LICENSE) 授權。使用時請遵守：
- 保持開放原始碼授權條款
- 標註原作者資訊
- 不得用於商業牟利

**祝您搶票成功！** 🎉
