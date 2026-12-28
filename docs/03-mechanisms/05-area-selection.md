# 機制 05：區域選擇 (Stage 5)

**文件說明**：詳細說明搶票系統的區域選擇機制、座位區域比對與自動選擇策略
**最後更新**：2026-12-26

---

## 概述

**目的**：從可用座位區域列表中選擇目標區域
**輸入**：區域關鍵字（支援 AND 邏輯）+ 選擇模式 + 排除關鍵字
**輸出**：選定的座位區域 + 點擊區域按鈕
**關鍵技術**：
- **Early Return Pattern**（早期返回模式）：優先順序驅動的關鍵字比對
- **Batch Candidate Fetch**（批次候選資料擷取）：先擷取所有區域文字與狀態，再在本機配對
- **Conditional Fallback**（條件回退）：智慧回退機制
- **keyword_exclude**（排除關鍵字）：過濾不想要的區域
- **Ticket Availability Check**（票數檢查）：確保座位數量足夠

---

## 核心流程（標準模式）

```
┌─────────────────────────────────────────────────────────────┐
│ 1. 取得所有可用區域列表                                      │
│    ├─ 批次擷取文字/狀態（TixCraft, KKTIX）                  │
│    ├─ 標準 DOM 查詢（TicketPlus, KHAM）                     │
│    └─ DOMSnapshot 平坦化（iBon - closed Shadow DOM）        │
└─────────────────────────────────────────────────────────────┘
                             ↓
┌─────────────────────────────────────────────────────────────┐
│ 2. 過濾不可用選項                                           │
│    ├─ Disabled 按鈕                                         │
│    ├─ 排除關鍵字（keyword_exclude）                        │
│    │   └─ 輪椅區、身障區、視線不完整、Restricted View      │
│    └─ 票數不足選項（ticket_number 檢查）                   │
└─────────────────────────────────────────────────────────────┘
                             ↓
┌─────────────────────────────────────────────────────────────┐
│ 3. 關鍵字優先匹配（Early Return Pattern）                   │
│    ├─ 嘗試關鍵字 #1 → 成功？[是] → 立即停止 ✓              │
│    ├─ 嘗試關鍵字 #2 → 成功？[是] → 立即停止 ✓              │
│    ├─ 嘗試關鍵字 #3 → 成功？[是] → 立即停止 ✓              │
│    └─ 所有關鍵字失敗 → 觸發條件回退 ↓                       │
└─────────────────────────────────────────────────────────────┘
                             ↓
┌─────────────────────────────────────────────────────────────┐
│ 4. 條件回退機制（Feature 003）                              │
│    ├─ [area_auto_fallback = true]  → 使用 auto_select_mode │
│    │   ├─ "from top to bottom" → 選第一個                  │
│    │   ├─ "from bottom to top" → 選最後一個                │
│    │   ├─ "center" → 選中間                                │
│    │   └─ "random" → 隨機選擇                              │
│    └─ [area_auto_fallback = false] → 等待手動介入（嚴格模式）│
└─────────────────────────────────────────────────────────────┘
                             ↓
┌─────────────────────────────────────────────────────────────┐
│ 5. 點擊目標區域按鈕                                          │
│    ├─ ZenDriver: element.click()                             │
│    ├─ ZenDriver fallback: JavaScript click()                 │
│    └─ Chrome: element.click()                               │
└─────────────────────────────────────────────────────────────┘
```

---

## 關鍵程式碼片段

### 1. 批次候選資料擷取（推薦模式）

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_tixcraft_area_auto_select`)

```python
# 一次查詢取回容器與連結，文字直接讀回傳節點，兩者一定來自同一份文件。
zone_nodes = await tab.query_selector_all('.zone, .zone a')
el = next((node for node in zone_nodes if node.tag != 'a'), None)

area_list_cache = [node for node in zone_nodes if node.tag == 'a']
area_text_cache = [_read_tixcraft_area_text(link.node) for link in area_list_cache]

