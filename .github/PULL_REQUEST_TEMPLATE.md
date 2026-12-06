## 相關 Issue（必填）

> ⚠️ 本專案採「**先開 Issue 再開 PR**」流程。未連結 Issue 的 PR 不會進入審查。
> 請把下面的 `#` 補上編號，並確認該 Issue 已寫明**問題、調查過程、調查結果**。
> 流程說明見 [CONTRIBUTING.md](https://github.com/bouob/tickets_hunter/blob/main/CONTRIBUTING.md#1-先開-issue必要步驟)。

Closes #

<!-- 若這個 PR 只處理該 Issue 的一部分，把上面那行改成 Refs #編號 -->

## 變更摘要

<!-- 簡述這個 PR 做了什麼，以及為何採用 Issue 中的這個修法 -->


## 變更類型

- [ ] ✨ 新功能 (feat)
- [ ] 🐛 Bug 修復 (fix)
- [ ] ♻️ 重構 (refactor)
- [ ] 📝 文件更新 (docs)
- [ ] 🔧 維護 (chore)

## 影響平台

**台灣**
- [ ] TixCraft / TicketMaster / Teamear / Indievox
- [ ] KKTIX
- [ ] iBon / 年代售票
- [ ] TicketPlus
- [ ] FamiTicket
- [ ] 寬宏售票（KHAM）
- [ ] FANSI GO
- [ ] FunOne

**海外**
- [ ] Cityline 買飛
- [ ] HKTicketing 快達票

**通用**
- [ ] 跨平台共用功能（nodriver_common / util / settings）

## 驗證證據（必填）

<!-- 寫明實際跑過的情境，維護者據此判斷要不要再測一次 -->

- 平台與活動類型（例：寬宏、自行選位場次）：
- 走到哪一頁（例：選完區域，停在填寫資料頁）：
- `python .github/scripts/pr_checks.py` 的最後一行：
- 使用的 AI 工具（選填）：

## 檢查清單

- [ ] 上方已填入 Issue 編號（`Closes #` 或 `Refs #`）
- [ ] 該 Issue 已記錄問題描述、調查過程、調查結果（根因）
- [ ] 本 PR 的修改範圍與 Issue 的「建議修法」一致，未夾帶無關變更
- [ ] 已在真實活動頁測試，並填寫上方「驗證證據」
- [ ] `python .github/scripts/pr_checks.py` 沒有 ERROR
- [ ] 無敏感資訊（密碼、Cookie、API key）
- [ ] `.py` 檔案中沒有使用 emoji
