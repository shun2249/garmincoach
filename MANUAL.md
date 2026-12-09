# Garmin Coach Reports 產品說明書

最後更新：2026-12-09（移除 Telegram bot、AI 教練對話、論文知識庫、網路搜尋與 brief 之後的版本）。

## 1. 產品概述

把 Garmin Connect 的資料抓到 SQLite，整理成給 ChatGPT / Gemini 讀的訓練報告：單次訓練完整資料、過去一年總結、標誌性紀錄（Markdown + CSV）。程式本身不經過任何 AI、不需要任何 AI 服務的金鑰；使用者把報告檔丟給 ChatGPT 網頁版（或連接 Google Drive 的 ChatGPT / Gemini）問問題。可以在自己的電腦上手動或 cron 跑，也可以整套跑在 Google Colab、資料與報告放 Google Drive。

**給誰用**：一位耐力運動員（跑步、自行車、游泳、鐵人三項），戴 Garmin 手錶（作者用 fenix 8；任何會同步到 Garmin Connect 的裝置都可以）。單人、沒有伺服器、沒有網頁、沒有常駐程式。公開 repo 裡沒有任何帳號與資料：clone 後填自己的 Garmin 帳密就能用。

**現況（2026-12-09，作者的部署）**

| 項目 | 數值 |
| --- | --- |
| 程式碼 | Python 3.10（Colab 的 3.12 也測過）；約 3,600 行，9 個模組 |
| 套件 | garminconnect、pydantic、requests、python-dotenv（只有這四個） |
| Garmin 資料 | 資料從 2025-04-22 起；101 天每日資料、364 筆活動（81 筆有分段與逐秒細節）、2,070 筆指標歷史 |
| 報告 | 74 份單次報告 + 年度總結 + 標誌性紀錄，約 22 MB，在 Dropbox 同步資料夾；Colab 版寫進 Google Drive |
| 測試 | `tests/run.sh` 三支離線測試（pipeline / sync / report）全過 |
| 已移除 | Telegram bot（2026-12-09）；AI 教練對話、論文知識庫、網路搜尋、brief 整理包（同日）。舊檔案在作者本機 `~/garmincoach-archive/` |

## 2. 系統架構

一個 Python 套件 `garmin_coach`、一個 SQLite 檔、兩個外部服務。

```
 Garmin Connect ──sync──▶ data/raw/*.json ──normalize──▶ data/garmin_coach.db ──report──▶ REPORT_DIR/*.md, *.csv ──▶ ChatGPT / Gemini
 Open-Meteo ──AQI──▶ activities.aqi_us / pm25                     ▲
 使用者 ──log / context──▶ session_feedback / events / notes ──────┘
```

| 元件 | 角色 | 位置 |
| --- | --- | --- |
| Garmin Connect | 資料來源。用 python-garminconnect 打 API，OAuth token 快取在 `~/.garminconnect`（Colab：Drive 的 `garmincoach/tokens/`），密碼只在 token 失效時用 | 外部 |
| Open-Meteo | 活動當時的 AQI / PM2.5（免金鑰），同步時抓 | 外部 |
| `data/garmin_coach.db` | Garmin 結構化資料、主觀回饋、個人情境（約 1.4 MB） | 本機 / Colab 本機（跑完寫回 Drive） |
| `data/raw/` | Garmin 原始 JSON（約 90 MB），改解析邏輯時不用重抓 | 本機 / Drive |
| `REPORT_DIR` | 報告輸出：Dropbox 或 Google Drive 同步資料夾 | 本機 / Drive |

**資料流**

1. 同步：`sync` → `GarminClient` 抓 JSON → 存 `data/raw/` → `normalize.py` 轉成 Pydantic 模型 → `store.py` upsert 進 SQLite；活動另外抓 Open-Meteo AQI。
2. 報告：`sync` 結尾 `report.after_sync` 把有細節的新訓練各寫一份報告；年度總結與標誌性紀錄在有新報告、檔案不存在或超過 24 小時時重寫。
3. 排程：`sync check`（輕量）與 `sync full`（完整）兩個入口，給 cron 或 Colab 筆記本跑。
4. 使用者輸入：`log`（RPE、體感、疼痛）與 `context`（賽事、行程、傷痛、筆記、基本資料），報告會帶上。

**模組地圖**（行數為 2026-12-09）