is_need_refresh, matched_blocks = await nodriver_get_tixcraft_target_area(
    el,
    config_dict,
    area_keyword_item,
    area_list_cache=area_list_cache,
    area_text_cache=area_text_cache,
)
```

**設計原則**：
- 對 DOM/CDP 的往返次數應與頁面掃描次數解耦，避免「掃一列、查一次 DOM、配一次」。
- 元素與文字要來自同一次讀取。分兩次讀，頁面可能在中間換掉，兩份清單就對不上（Issue #471、#472）。
- 查多個元素用 `tab.query_selector_all()`，不要用 `元素.query_selector_all()`。後者每找到一個元素就重新走訪整個容器，251 個區域要 4 秒以上，期間整個程式停住。
- 候選資料應包含文字、可用狀態、票數提示與後續操作需要的索引或元素。
- 配對、排除關鍵字、票數檢查應在 Python 端使用批次結果完成。
- KKTIX 價格列表模式同樣適用：一次擷取所有票種列，再回傳要填票數的 input index。

---

### 2. Early Return Pattern（關鍵字優先比對）

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_tixcraft_area_auto_select`)

```python
# T011: Early return pattern - iterate keywords in priority order
keyword_matched = False
for keyword_index, area_keyword_item in enumerate(area_keyword_array):
    debug.log(f"[AREA KEYWORD] Checking keyword #{keyword_index + 1}: {area_keyword_item}")

    is_need_refresh, matched_blocks = await nodriver_get_tixcraft_target_area(
        el, config_dict, area_keyword_item
    )

    if not is_need_refresh:
        # T013: Keyword matched log
        keyword_matched = True
        debug.log(f"[AREA KEYWORD] Keyword #{keyword_index + 1} matched: '{area_keyword_item}'")
        break  # Early Return - stop trying subsequent keywords

# T014: All keywords failed log
if not keyword_matched:
    debug.log(f"[AREA KEYWORD] All keywords failed to match")
```

**關鍵設計理念**：
- 關鍵字按優先順序排列（第 1 個最優先）
- 一旦比對成功，**立即停止**，不再嘗試後續關鍵字
- 避免「掃描所有關鍵字再選擇」的舊邏輯
- **T011-T014 標記**：TixCraft 的完整除錯記錄實作

---

### 3. 條件回退機制（Feature 003）

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_tixcraft_area_auto_select`)

```python
# T022-T024: NEW - Conditional fallback based on area_auto_fallback switch
is_fallback_selection = False  # Track selection type for logging
if is_need_refresh and matched_blocks is None:
    if area_auto_fallback:
        # T022: Fallback enabled - use auto_select_mode without keyword
        debug.log(f"[AREA FALLBACK] area_auto_fallback=true, triggering auto fallback")
        debug.log(f"[AREA FALLBACK] Selecting available area based on area_select_order='{auto_select_mode}'")
        is_need_refresh, matched_blocks = await nodriver_get_tixcraft_target_area(el, config_dict, "")
        is_fallback_selection = True  # Mark as fallback selection
    else:
        # T023: Fallback disabled - strict mode (no selection, but still reload)
        debug.log(f"[AREA FALLBACK] area_auto_fallback=false, fallback is disabled")
        debug.log(f"[AREA SELECT] No area selected, will reload page and retry")
        # Don't return - let reload logic execute below

# T024: Handle case when matched_blocks is empty or None (all options excluded)
if matched_blocks is None or len(matched_blocks) == 0:
    debug.log(f"[AREA FALLBACK] No available options after exclusion")
    debug.log(f"[AREA SELECT] Will reload page and retry")
