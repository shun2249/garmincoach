# Garmin Coach Reports

把自己的 Garmin Connect 資料抓到 SQLite，整理成給 ChatGPT / Gemini 讀的訓練報告：單次訓練完整資料、過去一年總結、標誌性紀錄（Markdown + CSV）。程式本身不經過任何 AI、不需要 OpenAI key；你把報告檔丟給 ChatGPT 網頁版問問題就好。可以在自己的電腦上跑，也可以整套跑在 Google Colab、資料與報告放 Google Drive。

> 文件地圖：這份 README 是安裝與使用；`MANUAL.md` 是完整產品說明書（架構、資料、運維、坑）；`HANDOFF.md` 是作者那套部署的維護筆記；`CLAUDE.md` 是給 Claude Code 的改碼守則。離線測試 `tests/run.sh`。

## 功能

- **Garmin 同步**：每日恢復（HRV、RHR、睡眠、壓力、Body Battery、準備度、負荷 / ACWR）、每筆活動（分段、心率 / 功率區間、天氣、逐秒資料、HR drift、Pa:Hr）、體能快照與一年指標趨勢（VO2max、乳酸閾值、比賽預測、跑步耐受度）、Open-Meteo 空氣品質。原始 JSON 全部保留。
- **訓練報告**：`report.py` 把資料寫成 AI 容易讀的 Markdown + CSV（開頭有閱讀指引），同步到新訓練就自動產生。
- **個人情境與主觀回饋**：賽事、行程、傷痛、筆記、RPE 用 `context` / `log` 指令記錄，報告會一併帶上。
- **排程與 Colab**：`sync check`（1 次呼叫檢查新訓練）與 `sync full`（每日完整更新）給 cron 或 Colab 用；`colab/garmincoach.ipynb` 把整套搬到 Google Colab，資料庫、原始 JSON 與報告放 Google Drive。
- **離線測試**：`tests/run.sh` 不打任何 API；沒有真實資料庫時自動用合成資料。

## 需要準備

| 項目 | 說明 |
|---|---|
| Garmin Connect 帳號 | 任何會同步到 Garmin Connect 的裝置 |
| 跑的地方 | 自己的 Linux / macOS 主機（Python 3.10+），或 Google Colab（免費版即可，Python 3.12 已測） |
| 報告放哪 | 本機資料夾、Dropbox 或 Google Drive 同步資料夾（手機上直接拿檔案丟給 ChatGPT） |

## 快速開始（自己的電腦）

```bash
git clone https://github.com/shun2249/garmincoach.git && cd garmincoach
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env       # 填 GARMIN_EMAIL / GARMIN_PASSWORD；REPORT_DIR 指向同步資料夾
P=".venv/bin/python -m garmin_coach"
$P login                      # 第一次登入（可能要輸入 MFA），token 存 ~/.garminconnect，之後不再用密碼
$P sync all --days 60         # 每日恢復 + 活動（含細節）+ 體能快照 + 身體資料
$P sync history               # 一年指標趨勢（VO2max / 乳酸閾值 / 預測 / 跑步耐受度）
$P report all                 # 最近一次訓練 + 年度總結 + 標誌性紀錄 → REPORT_DIR
```

之後練完跑 `$P sync check`，每天或每週跑一次 `$P sync full`；不想在電腦上跑見下一節。

## Colab + Google Drive

不想養一台常開的機器：`colab/garmincoach.ipynb` 把「同步 Garmin → 資料庫 → 報告」整條管線搬到 Google Colab，資料與報告放你自己的 Google Drive。

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/shun2249/garmincoach/blob/master/colab/garmincoach.ipynb)

Drive 資料夾 `我的雲端硬碟/garmincoach/`：