| 模組 | 行數 | 內容 |
| --- | --- | --- |
| `config.py` | 40 | 路徑與環境變數：`DATA_DIR`、`DB_PATH`（可用 `GARMIN_COACH_DB` 指到別處）、`TOKEN_DIR`、`REPORT_*` |
| `client.py` | 180 | `GarminClient`：登入 / token、`fetch_daily`（8 個端點）、活動清單與細節、體能快照、身體資料、一年指標歷史、跑步耐受度；每次呼叫間隔 `API_PAUSE_SECONDS` |
| `normalize.py` | 642 | 原始 JSON → 模型：單位換算、心率漂移、Pa:Hr / Pw:Hr 解耦、區間時間、分段、指標歷史（含跑步耐受度的週 / 日兩種聚合） |
| `models.py` | 243 | `DailyRecovery`、`TrainingSession`、`SessionFeedback`、`PhysioSnapshot`、`Split`；`fmt_pace` / `fmt_duration` |
| `store.py` | 282 | SQLite：四張模型表（欄位自動產生、自動 ALTER）+ `CONTEXT_DDL`（profile / events / notes / interests / metric_history）；查詢（區間、最近、週負荷、指標序列） |
| `external.py` | 44 | Open-Meteo 空氣品質 |
| `context.py` | 146 | 個人情境：profile kv、events、notes、interests、`snapshot()` |
| `sync.py` | 288 | `sync_daily` / `sync_activities` / `fill_details` / `sync_physio` / `sync_profile` / `sync_history` / `sync_running_tolerance` / `check_new` / `full_sync` / `reprocess` |
| `report.py` | 1376 | 單次報告 / 年度總結 / 標誌性紀錄的段落函式、CSV、`after_sync`、`backfill`、報告資料夾的 README |
| `cli.py` | 313 | argparse 入口 `python -m garmin_coach ...` |
| `colab/garmincoach.ipynb` | 11 格 | Colab 筆記本：掛載 Drive、clone、路徑指到 Drive、`sync check|full`、報告、資料庫寫回 |
| `scripts/mfa_login.py` | 25 | 非互動 MFA 登入（等驗證碼檔案） |
| `tests/` | 3 支 + `synth.py` | 離線測試；沒有真實資料庫時用合成資料 |

## 3. 安裝與環境設定

從零裝起來約十分鐘，最慢的是回補 Garmin 歷史。交接時把 `data/` 與 `~/.garminconnect` 一起搬過去，就只剩裝套件與填 `.env`。

**第一步：程式與套件**（Python 3.10+，Linux / macOS）

```bash
git clone https://github.com/shun2249/garmincoach.git && cd garmincoach
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
```

**第二步：填 `.env`**。必填只有 Garmin 帳密，其餘用預設值即可（全表在附錄 A）：

| 變數 | 內容 |
| --- | --- |
| `GARMIN_EMAIL` / `GARMIN_PASSWORD` | Garmin Connect 帳密，只在 token 失效時用 |
| `REPORT_DIR` | 報告輸出目錄；指向 Dropbox / Google Drive 同步資料夾手機才拿得到 |

秘密只放 `.env`（已在 `.gitignore`，權限 600），不要寫進任何文件、commit 或對話。

**第三步：Garmin 登入**

```bash
.venv/bin/python -m garmin_coach login              # 互動，可能要輸入 MFA 驗證碼
.venv/bin/python scripts/mfa_login.py /tmp/mfa.txt  # 非互動：另一邊 echo 123456 > /tmp/mfa.txt
```

登入成功後 token 存在 `~/.garminconnect`（權限 700），之後所有呼叫都走 token，不再需要密碼。Garmin 對帳密登入有 Cloudflare 阻擋與頻率限制，成功一次就不要刪 token、不要重複登入。Colab 上 token 失效時用筆記本的「登入」格，或在電腦登入後把 `garmin_tokens.json` 上傳到 Drive 的 `tokens/`。

**第四步：初次資料**

```bash
P=".venv/bin/python -m garmin_coach"
$P sync all --days 60                                     # 每日恢復 + 活動（含細節）+ 體能 + 身體資料
$P sync history                                           # 一年指標趨勢（含跑步耐受度）
$P sync activities --from 2025-04-22 --to 2026-08-31 --list-only   # 回補歷史清單（快，沒細節）
$P sync details --min-km 15 --days 365                    # 長距離舊活動補分段與逐秒資料
$P report backfill --days 365                             # 替有細節的舊活動補報告
$P stats                                                  # 確認筆數
```

一筆活動約 6 次 Garmin 呼叫、一天約 8 次，每次間隔 0.4 秒；大量回補分批跑，避免 429。

**第五步：Colab + Google Drive（選用）**

1. Drive 建 `我的雲端硬碟/garmincoach/`，上傳 `.env`、`tokens/garmin_tokens.json`（電腦的 `~/.garminconnect/` 那個）、`data/garmin_coach.db`、`data/raw/`、報告資料夾（可省，會重產）。
2. 開 `colab/garmincoach.ipynb`（README 有 Open in Colab 連結），MODE 選 `check` 或 `full`，執行階段 → 全部執行。
3. 報告在 Drive 的 `garmincoach/reports/`，直接丟給 ChatGPT / Gemini。之後要更新就再開筆記本跑（一般 Colab 沒有排程）。

**交接時要搬的東西**