```

**設計決策**：
- **預設值**：`area_auto_fallback = false`（嚴格模式）
- **嚴格模式**（false）：關鍵字失敗時**不自動選擇**，避免誤購不想要的區域
- **自動模式**（true）：關鍵字失敗時，回退到 `auto_select_mode` 選擇可用選項
- **T022-T024 標記**：完整的條件回退邏輯與記錄

---

### 4. keyword_exclude（排除關鍵字）

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_get_tixcraft_target_area`)

```python
# Filter out unwanted areas using keyword_exclude
if not row_text or util.reset_row_text_if_match_keyword_exclude(config_dict, row_text):
    debug.log(f"[AREA KEYWORD] [{area_index}] Excluded by keyword_exclude")
    continue  # Skip this area
```

**設定格式**（`settings.json`）：
```json
{
  "keyword_exclude": "\"輪椅\",\"身障\",\"身心\",\"障礙\",\"Restricted View\",\"燈柱遮蔽\",\"視線不完整\""
}
```

**用途**：
- **輪椅區/身障區**：專為身心障礙者設計的區域
- **Restricted View**：視線受限區域（柱子遮蔽）
- **燈柱遮蔽/視線不完整**：中文描述的視線問題區域

**實作細節**（`util.reset_row_text_if_match_keyword_exclude`）：
```python
def reset_row_text_if_match_keyword_exclude(config_dict, row_text):
    """Check if row_text matches any keyword_exclude patterns"""
    keyword_exclude = config_dict.get("keyword_exclude", "").strip()
    if not keyword_exclude:
        return False  # No exclusion keywords

    try:
        exclude_array = json.loads("[" + keyword_exclude + "]")
        for exclude_keyword in exclude_array:
            if exclude_keyword.lower() in row_text.lower():
                return True  # Match found - exclude this area
    except:
        pass

    return False  # No match - include this area
```

---

### 5. AND 邏輯支援（空格分隔）

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_get_tixcraft_target_area`)

```python
# Check keyword match with AND logic (space-separated)
if area_keyword_item:
    keyword_parts = area_keyword_item.split(' ')  # Split by space for AND logic

    debug.log(f"[AREA KEYWORD]   Matching AND keywords: {keyword_parts}")

    # Check each keyword individually for detailed feedback
    match_results = {}
    for kw in keyword_parts:
        formatted_kw = util.format_keyword_string(kw)
        kw_match = formatted_kw in row_text
        match_results[kw] = kw_match

        if debug.enabled:
            status = "PASS" if kw_match else "FAIL"
            debug.log(f"[AREA KEYWORD]     {status} '{kw}': {kw_match}")

    is_match = all(match_results.values())  # AND logic - ALL must match

    if debug.enabled:
        if is_match:
            debug.log(f"[AREA KEYWORD]   All AND keywords matched")
        else:
            debug.log(f"[AREA KEYWORD]   AND logic failed")

    if not is_match:
        continue  # Skip this area
```

**設定範例**：
```json
{
  "area_auto_select": {
    "area_keyword": "\"搖滾 A\",\"搖滾 B\",\"搖滾區\""  // OR 邏輯（逗號分隔）
  }
}
```

**AND 邏輯範例**（空格分隔）：
```json
{
  "area_auto_select": {
    "area_keyword": "\"搖滾 A區\",\"搖滾 B區\""  // 每組內部是 AND 邏輯
  }
}
```
解析後：
- 關鍵字 #1: `["搖滾", "A區"]` → 必須同時包含「搖滾」**且**「A區」
- 關鍵字 #2: `["搖滾", "B區"]` → 必須同時包含「搖滾」**且**「B區」

---

### 6. 票數可用性檢查

**範例來源**：TixCraft (`src/platforms/tixcraft.py:nodriver_get_tixcraft_target_area`)

```python
# Check seat availability for multiple tickets.
# TixCraft allow_less_tickets=true skips this strict area-level filter.
if config_dict["ticket_number"] > 1 and not allow_less_tickets:
    try:
        font_el = await row.query_selector('font')
        if font_el:
            font_text = await font_el.evaluate('el => el.textContent')
            if font_text:
                font_text = "@%s@" % font_text  # Wrap for exact matching

                debug.log(f"[AREA KEYWORD]   Checking seats: {font_text.strip('@')}")

                # Skip if only 1-9 seats remaining (insufficient for multiple tickets)
                SEATS_1_9 = ["@%d@" % i for i in range(1, 10)]
                if any(seat in font_text for seat in SEATS_1_9):
                    debug.log(f"[AREA KEYWORD]   Insufficient seats (need {config_dict['ticket_number']}, only {font_text.strip('@')} available)")
                    continue  # Skip this area - not enough seats
                else:
                    debug.log(f"[AREA KEYWORD]   Sufficient seats available")
    except:
        pass  # If seat check fails, assume area is available