| 路徑 | 內容 |
|---|---|
| `.env` | 設定與 Garmin 帳密（照 `.env.example` 填）；或改用 Colab Secrets（左側鎖頭）放 `GARMIN_EMAIL` / `GARMIN_PASSWORD`，有的話優先 |
| `tokens/garmin_tokens.json` | Garmin token（約一年有效）。從電腦的 `~/.garminconnect/` 複製過來就不用在 Colab 登入 |
| `data/garmin_coach.db`、`data/raw/` | 資料庫（執行時複製到 Colab 本機、跑完寫回，`data/backups/` 留最近 7 份）與 Garmin 原始 JSON（直接寫在 Drive） |
| `reports/` | 報告輸出。直接從 Drive 丟給 ChatGPT / Gemini；ChatGPT 可連接 Google Drive 直接讀 |

筆記本流程：掛載 Drive → clone 這個 repo 並安裝依賴 → 讀 `.env` / Secrets，用環境變數把路徑指到 Drive（`GARMIN_COACH_DATA`、`GARMIN_COACH_DB`、`GARMINTOKENS`、`REPORT_DIR`）→ `sync check` 或 `sync full` → 報告寫進 Drive → 資料庫寫回 Drive。
從電腦搬過去：把 `.env`、`~/.garminconnect/garmin_tokens.json`（放 `tokens/`）、`data/garmin_coach.db`、`data/raw/`、報告資料夾上傳到 `garmincoach/`，之後就在 Colab 跑；電腦與 Colab 不要同時對同一份資料庫同步。

限制：一般 Colab（免費 / Pro / Pro+）沒有排程，要更新就打開筆記本執行（練完想看報告跑 `check`，每天或每週跑一次 `full`）；全自動要用付費的 Colab Enterprise 的排程，或任何一台常開機器的 cron。Drive 的 FUSE 掛載不適合 SQLite 直接讀寫，所以資料庫一定走「複製到本機 → 跑 → 寫回」。

## 訓練報告（給 ChatGPT 讀）

`report.py` 會把資料整理成 AI 容易讀的 Markdown，寫到 `REPORT_DIR`（`.env` 設定；指向 Dropbox / Google Drive 同步資料夾就能在手機上直接拿到檔案，Colab 版直接寫進 Drive）。

| 檔案 | 內容 |
|---|---|
| `sessions/<日期_時間_項目_id>.md` | 單次訓練完整資料：運動員基準（區間、閾值、體重）、摘要、心率 / 功率區間時間、每圈分段（配速、GAP、心率、功率、步頻、步幅、觸地時間、垂直振幅）、逐秒資料降採樣表、主觀回饋、訓練日完整恢復資料與前後趨勢、跑步耐受度（跑步才有：本次衝擊負荷、訓練當天與隔天的 7 天滾動負荷與 Garmin 狀態、該週累計、近 14 天每日、近 12 週）、體能指標月趨勢、近 14 天訓練與 8 週量、個人情境、名詞解釋 |
| `sessions/<同名>.csv` | Garmin 回傳的全部逐秒樣本（最多 2000 點，欄位全留），給 ChatGPT 的資料分析用 |
| `latest_session.md` / `.csv` | 最近一次訓練的複本，檔名固定方便上傳 |
| `year_summary.md` | 過去一年總結：各項目總量、每月 / 每週量、跑步 / 騎車 / 游泳月表與個人最佳、跑步耐受度（每週累計 vs 耐受度、每月 7 天滾動統計、Garmin 狀態分佈）、體能指標月趨勢、恢復指標月趨勢、個人情境 |
| `year_summary_activities.csv` | 全部活動的欄位清單 |
| `milestones.md` | 標誌性訓練紀錄，涵蓋全部資料：超過 2 小時的訓練（`REPORT_LONG_HOURS`）、Garmin 標記的 PR、最高週衝擊負荷前 5 與耐受度最高點、各類別個人最佳前 5 名（跑步各距離最快配速、最長、爬升、負荷、單次衝擊負荷、功率；騎車、游泳、重訓）、最快公里分段、破紀錄時間線 |

