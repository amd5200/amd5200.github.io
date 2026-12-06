# DVR RTSP 監視器 (Python + OpenCV + Tkinter + YOLOv8 AI)

從 RTSP 串流讀取 4CH DVR 監視器畫面，連線參數儲存在獨立的 `config.json`，IP 變更時只需編輯該檔，無需修改程式碼。

介面為科幻黑色主題（黑底綠框），支援多通道同時顯示、YOLOv8 AI 辨識、手動 AI 偵測範圍框選、語音提示、自動拍照、單通道放大、截圖、密碼隱藏。

## 檔案說明

| 檔案 | 用途 |
|------|------|
| `config.json` | DVR 連線參數（IP、Port、帳號、密碼、通道列表、碼流、RTSP 範本、傳輸協定、AI 開關與置信度、偵測類別、自動拍照、語音對應表） |
| `dvr_rtsp_ui.py` | Tkinter 圖形介面版本，支援多通道同時顯示、YOLOv8 AI 辨識、手動 AI 範圍框選、語音提示、自動拍照、單通道放大、截圖、密碼隱藏 |
| `dvr_rtsp.py` | 命令列版本（單通道） |
| `models/yolov8n.pt` | YOLOv8 納米模型（需自行放入，啟用 AI 前必須存在） |
| `test_rtsp.py` / `test_formats_v2.py` / `rtsp_probe*.py` | RTSP 連線與路徑探測腳本 |
| `snapshots/` | 手動擷取與自動拍照的截圖儲存目錄（檔名加時間戳，不會覆蓋舊照片） |

## 快速開始

### 1. 安裝依賴
```bash
pip install opencv-python Pillow ultralytics pyttsx3
```
`pyttsx3` 為離線文字轉語音，用於 AI 偵測語音播報（Windows 內建語音引擎，無需額外設定）。

### 2. 準備 YOLOv8 模型（離線）
將 `yolov8n.pt`（或其他 YOLOv8 .pt 模型）放入 `models/` 資料夾：
```
DVR_python/
  models/
    yolov8n.pt
  config.json
  dvr_rtsp_ui.py
```
若沒有模型檔，首次啟用 AI 會顯示「AI 模型不存在」。

### 3. 編輯 `config.json`
```json
{
  "dvr": {
    "ip": "192.168.1.100",
    "port": 554,
    "username": "admin",
    "password": "您的密碼",
    "channels": [1, 3, 4],
    "stream": "main"
  },
  "rtsp_url_template": "rtsp://{username}:{password}@{ip}:{port}/main_{channel_idx}",
  "rtsp_transport": "tcp",
  "ai_enabled": false,
  "ai_conf": 0.5,
  "ai_model": "models/yolov8n.pt",
  "ai_detection_classes": ["car", "person"],
  "ai_auto_snapshot": false,
  "ai_voice_map": {
    "car": "五掐",
    "person": "五郎"
  }
}
```

- `channels`：要同時監看的通道列表，例如 `[1, 3, 4]`；`channel_idx = channel - 1`（通道 1 對應 `main_0`）
- `ai_enabled`：`true` 啟用 YOLOv8 物件辨識，畫面會繪製 bounding box 與標籤
- `ai_conf`：辨識置信度門檻（0.1~0.9），越低越容易偵測但誤報也越多
- `ai_model`：模型檔相對路徑，預設 `models/yolov8n.pt`
- `ai_detection_classes`：參與語音提示與自動拍照的偵測類別清單，預設 `["car", "person"]`，可自行增減（如 `"car","person","dog","cat"`）
- `ai_auto_snapshot`：`true` 開啟自動拍照（預設 `false`，需手動點擊「📸 開啟拍照功能」）
- `ai_voice_map`：各類別對應的語音內容，預設 `car`→`五掐`、`person`→`五郎`
- 若在同一區網，建議使用 DVR 的內網 IP（如 `192.168.x.x`）而非公網 IP