| 項目 | 說明 |
| --- | --- |
| git repo | 程式、文件、測試，不含任何秘密與資料 |
| `.env` | Garmin 帳密與路徑設定 |
| `data/garmin_coach.db` | 主觀回饋與個人情境無法重建，一定要備份；Garmin 資料可重抓 |
| `~/.garminconnect/` | Garmin token；不搬就重新登入（Colab 版放 Drive 的 `garmincoach/tokens/`） |
| `data/raw/` | Garmin 原始 JSON；搬過去才能 `reprocess` 而不用重抓 |
| `REPORT_DIR` | 報告；可用 `report backfill --days 365 --force` 全部重產 |

## 4. 日常使用

練完、手錶上傳後跑 `sync check`（1 次 Garmin 呼叫；有新訓練才補細節、今昨恢復、跑步耐受度並寫報告），每天或每週跑一次 `sync full`（完整更新並重寫年度總結與標誌性紀錄）。可以在電腦手動或 cron 跑，也可以打開 Colab 筆記本跑。報告在 `REPORT_DIR`，直接丟給 ChatGPT / Gemini。

**指令表**（`P=".venv/bin/python -m garmin_coach"`）

| 指令 | 作用 |
| --- | --- |
| `login` | 登入 Garmin 並快取 token |
| `sync check` / `sync full` | 排程入口：輕量檢查新訓練（1 次呼叫）/ 每日完整更新（約 35 次呼叫），兩者都會寫報告；`--days N`（預設 3）、`--no-report` |
| `sync [all\|daily\|activities\|physio\|profile\|history\|details\|tolerance] --days N --from --to --force --no-details --list-only --min-km --limit` | 同步；預設 all --days 14 |
| `reprocess` | 用本機 raw 重新正規化，不打 API |
| `activities --limit N --sport X` / `show day\|activity\|physio KEY` | 看結構化資料 |
| `log latest --rpe 7 --feeling ... --pain ... --sick --notes ...` | 記主觀回饋 |
| `report session [id] --step N` / `report year --days N` / `report milestones --hours H` / `report all` / `report backfill --days N --limit N --force` / `report dir`（`--out DIR --no-csv`） | 訓練報告 |
| `context show` / `context set\|unset KEY` / `context event add\|list\|done\|update` / `context note add\|list\|rm` / `context interest add\|list` | 個人情境維護 |
| `stats --weeks N` | 資料庫統計與週負荷 |

**訓練報告（給 ChatGPT 讀）**

`report.py` 把資料整理成 AI 容易讀的 Markdown（每份開頭有閱讀指引：單位、以個人區間為準、段落順序），寫到 `REPORT_DIR`。

| 檔案 | 內容 | 大小（作者資料） |
| --- | --- | --- |
| `sessions/<日期_時間_項目_id>.md` | 運動員基準（區間邊界 + 本次各區間時間、閾值、FTP、VO2max、體重）、本次摘要（含體力、Body Battery 變化、衝擊負荷、總功）、環境與 AQI、Garmin 跑走分類、每圈分段（配速、GAP、心率、功率、NP、步頻、步幅、觸地、垂直振幅）、逐秒降採樣表（含衝擊係數）、主觀回饋、訓練日完整恢復資料與前 6 天到隔天的趨勢、跑步耐受度（跑步才有：本次衝擊負荷與係數、當天 / 隔天的 7 天滾動負荷 vs 耐受度與 Garmin 狀態片語、該週累計、近 14 天每日表、近 12 週表）、13 項體能指標月趨勢、近 14 天訓練、近 8 週量、個人情境、名詞解釋 | 25–45 KB |
| `sessions/<同名>.csv` | Garmin 回傳的全部逐秒樣本（最多 2000 點），欄位全留並改成好讀的名字（`hr_bpm`、`speed_mps`、`cadence_spm`、`impact_load_factor`…） | 100–300 KB |
| `latest_session.md` / `.csv` | 最近一次的複本，檔名固定 | |
| `year_summary.md` | 總覽（依項目）、每月 / 每週量（跑 km、騎 h、游 km、重訓）、跑步月表（平均配速、衝擊負荷、心率、有氧效率、Pa:Hr、最長）與個人最佳、跑步耐受度（耐受度期初期末與最高最低、超過耐受度的週、每日狀態分佈、每月 7 天滾動統計、每週累計表）、騎車 / 游泳月表、體能指標月趨勢、恢復月趨勢、個人情境 | 60 KB |
| `year_summary_activities.csv` | 全部活動 45 個欄位 | 60 KB |
| `milestones.md` | 涵蓋資料庫全部活動（不限一年）：超過 `REPORT_LONG_HOURS`（2）小時的訓練表、Garmin 標記的 PR（`is_pr`）、跑步耐受度與週衝擊負荷（最高週衝擊負荷前 5、耐受度最高點）、各類別個人最佳前 5 名（跑步 ≥5/10/15/21.1/30/42.2 km 最快平均配速、最長距離 / 時間、最大爬升、最高負荷、最高單次衝擊負荷、≥20 分最高功率；騎車最長、≥60 分 NP / 功率 / 戶外速度、爬升；游泳最長、≥1 km 最快；重訓最長、最高負荷）、最快公里分段、破紀錄時間線 | 35 KB |
| `README.md` | 報告資料夾的說明（第一次寫目錄時產生） | |