產生方式三種：`sync` 之後自動（`REPORT_AUTO=1`：有細節的新訓練各寫一份，年度總結在有新訓練或超過一天時重寫）；排程跑 `sync check`（1 次呼叫檢查有沒有新訓練，有才補細節、今昨恢復、跑步耐受度並寫報告）與每天一次 `sync full`（完整更新並重寫年度總結與標誌性紀錄），用 cron 或 Colab 筆記本都可以；手動 `report session|year|milestones|all|backfill`。
用法：問單次訓練丟 `latest_session.md`；問趨勢、課表、年度回顧丟 `year_summary.md`；問 PB、長距離經驗、目標設定丟 `milestones.md`。報告開頭有一段給 AI 的閱讀指引（單位、以個人區間為準、段落順序）。報告格式改了用 `report backfill --days 365 --force` 全部重寫。

## 使用

```bash
P=".venv/bin/python -m garmin_coach"

$P login                                   # 第一次登入（可能要輸入 MFA），token 存 ~/.garminconnect
$P sync check                              # 排程用：1 次呼叫看有沒有新訓練，有才補細節、今昨恢復、跑步耐受度並寫報告
$P sync full                               # 每天一次完整更新：恢復 3 天、活動、體能、身體資料、一年指標，並重寫年度總結與標誌性紀錄（約 35 次呼叫）
$P sync --days 30                          # 抓 30 天：每日恢復 + 活動（含逐秒資料）+ 體能快照
$P sync activities --from 2026-01-01 --to 2026-06-30 --list-only   # 回補歷史清單（快，沒細節）
$P sync details --min-km 15 --days 365     # 替只有摘要的舊活動補分段與逐秒資料
$P sync history                            # 一年指標趨勢（VO2max / LT / 預測 / 耐受度）
$P sync tolerance --days 365               # 只更新跑步耐受度（每日 7 天負荷 + 週累計，2 次呼叫；抓到新跑步時 sync 會自動帶）
$P reprocess                               # 用本機原始 JSON 重新整理（改了 normalize 之後用，不打 API）
$P activities                              # 列出最近活動
$P show day 2026-10-19                     # 看某天的結構化資料
$P show activity 123456789
$P stats                                   # 資料庫筆數與週負荷

# 訓練後：記錄主觀回饋（報告會帶上）
$P log latest --rpe 7 --feeling "腿有點重" --pain "左腳踝輕微痠"
$P report all                              # 最近一次訓練 + 年度總結 + 標誌性紀錄 → REPORT_DIR
$P report session 123456789 --step 30      # 指定活動，逐秒表每 30 秒一列
$P report backfill --days 90               # 替最近 90 天有細節、還沒有檔的訓練補寫（--force 已有檔也重寫）

# 個人情境（報告的「運動員基準」與「個人情境」段會用到）
$P context set goal '"全馬 sub 3:30"'
$P context event add race "台北馬拉松" --date 2026-12-20 --priority A
$P context event add travel "出差" --date 2026-11-02 --end 2026-11-05 --notes "只能用跑步機"
$P context note add injury "左腳踝 10/19 起輕微痠痛"
$P context note add race_progress "馬拉松專項期第 2 週" --expires 2026-11-01
$P context show
```

## 架構

```
garmin_coach/
  config.py     路徑與環境變數（.env）
  client.py     python-garminconnect 封裝：登入 / token、各端點抓取（每次呼叫間隔 GARMIN_API_PAUSE）
  normalize.py  原始 JSON → 結構化模型（含 HR drift / Pa:Hr 脫鉤計算、單位換算）
  models.py     DailyRecovery / TrainingSession / SessionFeedback / PhysioSnapshot
  store.py      SQLite（欄位由模型自動產生；新增欄位會自動 ALTER）
  external.py   Open-Meteo 空氣品質（AQI / PM2.5，免金鑰）
  context.py    個人情境：profile / events / notes / interests
  sync.py       同步流程；check_new / full_sync 是排程入口
  report.py     訓練報告：單次 + 年度總結 + 標誌性紀錄（Markdown + CSV）→ REPORT_DIR，同步後自動產生
  cli.py        命令列
colab/garmincoach.ipynb   Colab 筆記本（Drive 掛載、clone、sync、報告、資料庫寫回）
scripts/mfa_login.py      非互動 MFA 登入
tests/                    離線測試（pipeline / sync / report）
data/
  garmin_coach.db     結構化資料
  raw/daily/          每天的原始 JSON
  raw/activities/     每筆活動的原始 JSON（含逐秒資料、分段、天氣）
  raw/physio/         乳酸閾值 / FTP / 比賽預測；raw/physio/tolerance/ 跑步耐受度
```