### 4. 執行圖形介面
```bash
python dvr_rtsp_ui.py
```

操作說明：

- **儲存設定**：將 UI 上方參數寫入 `config.json`
- **開始串流**：開啟所有設定通道的 RTSP 串流並同時顯示
- **停止串流**：中斷所有連線
- **擷取截圖**：將當前所有通道畫面儲存到 `snapshots/` 資料夾，**檔名加入時間戳，不會覆蓋舊照片**
- **省電模式切換**：點擊「⚡ 省電模式：開啟/關閉」切換模式。關閉時為高效能模式（約 30 FPS，適合即時觀看）；開啟時為省電模式（約 5 FPS、AI 每 5 幀才執行 1 次，適合無人值守待機，可顯著降低 CPU 使用率與風扇轉速）。
- **啟用 AI 物件辨識**：勾選後即時繪製物件框與標籤（需 `models/yolov8n.pt`）
- **偵測類別**：在輸入框填寫要監測的類別（逗號分隔），僅列入清單的類別才會觸發語音與自動拍照
- **📸 開啟拍照功能**：預設關閉，點擊後開啟自動拍照，再次點擊關閉；開啟後偵測類別出現在範圍內會自動儲存截圖
- **手動 AI 偵測範圍**：
  1. 點擊該通道的 **「▣ 畫範圍」** 進入畫框模式（同一時間只有一個通道可畫框）
  2. 在畫面上按住滑鼠並拖曳，放開後新增一個綠色 AI 範圍
  3. 可在同一通道內畫多個範圍
  4. 再次點擊 **「完成範圍」** 結束畫框模式
  5. 點擊 **「清範圍」** 清除該通道所有手動畫框範圍
- **語音提示**：當已設定 AI 範圍，且範圍內偵測到指定物件時，瀏覽器（視窗）會使用文字轉語音播放提示（car → 五掐、person → 五郎，可在 config.json 自訂）
- **雙擊任一畫面**：進入該通道單通道放大模式；**再次雙擊**返回多通道顯示
- **單通道下滑鼠滾輪**：縮放該通道影像（滾輪向前放大、向後縮小）
- **單通道下按住左鍵拖曳**：移動縮放後的影像，觀看任意區域
- 按 `q` 鍵或關閉視窗：離開程式

### 5. 執行命令列版本
```bash
python dvr_rtsp.py
```
- 按 `q` 離開，按 `s` 儲存截圖

### 打包為單一 .exe（無需安裝 Python）
```bash
pyinstaller --onefile --windowed --name DVR_RTSP_Monitor --add-data "models;models" --collect-all torchvision --collect-all torch --collect-all pyttsx3 --collect-all comtypes dvr_rtsp_ui.py
```
產物在 `dist\\DVR_RTSP_Monitor.exe`。

> 若打包後執行出現 `AI 推理錯誤: operator torchvision:nms does not exist`，表示 PyInstaller 未將 torchvision 算子打包進 `.exe`，務必加上 `--collect-all torchvision --collect-all torch` 參數重新打包。
> 若語音無聲，請確認 `--collect-all pyttsx3 --collect-all comtypes` 已加入，且 Windows 系統有安裝語音合成元件（SAPI5）。

使用時請將 `.exe` 與 `config.json`、`models/yolov8n.pt` 放在**同一個資料夾**。PyInstaller onefile 模式會將 `models/` 解壓到臨時目錄，程式會自動從 `sys._MEIPASS` 讀取模型，無需額外設定。

## 主要功能

