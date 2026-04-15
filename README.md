# Areepp — Windows 安裝包自動生成服務

> 一個 Flask 微服務，動態打包 Windows 安裝程式，並自動寫入 UTM 推薦來源資訊。

---

## 功能說明

### 核心功能

**動態安裝包生成**
每次下載請求都會建立一個獨立的暫存工作區，將安裝程式、推薦設定檔、安裝腳本一起打包成自解壓 `.exe`，下載完成後自動清理暫存檔案。

**UTM 參數寫入**
支援 `utm_source`、`utm_medium`、`utm_campaign` 三個推廣追蹤參數。這些參數會在安裝時自動寫入 Windows 登錄檔（`HKCU\Software\Areepp`），讓 App 端能識別使用者來自哪個推廣管道。

**多架構支援**
自動偵測 `windows/` 資料夾中的安裝檔，支援 `x64`（預設）與 `arm64` 兩種架構，並在回應中告知哪些架構可供下載。

**IP 白名單控管**
可透過環境變數設定允許存取的 IP 清單，支援單一 IP 與 CIDR 網段格式。未在白名單內的請求一律回傳 `403`。

---

## 安裝與啟動

### 環境需求

- Python 3.9+
- `flask`（pip 安裝）
- `7-Zip` 命令列工具（系統需有 `7z` 指令）
- `7zSD.sfx` 自解壓模組（放置於 `tools/` 目錄）

### 目錄結構

```
專案根目錄/
├── app.py
├── windows/          ← 放置 .exe 安裝檔（支援多個版本/架構）
├── tools/
│   └── 7zSD.sfx      ← 7-Zip 自解壓模組
└── temp/             ← 暫存目錄（自動建立）
```

### 安裝依賴

```bash
pip install flask
```

### 啟動服務

```bash
python3 app.py
```

預設監聽 `0.0.0.0:3000`，可透過環境變數調整。

---

## 環境變數

| 變數名稱 | 預設值 | 說明 |
|---|---|---|
| `PORT` | `3000` | 服務監聽的 Port |
| `WHITELIST_ENABLED` | `true` | 是否啟用 IP 白名單，設為 `false` 可關閉 |
| `IP_WHITELIST` | `127.0.0.1,::1,localhost` | 允許的 IP 清單，以逗號分隔，支援 CIDR |

**範例：**
```bash
PORT=8080 WHITELIST_ENABLED=true IP_WHITELIST="192.168.1.0/24,10.0.0.5" python3 app.py
```

---

## API 端點

### `GET /download/windows`

動態生成並下載 Windows 自解壓安裝包。

**Query 參數：**

| 參數 | 必填 | 說明 |
|---|---|---|
| `arch` | 否 | 架構版本，`x64`（預設）或 `arm64` |
| `utm_source` | 否 | 推廣來源（例如：`google`、`facebook`） |
| `utm_medium` | 否 | 推廣媒介（例如：`cpc`、`email`） |
| `utm_campaign` | 否 | 推廣活動名稱 |

**請求範例：**
```
GET /download?arch=x64&utm_source=google&utm_medium=cpc&utm_campaign=summer2025
```

**成功回應：**
- HTTP `200`，回傳 `.exe` 自解壓安裝包
- 檔名格式：`areepp-{版本號}-windows-{架構}-installer.exe`

**錯誤回應：**

| 狀態碼 | 說明 |
|---|---|
| `403` | IP 不在白名單內 |
| `500` | 打包過程發生錯誤 |
| `503` | `windows/` 目錄中找不到對應架構的安裝檔 |

---

## 安裝包內容說明

每次下載產生的 `.exe` 為自解壓壓縮檔，解壓後包含：

| 檔案 | 說明 |
|---|---|
| `{安裝檔}.exe` | 原始 Areepp 安裝程式 |
| `referrer_config.json` | 包含 UTM 參數與產生時間的 JSON 設定檔 |
| `setup.cmd` | 安裝前置腳本，負責寫入登錄檔並啟動安裝程式 |

執行 `.exe` 後，`setup.cmd` 會自動執行，依序：
1. 清除舊的 `HKCU\Software\Areepp` 登錄值
2. 寫入 `utm_source`、`utm_medium`、`utm_campaign`
3. 靜默等待安裝程式執行完畢

---

## 注意事項

- `windows/` 目錄下的安裝檔命名須包含 `areepp` 與 `windows` 關鍵字，以及版本號（例如：`areepp-1.2.3-windows-x64.exe`）
- 每次請求都會在 `temp/` 建立獨立工作目錄，下載完成後由背景執行緒自動刪除
- 服務本身的 startup log 顯示為「APK Signing Service」，此為內部標識，實際功能為 Windows 安裝包生成