產生時機：(1) 終端機 `sync` 結束時 `report.after_sync`：有細節的新訓練各寫一份；年度總結與標誌性紀錄在有新報告、檔案不存在或超過 24 小時時重寫（`--no-report` 或 `REPORT_AUTO=0` 關閉）。(2) 排程入口：`sync check` 只抓活動清單（1 次呼叫），有新活動才補細節 + 重抓今昨每日資料（新活動裡有跑步再更新跑步耐受度，2 次呼叫）+ 寫報告，沒新活動但總結超過 24 小時也重寫總結；`sync full` 每日恢復 3 天、活動、體能快照、身體資料、一年指標歷史，並強制重寫年度總結與標誌性紀錄。(3) 手動 `report ...`；格式改了用 `report backfill --days 365 --force` 全部重寫。
步頻注意：Garmin 逐秒資料的 `directRunCadence` 是單腳值，報告用 `directDoubleCadence`（每分鐘步數），舊裝置沒有就 ×2。

**怎麼問 ChatGPT**：問單次訓練丟 `latest_session.md`（要算東西再加 `.csv`）；問趨勢、課表、年度回顧丟 `year_summary.md`；問 PB、長距離經驗、目標設定丟 `milestones.md`。報告開頭的閱讀指引會告訴它單位與段落順序。

**個人情境**：`context set` 存基本資料（目標、睡眠時段…）；`context event add race|travel|family|work|illness|injury|constraint` 記賽事與限制（A / B / C 優先級、起訖日）；`context note add status|recovery|injury|illness|race_progress|preference|insight` 記近況；`log latest --rpe N` 記主觀回饋。這些會進單次報告的「主觀回饋」「個人情境」與年度總結的「個人情境」段。Garmin 身體資料（體重、區間、裝置）由 `sync profile` 自動寫進 profile。

## 5. 資料同步與資料庫

同步是「抓原始 JSON → 存檔 → 正規化 → upsert」四步，每一步都可以單獨重跑；原始 JSON 永遠留著，所以 Garmin 欄位改名或我們算錯時，改 `normalize.py` 再 `reprocess` 就好，不用重抓。

| 指令 | 抓什麼 | 呼叫數 |
| --- | --- | --- |
| `sync daily` | 每天 8 個端點（user_summary、sleep、hrv、rhr、stress、training_readiness、training_status、max_metrics）→ `daily_recovery`。今天與昨天永遠重抓，其他天已存在就略過（`--force` 全抓）。舊 raw 裡有、這次沒抓到的區塊會合併回來（端點暫時逾時不會蓋成空值） | 每天 8 |
| `sync activities` | 活動清單 1 次；每筆新活動再抓摘要、分段、天氣、心率 / 功率區間、逐秒 details（算心率漂移與解耦）、Open-Meteo AQI。`--list-only` 只存清單欄位（回補歷史用） | 每筆約 6 |
| `sync details` | 替只有清單的活動補細節（`--min-km`、`--days`、`--limit`） | 每筆約 5 |
| `sync physio` / `sync profile` | 乳酸閾值、FTP、比賽預測、耐力 / 爬坡分數 → `physio_snapshots`；體重、區間、裝置 → `profile` | 數次 |
| `sync history` | 一年指標序列（VO2max、LT、預測、耐力與爬坡分數、熱適應、跑步耐受度的週累計與每日 7 天滾動負荷）→ `metric_history` | 約 10 |
| `sync tolerance` | 只更新跑步耐受度（週 + 日兩種聚合） | 2 |
| `sync check` / `sync full` | 第 4 節 | 1 起 / 約 35 |
| `reprocess` | 用本機 raw 重新正規化（`history_*.json` 與 `physio/tolerance/*.json` 依日期一起套用） | 0 |

**單位陷阱（已在 normalize 處理，改程式時不要改回去）**

| Garmin 欄位 | 實際單位 | 處理 |
| --- | --- | --- |
| 活動天氣 temp / wind | °F / mph | `GARMIN_WEATHER_UNITS=imperial` 轉 °C / km/h |
| recoveryTime | 分鐘 | 轉小時（曾誤當小時） |
| lactateThresholdSpeed | m/s ÷ 10 | × 10 再轉配速（驗證 4:41/km 正確） |
| 體重 | 公克 | ÷ 1000 |
| 步幅 | cm | ÷ 100 成公尺 |
| 跑步耐受度 / 衝擊負荷 | 公尺 | 報告顯示 km |

**data/garmin_coach.db 資料表**