1. **科幻黑色介面**：黑底綠框主題，所有視窗、按鈕、面板皆採深色配色
2. **密碼隱藏**：UI 密碼欄位以 `*` 顯示
3. **多通道同時顯示**：在 `config.json` 的 `channels` 列表中加入通道號，畫面自動分格顯示
4. **YOLOv8 離線 AI 辨識**：本地 `.pt` 模型，不依賴網路即可辨識畫面中的物件（人、車等 COCO 80 類別）
5. **手動 AI 偵測範圍**：每個通道可手動框選一個或多個綠色 AI 偵測範圍，僅在範圍內偵測才會觸發語音與拍照
6. **語音提示**：偵測類別落在手動範圍內時，以離線 TTS 播報語音（car→五掐、person→五郎，可自訂）
7. **自動拍照**：預設關閉，手動開啟後偵測類別出現在範圍內自動儲存截圖（每通道×類別 5 秒防抖）
8. **偵測類別自訂**：可自行選擇要 AI 偵測的物件類別清單
9. **單通道放大與平移**：雙擊進入單通道模式，滾輪縮放，左鍵拖曳移動影像
10. **截圖不覆蓋**：檔名格式 `snapshot_IP_ch通道_時間戳.jpg`，每次截圖都保留；自動拍照檔名格式 `auto_IP_ch通道_類別_時間戳.jpg`
11. **省電模式切換**：點擊「⚡ 省電模式：開啟/關閉」可在高效能（約 30 FPS、每幀 AI）與省電（約 5 FPS、每 5 幀 AI）之間切換，適合無人值守待機以降低 CPU 與風扇轉速。

## 已知修復記錄

| 版本 | 修復內容 |
|------|---------|
| 初版 | 單通道 RTSP 串流顯示 |
| 多通道 | 支援 `channels` 列表同時監看多個通道 |
| 密碼隱藏 | UI 密碼欄位改為 `*` 顯示 |
| 單通道放大 | 雙擊進入單通道模式，滾輪縮放，左鍵拖曳移動 |
| 截圖不覆蓋 | 檔名加入時間戳，修正 `time.strftime` 不支援 `%f` 的 Bug，改用 `datetime.now()` |
| AI 模型路徑 | PyInstaller onefile 模式下從 `sys._MEIPASS` 讀取打包的 `models/yolov8n.pt` |
| 科幻黑介面 | 全面深色主題，綠色強調色與手動畫框 UI |
| 手動 AI 範圍 | 每通道可框選多個綠色 AI 偵測範圍，完成/清除範圍控制 |
| 語音提示 | pyttsx3 離線 TTS，範圍內偵測播報 car→五掐、person→五郎 |
| 自動拍照 | 預設關閉，手動開啟後偵測類別自動拍照，5秒防抖 |
| 偵測類別自訂 | config.json 新增 ai_detection_classes、ai_auto_snapshot、ai_voice_map |

## 版本控制

本目錄已初始化為 Git 儲存庫。設定檔 `config.json` 包含帳號密碼，建議不要將其推送到遠端公開儲存庫，或將其加入 `.gitignore`（例如 `__pycache__/`、`snapshots/`、`config.json`、`models/*.pt`）。

## 常見問題

| 現象 | 可能原因與解決 |
|------|---------------|
| 開啟失敗 | 檢查 `config.json` IP/密碼是否正確；確認 DVR 帳號已開啟 RTSP 權限；若用公網 IP，改用區網內 IP |
| 讀取幀失敗 | 嘗試將 `rtsp_transport` 切換為 `udp` |
| VLC 能開，Python 不能 | 確認 `rtsp_url_template` 與 VLC 中使用的完整 RTSP 網址一致 |
| AI 模型不存在 | 請將 `yolov8n.pt` 放入 `models/` 資料夾，或修正 `ai_model` 路徑 |
| AI 開啟後畫面卡頓 | YOLOv8n 在 CPU 上單通道約 5-10 FPS，多通道會更慢；建議使用 NVIDIA GPU 或降低解析度（碼流改 sub） |
| AI 推理錯誤：operator torchvision:nms does not exist | PyInstaller onefile 模式未打包 torchvision 算子；重新打包時加入 `--collect-all torchvision --collect-all torch` 參數 |
| 語音不出聲 | 確認已安裝 pyttsx3；Windows 需有 SAPI5 語音合成元件；打包時加入 `--collect-all pyttsx3 --collect-all comtypes` |