```

**運作邏輯**：
- **ticket_number = 1**：不檢查（單張票通常都可購買）
- **ticket_number >= 2**：檢查剩餘座位數
  - 剩餘座位 < 10：**跳過此區域**（可能不足）
  - 剩餘座位 >= 10：**可選擇**（足夠）
  - 無法判斷：**預設可選擇**（允許嘗試）

**為什麼是 1-9？**
- TixCraft 在座位不足時會顯示確切數字（1-9）
- 座位充足時顯示「○」或其他符號（不是數字）
- 避免購買 2 張票時選到只剩 1 張的區域

**不足張數仍購買**：
- 預設 `tixcraft.allow_less_tickets=false`：拓元區域標示剩餘張數小於設定張數時會跳過該區域
- 開啟 `tixcraft.allow_less_tickets=true`：區域層不因剩餘張數小於設定張數而跳過，後續票券頁會選擇小於設定張數的最大可用張數
- 此設定只影響拓元、添翼、Indievox，不改變其他平台的票數不足判斷

---

### 7. 選擇模式索引計算（v2025.12.18 新增）

**使用統一的 `util.get_target_index_by_mode()` 函式**：

```python
# v2025.12.18: 使用統一的選擇模式索引計算（推薦）
import util
target_index = util.get_target_index_by_mode(len(matched_list), auto_select_mode)

# 支援的 auto_select_mode 值：
# - "from top to bottom" / "from_top_to_bottom" → index = 0（第一個）
# - "from bottom to top" / "from_bottom_to_top" → index = len-1（最後一個）
# - "center" → index = len//2（中間）
# - "random" → index = random.randint(0, len-1)（隨機）

# 範例：
matched_list = ["A區", "B區", "C區", "D區", "E區"]  # 5 個選項
index = util.get_target_index_by_mode(5, "center")  # 返回 2（C區）
```

**舊寫法（已棄用）**：
```python
# ❌ 舊寫法：每個平台自行實作重複邏輯
if auto_select_mode == "from top to bottom":
    target_index = 0
elif auto_select_mode == "from bottom to top":
    target_index = len(matched_list) - 1