| 表 | 來源 | 重點欄位 |
| --- | --- | --- |
| daily_recovery（約 60 欄） | DailyRecovery | hrv_*、resting_hr、sleep_*、stress_*、bb_*、readiness_*、recovery_time_hours、vo2max_*、acute / chronic_load、acwr、heat_acclimation_pct、steps |
| activities（約 60 欄） | TrainingSession | 配速 / 功率 / 心率、hr_zone_s 與 power_zone_s（JSON）、hr_drift_pct、pa / pw_hr_decoupling_pct、跑步動態、TE、training_load、impact_load、天氣、aqi_us、pm25、海拔、splits（JSON）、detail_level、is_pr |
| session_feedback | 使用者 | activity_id、rpe、feeling、pain、sick、notes |
| physio_snapshots | PhysioSnapshot | lt_hr、lt_pace_s_per_km、run_ftp_w、cycling_ftp_w、pred_*_s、endurance_score、hill_score |
| metric_history | 一年指標 | date、metric、value、extra；`run_tolerance`（value = 耐受度 m，extra impact_load / distance_m / start / end）與 `run_impact_load_7d`（value = 7 天負荷，extra tolerance / distance_m / phrase） |
| profile | kv | garmin_body、sleep_window、hr_zones、power_zones、latest_weight、devices、home_location |
| events | 使用者 | kind(race / travel / family / work / illness / injury / constraint / other)、title、start / end_date、status(active / done / cancelled)、priority(A / B / C)、notes |
| notes | 使用者 | category(status / recovery / injury / illness / race_progress / preference / insight / other)、content、source、active、expires_at |
| interests | 使用者 | term、count、definition、notes、first / last_seen |

前四張表的欄位由 Pydantic 模型自動產生：在 `models.py` 加欄位，`Store` 啟動時會自動 `ALTER TABLE`，巢狀資料存 JSON 字串。其餘表在 `store.py` 的 `CONTEXT_DDL`。作者的資料庫裡還留著舊版 AI 教練的 `conversations` / `messages` / `llm_calls` / `qa_cache` / `web_searches` 五張表，程式不再建立也不再讀寫，想清掉直接 `DROP TABLE`。

**跑步耐受度（Running Tolerance）**：Garmin `/metrics-service/metrics/runningtolerance/stats` 有兩種聚合。weekly 給每週的 `tolerance` / `totalImpactLoad` / `totalDistance`（Garmin 週是週日–週六；進行中的週 `calendarDate` = 抓取日，所以一天一筆快照，報告只留最新）；daily 給 `acuteImpactLoad`（7 天滾動）、`acuteTolerance`、`runningToleranceFeedBackPhrase`（LOW_LOAD_xDAYS / MEDIUM_LOAD / HIGH_LOAD / ABOVE_TOLERANCE…，報告翻成中文並附原文）。查詢範圍的第一個 bucket 會被切齊到起日形成假的「週」，normalize 會丟掉最早一筆起日不是眾數週幾的列；Garmin 自己偶爾給的短週（非週日起）是真資料，報告保留並加註「資料從 X 起（不足整週）」。

## 6. 排程與 Colab

| 方式 | 做法 |
| --- | --- |
| 手動 | 練完跑 `python -m garmin_coach sync check`；每天或每週 `sync full` |
| cron（常開的 Linux 機器） | `*/30 * * * * cd ~/garmin_project && .venv/bin/python -m garmin_coach sync check >> data/logs/sync.log 2>&1`；`0 8 * * * cd ~/garmin_project && .venv/bin/python -m garmin_coach sync full >> data/logs/sync.log 2>&1` |
| Colab | 打開 `colab/garmincoach.ipynb` 全部執行（MODE = check 或 full）。一般 Colab 沒有排程；付費的 Colab Enterprise 才有 |

`sync check` 一次只打 Garmin 1 次（有新訓練才多幾次），每 30 分鐘跑也遠低於 429 門檻；`sync full` 約 35 次，一天一次就好。

**Colab 筆記本做的事**：掛載 Drive → clone 本 repo 並 `pip install -r requirements.txt` → 把 Drive 的 `.env` 複製進 repo、讀 Colab Secrets（`GARMIN_EMAIL` / `GARMIN_PASSWORD`，有的話優先）→ 設環境變數 `GARMIN_COACH_DATA`（Drive 的 `data/`）、`GARMIN_COACH_DB`（Colab 本機 `/content/gc_local/garmin_coach.db`）、`GARMINTOKENS`（Drive 的 `tokens/`）、`REPORT_DIR`（Drive 的 `reports/`）→ 把資料庫從 Drive 複製到本機並檢查 `integrity_check` → `sync check|full`（可加 `report backfill`）→ 資料庫寫回 Drive（先寫 `.db.tmp` 再 rename，`data/backups/` 留最近 7 份）→ `drive.flush_and_unmount()`。另有兩格選用：在 Colab 登入 Garmin（MFA 會出現輸入框）、回補一年活動清單 / 重寫全部報告。

