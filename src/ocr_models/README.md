# 內建 OCR 模型

`src/ocr_engine.py` 的內建模型，取自 [ddddocr](https://github.com/sml2h3/ddddocr) 1.5.6（MIT 授權，
授權全文見同目錄的 `LICENSE`）。模型檔未經修改，只改了檔名；`charsets.json` 是把該版本原始程式碼內嵌的
字元集原樣匯出。

| 目錄 | ddddocr 1.5.6 原檔名 | 對應寫法 | SHA-256 |
|------|----------------------|----------|---------|
| `default/model.onnx` | `common_old.onnx` | `CaptchaOcr()` | `b8f2ad9cbc1f2e3922a6cb9459e30824e7e2467f3fb4fd61420640e34ea0bf68` |
| `beta/model.onnx` | `common.onnx` | `CaptchaOcr(beta=True)` | `33b5cd351ee94e73a6bf8fa18c415ed8b819b3ffd342e267c30d8ad8334e34e8` |

自訓練模型（universal、tixcraft_tm）不在這裡，放在 `src/assets/model/`。
