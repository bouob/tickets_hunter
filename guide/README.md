# Tickets Hunter 使用者手冊

> **返回主頁** → [README.md](../README.md)

---

## 選擇您的使用方式

### 一般使用者（推薦）

**使用執行檔版本，無需安裝 Python**

1. **[安裝與首次執行](installation.md)** - 完整圖文教學
   - 下載與解壓縮
   - 首次設定流程
   - 開始搶票

### macOS 使用者

**下載 macOS 版，或自行打包**

1. **[macOS 使用指南](macos.md)** - 下載、執行與自行打包
   - 下載官方 Apple Silicon 版
   - 解除 Gatekeeper 限制
   - 想改程式碼者自行打包（僅 Apple Silicon，Intel Mac 不支援）

### 開發者 / 進階使用者

**使用 Python 原始碼，可自訂功能**

1. **[快速入門指南](quick-start.md)** - 5 分鐘快速設定
   - 環境需求與安裝
   - 執行設定介面
   - 開始搶票

> 想了解內部架構或參與開發？開發文件在 [docs/](../docs/)（內容較技術性，一般使用者不需閱讀）。

---

## 所有使用者必讀

### 核心概念

| 文件 | 說明 | 建議閱讀時機 |
|------|------|--------------|
| **[關鍵字與回退機制](keyword-mechanism.md)** | 深入理解搶票邏輯 | 設定關鍵字前 |
| **[ibon 等候室常見問題](ibon-queue-it-faq.md)** | 等候室排隊機制與注意事項 | 搶 ibon 票前 |

### 進階參考

| 文件 | 說明 | 建議閱讀時機 |
|------|------|--------------|
| **[詳細設定說明](settings-guide.md)** | settings.json 完整欄位參考 | 需要微調設定時 |

---

## 常見問題快速導覽

### 關鍵字設定相關

- **日期關鍵字怎麼設？** → [關鍵字機制 - 日期關鍵字](keyword-mechanism.md#日期關鍵字機制)
- **區域關鍵字怎麼設？** → [關鍵字機制 - 區域關鍵字](keyword-mechanism.md#區域關鍵字機制)
- **AND 邏輯是什麼？** → [關鍵字機制 - AND 邏輯](keyword-mechanism.md#q2-多組關鍵字是-and-還是-or)
- **回退機制怎麼運作？** → [關鍵字機制 - 回退機制](keyword-mechanism.md#自動回退策略)

### 設定相關

- **搶票中可以改設定嗎？** → [設定說明 - 即時修改設定](settings-guide.md#搶票中即時修改設定)
- **驗證碼怎麼處理？** → [設定說明 - OCR 設定](settings-guide.md#驗證碼設定)
- **票數怎麼設定？** → [設定說明 - 張數](settings-guide.md#門票張數ticket_number)
- **Cookie 登入怎麼用？** → [設定說明 - Cookie 設定](settings-guide.md#cookie-設定快速登入)

### ibon 等候室相關

- **提前進等候室有用嗎？** → [ibon 等候室 FAQ](ibon-queue-it-faq.md#q-提前進等候室會排比較前面嗎)
- **排隊時需要做什麼？** → [ibon 等候室 FAQ](ibon-queue-it-faq.md#q-排隊的時候需要做什麼嗎)
- **會不會被踢出去？** → [ibon 等候室 FAQ](ibon-queue-it-faq.md#q-排到一半會被踢出去嗎)

---

## 文件架構

```
guide/
├── README.md              ← 您在這裡（入口頁）
├── installation.md        ← 執行檔版本教學
├── quick-start.md         ← Python 版本教學
├── keyword-mechanism.md   ← 關鍵字機制詳解
├── ibon-queue-it-faq.md   ← ibon 等候室常見問題
└── settings-guide.md      ← 完整設定參考
```

---

## 需要更多協助？

- **Discord 社群**：[加入討論](https://discord.gg/GCE5s6W6dV)
- **回報 Bug**：[GitHub Issues](https://github.com/bouob/tickets_hunter/issues/new?template=bug_report.md)
- **功能建議**：[Feature Request](https://github.com/bouob/tickets_hunter/issues/new?template=feature_request.md)