**注意**：資料庫不直接開在 Drive 的掛載上（SQLite 的鎖在 FUSE 上不可靠）；原始 JSON 與報告直接寫在 Drive 沒問題。電腦與 Colab 不要同時對同一份資料庫同步，後寫回的會蓋掉前面的。程式從 GitHub clone，改碼要 push 才會到 Colab。`load_dotenv` 不覆蓋已存在的環境變數，所以 Drive 上 `.env` 裡的 `REPORT_DIR` 等路徑會被筆記本的設定蓋掉。

## 7. 運維

運維只有三件事：排程要有在跑（或記得打開 Colab 筆記本）、Garmin token 要有效、`garmin_coach.db` 要有備份。

**Garmin token**：平常自動續期。失效時 `sync` 會要 MFA：跑 `python -m garmin_coach login`（互動）或 `scripts/mfa_login.py`（非互動）。Colab 版用筆記本最後的「登入」格，或在電腦登入後把 `garmin_tokens.json` 上傳到 Drive 的 `tokens/`。遇到 429 就等一小時，不要重複登入。

**日誌（`data/logs/`）**：手動跑直接印在終端機；cron 自己導向到 `sync.log`；`fill_details.log` 是 `sync details` 的回補紀錄。

**備份**：`data/garmin_coach.db`（主觀回饋與個人情境無法重建）定期複製到別的地方，檔案約 1.4 MB；`sqlite3 data/garmin_coach.db ".backup /path/backup.db"` 可在同步中安全備份。`.env` 與 `~/.garminconnect` 一起存。Colab 版每次寫回都在 Drive 的 `data/backups/` 留最近 7 份。`raw/` 可重抓（但大量重抓有 429 風險，建議一起備份）。

**磁碟**：`data/` 約 90 MB（raw 88 MB），每天增加幾百 KB；報告資料夾約 22 MB。

**健康檢查**

```bash
.venv/bin/python -m garmin_coach sync check    # Garmin token 有效、排程入口可跑（1 次呼叫）
.venv/bin/python -m garmin_coach stats         # DB 筆數與週負荷
ls -lt $REPORT_DIR | head                      # 報告有在更新
```

**常見狀況**

| 症狀 | 原因與處理 |
| --- | --- |
| `sync` 要 MFA 或登入失敗 | token 失效，`login`；Colab 用筆記本的登入格或重新上傳 token 檔 |
| 429 Too Many Requests | Garmin 限流；等一小時，不要連續重跑 `full` |
| 報告沒有某次訓練 | 那筆是 list 級（沒細節），`sync details` 或 `sync activities --from --to --force` 補，補齊時會寫報告 |
| 報告數字與 Garmin App 不符 | `show activity ID` / `show day DATE` 對照資料庫；單位問題改 normalize 後 `reprocess` 再 `report backfill --force` |
| 跑步耐受度表出現怪的「週」 | 見第 5 節；`reprocess` 會重算 |
| Colab 寫回失敗或資料庫壞了 | Drive `data/backups/` 最近 7 份，改名放回 `data/garmin_coach.db` |

## 8. 測試與驗證

`tests/run.sh` 三支離線測試都不打 Garmin；用 `data/garmin_coach.db` 的複本（`TEST_DB` 可指定），沒有真實資料庫（例如剛 clone）或 `TEST_SYNTH=1` 時用 `tests/synth.py` 的合成資料。`PY=<直譯器> tests/run.sh` 可換 Python（Colab 的 3.12 已驗證）。

| 測試 | 內容 |
| --- | --- |
| `tests/test_pipeline.py` | 合成 Garmin JSON → normalize → store → context；單位換算、解耦計算、個人情境 snapshot |
| `tests/test_sync.py` | 假 Garmin 函式走 `check_new` / `full_sync`：呼叫順序與次數、有無新活動時的報告策略、總結過期重寫、`--days`、`report=False` |
| `tests/test_report.py` | 訓練報告：單次 / 年度總結 / 標誌性紀錄段落與 CSV、PB 前 5 排序與破紀錄時間線、逐秒步頻、配速或速度呈現、跑步耐受度（週分組、切齊的 bucket、短週加註、每日狀態片語翻譯）、`after_sync` 寫檔策略（list-only 不寫、總結 24 小時）、backfill、空資料庫 |

**驗證報告**：數字用 `show activity ID`、`show day DATE` 對照；改了報告格式用 `report session ID --out /tmp/x` 看一份再 `backfill --force`。

## 9. 安全與秘密

沒有對外監聽的程式，也沒有任何 AI 服務金鑰；唯一的秘密是 Garmin 帳密與 OAuth token。