# ... 重複 8 次於不同平台
```

**優勢**：
- 統一 UDN、iBon、FamiTicket 等 8 個重複實作
- 支援空格和底線兩種格式（`from top to bottom` / `from_top_to_bottom`）
- 集中維護，減少 bug 風險

---

### 8. 重繪環境下的區域點擊（Cityline 模式，v1.4 新增）

**適用情境**：頁面在選擇過程中持續重繪（售罄狀態非同步載入、主迴圈每輪重新點擊日期），配對階段抓到的 element handle 在點擊前就已失效（detached）。

**問題**：失效 handle 的 `query_selector('input[type=radio]')` 回傳 None，radio 靜默沒點 → Stage 5 回傳 False → 日期↔區域無限迴圈（Issue #367 的「跳動」現象）。

**解法**（`src/platforms/cityline.py`）：

1. **乾淨比對文字**：`_cityline_area_match_text()` 只抽取 `.price-degree`（區名）+ `.price-num`（價格）組成比對字串，不用整列文字。整列含狀態字、剩餘座位、隱藏 i18n 等雜訊，短關鍵字（如 `"GA"`、`"799"`）會誤中雜訊而選錯區，且誤中方式因活動而異。
2. **單次過濾**：`_cityline_collect_available_areas()` 一次把售罄與 `keyword_exclude` 濾掉，關鍵字比對與條件回退共用同一份乾淨候選清單——被排除的區域不可能在回退時被自動選取。
3. **live-DOM 重查點擊**：`_cityline_click_area_radio()` 在單次 `tab.evaluate` 內用乾淨文字對即時 DOM 重查該列並點擊 radio（原子操作，無 stale handle、無時間差）；失敗才回退到原 handle，找不到 radio 時明確記 log（不再靜默）。

**與標準模式的關係**：Stage 5 主流程不變——共用 `util.is_row_match_keyword()` 比對、條件回退機制、`util.get_target_item_from_matched_list()` 選擇——僅「比對文字來源」與「點擊執行」兩步為平台特有處理。其他平台頁面在選擇期間穩定，直接點擊配對階段的 handle 即可；若日後有平台出現同類重繪競態，可複用此模式。

---

## 平台實作差異

| 平台 | 選擇器型別 | Shadow DOM | 特殊處理 | 函式名稱 | 完成度 |
|------|-----------|-----------|---------|---------|--------|
| **TixCraft** | Link list | ❌ 無 | 檢查 `font` 票數資訊 | `nodriver_tixcraft_area_auto_select()` | 100% ✅ |
| **KKTIX** | Price table | ❌ 無 | 批次擷取票種列，兩階段：價格表 + 票數輸入 | `nodriver_kktix_assign_ticket_number()` | 100% ✅ |
| **iBon** | Button list | ✅ Closed | **DOMSnapshot 平坦化**策略 | `nodriver_ibon_area_auto_select()` | 100% ✅ |
| **TicketPlus** | Expansion panel | ❌ 無 | 需先展開 area 面板 | `nodriver_ticketplus_unified_select()` | 100% ✅ |
| **KHAM** | Table rows | ❌ 無 | Table mode + Seat map 雙模式；點票區前以頁面 `buyC` 確認電腦配位（#458），重試改按「更新票數」不整頁重新整理（#457） | `nodriver_kham_area_auto_select()` | 100% ✅ |
| **UDN** | Table rows | ❌ 無 | 複用 KHAM 邏輯 (`table.yd_ticketsTable`) | `nodriver_kham_area_auto_select()` | 100% ✅ |
| **Cityline** | Radio list (`div.form-check`) | ❌ 無 | 乾淨比對文字（`.price-degree`+`.price-num`）+ **live-DOM 重查點擊**（抗重繪，見片段 8） | `nodriver_cityline_area_auto_select()` | 100% ✅ |

**主要程式碼位置**：
- **TixCraft**: `src/platforms/tixcraft.py` (`nodriver_tixcraft_area_auto_select`, 主要參考範例) ⭐
- TixCraft helper: `src/platforms/tixcraft.py` (`nodriver_get_tixcraft_target_area`)
- KKTIX: `src/platforms/kktix.py` (`nodriver_kktix_travel_price_list`, `nodriver_kktix_assign_ticket_number`)
- iBon: `src/platforms/ibon.py` (`nodriver_ibon_area_auto_select`)
- KHAM / UDN: `src/platforms/kham.py`（電腦配位：`nodriver_kham_switch_to_auto_seat`；更新票數：`_kham_refresh_area_counts`，見 `docs/04-implementation/platform-examples/kham-reference.md` 特殊設計 5、6）
- Cityline: `src/platforms/cityline.py` (`nodriver_cityline_area_auto_select`, `_cityline_area_match_text`, `_cityline_collect_available_areas`, `_cityline_click_area_radio`)

---

## 實作檢查清單

- [ ] **關鍵字邏輯**
  - [ ] 支援 AND 邏輯（空格分隔）
  - [ ] 支援 OR 邏輯（逗號分隔）
  - [ ] 實作 Early Return Pattern
  - [ ] 關鍵字優先順序遞減比對

- [ ] **條件回退機制（Feature 003）**
  - [ ] 實作 `area_auto_fallback` 開關
  - [ ] 嚴格模式（false）：不自動選擇
  - [ ] 自動模式（true）：回退到 `auto_select_mode`

- [ ] **過濾機制**
  - [ ] 先批次擷取候選區域資料，避免逐列 DOM/CDP 查詢
  - [ ] 過濾 disabled 按鈕
  - [ ] 套用排除關鍵字（`keyword_exclude`）
  - [ ] 檢查票數可用性（`ticket_number`）

- [ ] **選擇模式支援**
  - [ ] `from top to bottom`（從第一個）
  - [ ] `from bottom to top`（從最後一個）
  - [ ] `center`（中間）
  - [ ] `random`（隨機）

- [ ] **除錯輸出**
  - [ ] Verbose 模式除錯訊息
  - [ ] 關鍵字比對記錄（包含 AND 邏輯詳細資訊）
  - [ ] 回退觸發記錄
  - [ ] 票數檢查記錄

- [ ] **錯誤處理**
  - [ ] 無可用區域時的處理
  - [ ] 點擊失敗時的重試機制
  - [ ] 異常捕捉與記錄

---

## 常見問題 (FAQ)

### Q1: 為什麼區域選擇需要 Early Return Pattern？

**A**: 確保**優先順序較高的區域關鍵字先被比對**。

**舊邏輯問題**（已棄用）：
```python
# ❌ 舊邏輯：掃描所有關鍵字，收集所有匹配，再選一個
for keyword in ["搖滾A", "搖滾B", "任意區域"]:
    if keyword matches:
        matched_list.append(...)  # 可能同時匹配多個
