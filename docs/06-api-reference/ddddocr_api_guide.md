# OCR 引擎 API 使用指南

**文件說明**：專案內建驗證碼 OCR 模組 `src/ocr_engine.py` 的 API 使用指南，涵蓋初始化、辨識、內建與自訓練模型、`set_ranges` 的實際作用，以及與 ddddocr 套件的差異。
**最後更新**：2026-12-22

---

## 概述

驗證碼辨識由專案內建的 `src/ocr_engine.py` 負責，只需要 `onnxruntime`、`Pillow` 與 `numpy`。
**不再安裝 `ddddocr` 套件，也不需要 OpenCV。**

模組只保留文字辨識這條路徑。前處理、CTC 解碼與兩個內建模型取自 ddddocr 1.5.6（MIT 授權，
聲明見 `src/ocr_models/LICENSE`），同一張圖、同一個模型的輸出與 ddddocr 1.5.6 逐字相同。
這一點由 `tests/unit/test_ocr_engine_golden.py` 以固定答案把關。

本檔沿用舊檔名，避免既有連結失效。

---

## 安裝

```bash
pip install -r requirement.txt
```

不需要另外安裝任何 OCR 套件。支援的 Python 版本見 [安裝指南](../01-getting-started/setup.md)。

---

## 基本使用

### 1. 建立 OCR 物件

```python
import ocr_engine

# 內建 default 模型
ocr = ocr_engine.CaptchaOcr()

# 內建 beta 模型（較大）
ocr = ocr_engine.CaptchaOcr(beta=True)

# 自訓練模型（dddd_trainer 匯出格式）
ocr = ocr_engine.CaptchaOcr(
    import_onnx_path="assets/model/universal/custom.onnx",
    charsets_path="assets/model/universal/charsets.json",
)
```

載入模型需要時間，建立一次後重複使用，不要每張圖都重建。

### 2. 辨識驗證碼

```python
with open("captcha.png", "rb") as f:
    img_bytes = f.read()

answer = ocr.classification(img_bytes)
```

`classification(img)` 接受三種輸入：圖片的 `bytes`、base64 字串、PIL 影像。
回傳辨識出的字串；讀不出任何字元時回傳空字串。

---

## 模型

| 模型 | 位置 | 建立方式 |
|------|------|----------|
| 內建 default | `src/ocr_models/default/` | `CaptchaOcr()` |
| 內建 beta | `src/ocr_models/beta/` | `CaptchaOcr(beta=True)` |
| universal（自訓練） | `src/assets/model/universal/` | 指定 `import_onnx_path` 與 `charsets_path` |
| tixcraft_tm（自訓練） | `src/assets/model/tixcraft_tm/` | 同上 |

- 內建模型對應 ddddocr 1.5.6 的 `common_old.onnx`（default）與 `common.onnx`（beta），來源與雜湊值見 `src/ocr_models/README.md`。
- 每個模型目錄含模型檔與 `charsets.json`。自訓練模型的 `charsets.json` 另外記錄圖片尺寸與色彩通道。
- 平台實際用哪個模型、缺檔時如何回退，見 [機制 18：通用 OCR 模型選擇](../03-mechanisms/18-universal-ocr-model.md)。平台程式不要自己決定模型，一律經 `nodriver_common.py` 的 `create_ocr_for_platform` 或 `create_universal_ocr` 取得。

---

## 字元範圍（set_ranges）

```python
ocr.set_ranges(0)        # 0: 數字
ocr.set_ranges(1)        # 1: 小寫英文
ocr.set_ranges(2)        # 2: 大寫英文
ocr.set_ranges(3)        # 3: 大小寫英文
ocr.set_ranges(4)        # 4: 小寫英文 + 數字
ocr.set_ranges(5)        # 5: 大寫英文 + 數字
ocr.set_ranges(6)        # 6: 大小寫英文 + 數字
ocr.set_ranges("0123")   # 自訂字元
```

**`set_ranges` 只記錄預期的字元範圍，不會過濾 `classification()` 的結果。**

ddddocr 1.5.6 只把範圍套用在機率輸出（`probability=True`），而本專案從未使用該輸出，
所以這些呼叫過去也沒有過濾過答案。`CaptchaOcr.set_ranges` 保留同樣的行為，編號也沿用 ddddocr，
讓既有的呼叫維持原意。需要限定字元時，請在取得結果後自行檢查或過濾。

---

## 與 ddddocr 套件的差異

| 項目 | ddddocr 1.5.6 | `ocr_engine.CaptchaOcr` |
|------|---------------|-------------------------|
| 文字辨識 `classification(img)` | 有 | 有，輸出相同 |
| `beta`、`import_onnx_path`、`charsets_path` | 有 | 有 |
| `set_ranges` | 只影響機率輸出 | 只記錄，不影響結果 |
| `probability=True` 機率輸出 | 有 | 沒有 |
| `png_fix` 透明背景處理 | 有 | 沒有 |
| `show_ad`、`det`、`ocr`、`old` 參數 | 有 | 沒有，直接省略 |
| 目標偵測、滑桿驗證比對 | 有（需要 OpenCV） | 沒有 |

---

## 驗證

```bash
# 與 ddddocr 1.5.6 的固定答案比對，以及平台選模型的邏輯
pytest tests/unit/test_ocr_engine_golden.py tests/platform_logic/test_ocr_platform_model.py

# 打包結果自我檢查：每個內建模型實際讀一張測試圖
nodriver_tixcraft.exe --self-test
```

`python build_scripts/build_local.py` 會在打包後自動執行同一項自我檢查。

---

## 常見問題

### Q1：辨識率不高怎麼辦？

先確認平台用的是預期的模型（見機制 18）。自訓練模型的訓練與評估流程見
`tools/captcha_trainer/`；訓練工具仍使用 ddddocr 與 dddd_trainer，其環境須留在 Python 3.12 以下，
與主程式的環境分開。

### Q2：可以換成自己訓練的模型嗎？

可以。把 dddd_trainer 匯出的 `custom.onnx` 與 `charsets.json` 放進同一個目錄，
將設定 `ocr_captcha.path` 指向該目錄即可。

### Q3：啟動時顯示找不到 onnxruntime？

相依套件沒有裝完整，或 Python 版本不在支援範圍。重新執行 `pip install -r requirement.txt`。

---

## 相關文件

- [機制 18：通用 OCR 模型選擇](../03-mechanisms/18-universal-ocr-model.md)
- [Stage 7：驗證碼處理](../03-mechanisms/07-captcha-handling.md)
- [PyInstaller 打包指南](../07-deployment/pyinstaller_packaging_guide.md)

---

**最後更新**: 2026-12-22