| 項目 | 位置 | 權限 |
| --- | --- | --- |
| Garmin 帳密 | `.env`（Colab：Drive 的 `garmincoach/.env` 或 Colab Secrets） | 600，`.gitignore` |
| Garmin OAuth token | `~/.garminconnect/`（Colab：Drive 的 `garmincoach/tokens/`） | 目錄 700、檔 600 |
| 資料庫與原始 JSON | `data/`（Colab：Drive 的 `garmincoach/data/`） | `data/` 700、db 600 |

git 全歷史確認沒有密碼（只有 `.env.example` 的佔位字串）。作者的 home 目錄本身是個沒有 remote 的 git repo，已在 `~/.git/info/exclude` 排除 `garmin_project/` 與 `.garminconnect/`。舊版 AI 教練時期曾把 OpenAI key 與 Telegram token 貼進 Claude Code 對話；兩個服務都已不用，建議到各平台撤銷。

**對外連線**：connect.garmin.com（登入與讀取，不寫入）、open-meteo.com（活動經緯度與時間）。Colab 版多了 GitHub（clone 公開 repo）與 Google Drive。把報告丟給 ChatGPT / Gemini 是使用者自己的動作，不在程式裡；報告內含個人情境（賽事、傷痛、筆記），分享前自己看一眼。

**程式面**：SQL 只有內部表名 / 欄名用 f-string，使用者值全部參數化；HTTP 呼叫都有 timeout（Open-Meteo 10 s）；log 不含秘密。

## 10. 已知限制與坑

| 限制 | 說明 |
| --- | --- |
| 舊活動只有摘要 | 364 筆裡約 280 筆是 list 級（一年歷史用 `--list-only` 回補）；要完整報告先 `sync details` |
| Garmin 沒有 LT1 | 只有乳酸閾值（LT2）；Zone 2 上限靠 Garmin 心率區間 |
| 室內與部分舊活動沒天氣 | Garmin 沒給；Open-Meteo 歷史天氣回填還沒做 |
| 筆記不會自動過期 | `expires_at` 有欄位；久了要手動 `context note rm` |
| `sync check` / `sync full` 預設抓 3 天 | 更久用 `--days N` |
| 沒有常駐排程 | 要 cron、手動或打開 Colab 執行；一般 Colab 沒有排程 |
| 電腦與 Colab 不能同時用一份資料庫 | Colab 版整個複製再寫回，後寫回的蓋掉前面的 |
| Garmin 從 Google 的 IP 登入沒實測 | token 從電腦複製到 Drive 可省掉在 Colab 登入 |

**踩過的坑（不要再踩）**

1. **Garmin 單位**：見第 5 節的表。
2. **MFA**：非互動環境 `input()` 會 EOF，用 `scripts/mfa_login.py` 等驗證碼檔案。
3. **sync 不要蓋空值**：端點暫時逾時曾把好資料蓋成空；現在舊 raw 合併回來。
4. **重複登入 429**：`API_PAUSE_SECONDS=0.4`，成功一次就用 token，不要刪 token 重登。
5. **逐秒步頻**：`directRunCadence` 是單腳值（約 85），`directDoubleCadence` 才是步 / 分（約 170）。
6. **跑步耐受度的假週**：查詢範圍第一個 bucket 被切齊起日；normalize 只丟最早一筆非眾數週幾的列，Garmin 自己的短週要保留（曾誤刪過真資料）。進行中的週一天一筆快照，報告留最新並標「進行中」。
7. **list-only 不寫報告**：沒有細節的活動 `after_sync` 略過，`fill_details` 補齊時才寫。
8. **總結 24 小時策略**：`sync check` 沒新活動就什麼都不寫，只有年度總結超過 24 小時才重寫；`sync full` 一定重寫。
9. **multi_sport** 顯示 km/h 不顯示配速；`eventType` 全是 uncategorized，比賽只能靠 events 表；`isPR` 存進 `is_pr`。
10. **Drive 上的 SQLite**：Colab 的 Drive 掛載不要直接開資料庫；複製到本機再寫回（筆記本第 5、7 格）。
11. **Colab 的 `.env`**：`load_dotenv` 不覆蓋既有環境變數，筆記本設的路徑會贏；路徑設定改了要連筆記本第 4 格一起改。

**路線圖（還沒做）**：Open-Meteo 歷史天氣回填與地形分類；每週摘要另寫一份檔；筆記過期與整併。

## 11. 維護指南