# 最後從 matched_list 選一個（無法保證優先級）
```

**新邏輯優勢**：
```python
# ✅ 新邏輯：依序嘗試，第一個成功立即停止
for keyword in ["搖滾A", "搖滾B", "任意區域"]:
    if keyword matches:
        select_immediately()
        break  # 立即停止，不嘗試後續關鍵字
```

**實務案例**：
- 使用者設定：`"\"搖滾A區\",\"搖滾B區\",\"任意區域\""`
- 期望：優先選搖滾A，其次搖滾B，最後才考慮其他
- Early Return 確保：一旦搖滾A可用，立即選擇，不會因為「任意區域」比對更多而選錯

---

### Q2: keyword_exclude 和 area_keyword 有什麼差別？

**A**:
- **`area_keyword`**：**白名單**（選擇想要的區域）
- **`keyword_exclude`**：**黑名單**（排除不想要的區域）

**執行順序**：
```
1. 取得所有可用區域
2. 套用 keyword_exclude（黑名單） → 移除不想要的
3. 套用 area_keyword（白名單） → 從剩餘中選擇想要的
```

**實務案例**：
```json
{
  "area_keyword": "\"搖滾區\",\"站票\"",  // 白名單：想要搖滾區或站票
  "keyword_exclude": "\"輪椅\",\"身障\",\"Restricted View\""  // 黑名單：不要輪椅區、身障區、視線受限區
}
```

**結果**：
- 即使「搖滾區輪椅席」比對 `area_keyword`，也會被 `keyword_exclude` 排除
- 確保不會誤選身障專用區域

---

### Q3: 條件回退什麼時候觸發？

**A**: 當**所有區域關鍵字都無法比對**時，根據 `area_auto_fallback` 設定決定行為。

**觸發條件**：
```python
if is_need_refresh and matched_blocks is None:
    # 有設定關鍵字，但都沒匹配 → 觸發條件回退