### 資料層對應

| 類別 | 欄位 | 來源 |
|---|---|---|
| 生理恢復 | HRV、RHR、睡眠、Stress、Body Battery、訓練準備度、恢復時間、ACWR | `daily_recovery` |
| 運動能力 | 配速、GAP、功率/NP/TSS/IF、HR drift、Pa:Hr、Pw:Hr、VO2max、訓練負荷、衝擊負荷、TE、跑步動態 | `activities` |
| 外部因素 | 氣溫、體感、濕度、露點、風速、天氣、AQI、PM2.5、爬升/下降 | `activities`（Garmin 天氣 + Open-Meteo） |
| 主觀回饋 | RPE、體感、疼痛、生病 | `session_feedback`（`log` 指令）+ 手錶自評 |
| 個人情境 | 比賽目標、家庭行程、時間限制、受傷、生病、近況 | `events` / `notes` / `profile` |
| 體能快照與趨勢 | 乳酸閾值 HR/配速、跑步/自行車 FTP、比賽預測、耐力/爬坡分數、跑步耐受度 | `physio_snapshots` / `metric_history` |

## 注意事項

* **登入限制**：Garmin 對帳密登入（SSO）有 Cloudflare 擋與頻率限制。第一次成功後請保留 token 目錄，之後都走 token。
* **抓取速度**：每個 API 呼叫間隔 `GARMIN_API_PAUSE`（預設 0.4 秒）。一筆活動約 6 次呼叫，一天約 8 次；`sync full` 約 35 次，一天一次就好。回補大量歷史請用 `--list-only` 或 `--no-details`。
* **今天 / 昨天永遠重抓**：這兩天的睡眠、Body Battery、訓練準備度會持續更新。其他天已存在就略過，`--force` 可強制。
* **天氣單位**：Garmin 活動天氣 API 回 °F / mph，預設 `GARMIN_WEATHER_UNITS=imperial` 會轉成 °C / km/h。若發現數字不合理，改成 `metric`。
* **原始資料不會遺失**：所有 Garmin 回應都存在 `data/raw/`，欄位名稱改變或算錯時只需修 `normalize.py` 再 `reprocess`。

## 隱私與安全

- 所有資料（Garmin 原始 JSON、SQLite、個人情境、報告）都在本機 `data/` 與 `REPORT_DIR`（Colab 版在你自己的 Google Drive），不進 git。
- 秘密只有 Garmin 帳密，放 `.env`（已 gitignore，建議權限 600）；Garmin token 在 `~/.garminconnect`。
- 離開主機的只有：Garmin API 的抓取請求、Open-Meteo（活動經緯度與時間）。把報告丟給 ChatGPT / Gemini 是你自己的動作，不在程式裡。

## 語言

報告、CLI 與文件都是繁體中文；要換語言改 `garmin_coach/report.py` 的段落標題、`GLOSSARY` 與閱讀指引。

## 下一階段（規劃）

1. Open-Meteo 歷史天氣回填（室內與舊活動 Garmin 沒給天氣）；地形分類。
2. 每週摘要（週負荷、恢復趨勢、指標變化）另寫一份檔。
3. 筆記過期與整併（`notes.expires_at` 有欄位，目前只能手動 `context note rm`）。