| 要改什麼 | 怎麼改 | 連動 |
| --- | --- | --- |
| 加一個 Garmin 欄位 | `models.py` 加欄位 → `normalize.py` 從 raw 取值 | `Store` 啟動自動 ALTER；`python -m garmin_coach reprocess` 回填舊資料；要進報告就在 `report.py` 對應段落加 |
| 改解析或單位 | `normalize.py` | `reprocess`（不打 API）；`tests/test_pipeline.py` 有單位測試 |
| 改報告內容 | `report.py` 的段落函式（`*_section`、`_run_section`、`pb_categories`、`TS_COLS`、`GLOSSARY`） | `tests/test_report.py`；`report backfill --days 365 --force` 重寫全部檔案；報告資料夾的 `README.md` 由 `README_TEXT` 產生 |
| 改排程行為 | `sync.py` 的 `check_new` / `full_sync`，CLI 在 `cli.py` `cmd_sync` | `tests/test_sync.py` |
| 改 Colab 流程 | `colab/garmincoach.ipynb`（路徑在第 4 格） | README 與本說明書第 6 節 |
| 加終端機指令 | `cli.py` 的 `cmd_*` 與 parser | README 指令表、本說明書第 4 節 |
| 加環境變數 | `config.py` 讀、`.env.example` 加範例、附錄 A；路徑類還要改筆記本 | |

**改程式的規矩**

1. 介面文字（CLI、報告）用繁體中文，註解中文即可。
2. 改完跑 `tests/run.sh`，全過再 commit；commit 訊息英文一行為主。
3. 改 `garmin_coach/*.py` 後 push，Colab 筆記本下次執行會 `git pull` 到新版。
4. 不要印出秘密；`data/`、`briefs/`、`.env` 不進 git。
5. 改完功能更新 `HANDOFF.md`（現況表、模組地圖、變更紀錄）與本說明書對應段落。

**用 Claude Code 維護**：它會先讀 `CLAUDE.md` 再讀 `HANDOFF.md`；所有上述規矩都寫在那裡。對話裡不要貼秘密，要改 `.env` 請它直接寫檔。

## 12. 交接檢查清單

```bash
cd ~/garmin_project && git status && git log --oneline -3    # 工作樹乾淨、最新 commit 與本文件一致
ls -la .env && grep -c . .env                               # 秘密檔存在、權限 600
.venv/bin/python -m garmin_coach stats                      # 資料庫正常，筆數合理
.venv/bin/python -m garmin_coach sync check                 # Garmin token 有效（失效會要 MFA）、排程入口可跑
tests/run.sh                                                # 三支離線測試全過
ls -lt $REPORT_DIR | head                                   # 報告有在更新
```

交接給新的人時另外：決定要不要清空個人情境（`events` / `notes` / `interests` / `session_feedback` 是原使用者的個人資料）；Colab 版把 Drive 的 `garmincoach/` 整個換成新人的。

## 附錄 A　環境變數總表（`.env`）

| 變數 | 預設 | 說明 |
| --- | --- | --- |
| GARMIN_EMAIL / GARMIN_PASSWORD | （必填） | Garmin 帳密，只在 token 失效時用 |
| GARMIN_IS_CN | 0 | garmin.cn 帳號設 1 |
| GARMINTOKENS | ~/.garminconnect | token 目錄（Colab：Drive 的 garmincoach/tokens） |
| GARMIN_WEATHER_UNITS | imperial | Garmin 天氣端點回 °F / mph，normalize 會轉；metric 則不轉 |
| GARMIN_API_PAUSE | 0.4 | 每次 Garmin 呼叫間隔秒數 |
| GARMIN_COACH_DATA | 專案內 data/ | 資料目錄（SQLite、原始 JSON、log） |
| GARMIN_COACH_DB | 資料目錄下的 garmin_coach.db | 資料庫檔可單獨指到別處；Colab 筆記本放本機、跑完寫回 Drive |
| EXTERNAL_AQI | 1 | 活動同步時打 Open-Meteo 抓 AQI |
| REPORT_DIR | 專案內 briefs/ | 報告輸出目錄（作者本機指向 Dropbox；Colab 版指到 Drive 的 garmincoach/reports） |
| REPORT_AUTO | 1 | 同步後自動寫報告 |
| REPORT_CSV | 1 | 單次報告附完整逐秒 CSV、年度總結附活動清單 CSV |
| REPORT_STEP_S | 0 | 報告內逐秒表間距（秒）；0 = 依時長自動 15 / 30 / 60 |
| REPORT_SUMMARY_DAYS | 365 | 年度總結涵蓋天數 |
| REPORT_LONG_HOURS | 2 | 標誌性紀錄中「長時間訓練」的門檻（小時） |

## 附錄 B　文件地圖

| 文件 | 用途 |
| --- | --- |
| `MANUAL.md` | 本說明書（repo 內的正本） |
| `README.md` | 使用說明與指令 |
| `HANDOFF.md` | 維護交接：現況表、資料流、設計決策、踩過的坑、變更紀錄 |
| `CLAUDE.md` | 給 Claude Code 的專案守則 |
| `.env.example` | 環境變數範本 |
| `colab/garmincoach.ipynb` | Colab 筆記本：Drive 掛載、clone、路徑指到 Drive、sync、報告、資料庫寫回 |
| `docs/WEB_PLAN.md` | 2026-10 的多人版網頁規劃（暫緩；內容描述的 AI 教練與 Telegram 已移除，僅供參考） |