```

**行為**：
1. **`area_auto_fallback = false`（預設）**：
   - 返回 `False`
   - 不選擇任何區域
   - 等待使用者手動介入
   - **用途**：避免誤購不想要的區域

2. **`area_auto_fallback = true`**：
   - 使用 `auto_select_mode` 從可用選項中選擇
   - 自動完成購票流程
   - **用途**：「只要能買到票就好」的情境

---

### Q4: AND 邏輯如何使用？

**A**: 使用**空格分隔**關鍵字，實作「必須同時包含」的邏輯。

**範例 1：單一關鍵字（OR 邏輯）**
```json
{
  "area_keyword": "\"搖滾A區\",\"搖滾B區\",\"搖滾C區\""
}
```
解析結果：`["搖滾A區", "搖滾B區", "搖滾C區"]`
- 比對其中**任一個**即可（OR 邏輯）

**範例 2：AND 邏輯（空格分隔）**
```json
{
  "area_keyword": "\"搖滾 A區\",\"搖滾 B區\""
}
```
解析結果：`[["搖滾", "A區"], ["搖滾", "B區"]]`
- 關鍵字 #1：必須**同時包含**「搖滾」**且**「A區」
- 關鍵字 #2：必須**同時包含**「搖滾」**且**「B區」

**實務應用**：
- **避免誤選**：`"搖滾 特別 加演"` → 只選「搖滾特別加演場」，不選普通「搖滾場」
- **精確比對**：`"A區 前排"` → 只選「A區前排」，不選「A區後排」

**除錯記錄範例**：
```
[AREA KEYWORD] Checking keyword #1: 搖滾 A區
[AREA KEYWORD]   Matching AND keywords: ['搖滾', 'A區']
[AREA KEYWORD]     PASS '搖滾': True
[AREA KEYWORD]     PASS 'A區': True
[AREA KEYWORD]   All AND keywords matched
```

---

## 相關文件

- 🔧 [TixCraft 參考實作](../04-implementation/platform-examples/tixcraft-reference.md) - 主要參考範例
- 🔧 [KKTIX 參考實作](../04-implementation/platform-examples/kktix-reference.md) - 價格表模式
- 🔧 [iBon 參考實作](../04-implementation/platform-examples/ibon-reference.md) - Shadow DOM 範例
- 📖 [12-Stage 標準](../02-development/ticket_automation_standard.md) - 完整 12 階段流程
- 🏗️ [程式碼結構分析](../02-development/structure.md) - 函式位置索引

---

## 版本歷史

| 版本 | 日期 | 變更內容 |
|------|------|---------|
| v1.0 | 2024 | 初版：基本區域選擇邏輯 |
| v1.1 | 2025-10 | 新增 AND 邏輯支援 + keyword_exclude |
| v1.2 | 2025-11 | Feature 003: Early Return + Conditional Fallback |
| v1.3 | 2025-12-18 | util 共用函式重構 |
| v1.4 | 2026-07-02 | Cityline 抗重繪模式（Issue #366/#367） |
| **v1.5** | **2026-12-26** | **TixCraft 區域連結與文字改為同一次讀取（Issue #471/#472）** |

**v1.3 重大變更**：
- ✅ 新增 `util.parse_keyword_string_to_array()` 統一關鍵字解析
- ✅ 新增 `util.get_target_index_by_mode()` 統一選擇模式索引計算
- ✅ 新增 `util.get_debug_mode()` 安全讀取 debug 設定
- ✅ 統一 UDN、iBon、FamiTicket 等 8 個重複選擇模式實作

**v1.4 重大變更**：
- ✅ Cityline 改用乾淨比對文字（`.price-degree` + `.price-num`），短關鍵字不再誤中列內雜訊
- ✅ Cityline 點擊改為 live-DOM 重查（單次 `tab.evaluate`），修復頁面重繪導致的 stale handle 靜默失敗
- ✅ 新增片段 8「重繪環境下的區域點擊」，平台差異表補 Cityline 列
