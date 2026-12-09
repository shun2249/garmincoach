# Garmin Coach Reports — 交接文件

> 給下一個維護者（人或 Claude Code）。先看 §2 現況與 §10 坑，再動手。README.md 是使用說明、MANUAL.md 是完整說明書，本文件只放維護者需要的東西。

---

## 1. 專案一句話

把 Garmin Connect 的資料抓到本地 SQLite，整理成給 ChatGPT / Gemini 讀的訓練報告（單次訓練、一年總結、標誌性紀錄；Markdown + CSV）。程式不經過任何 AI、沒有常駐程式；可以在本機手動 / cron 跑，也可以整套跑在 Google Colab、資料放 Google Drive（§4.3）。

## 2. 目前狀態（2026-12-09）

| 項目 | 狀態 |
|---|---|
| Garmin 同步 | 正常。token 快取在 `~/.garminconnect`，資料從 2025-04-22 起（fenix 8）。101 天每日資料、364 筆活動（81 筆有分段 / 區間 / 天氣 / 逐秒細節，其餘只有清單摘要，`sync details` 可補）、2,070 筆指標歷史（含 `run_tolerance` 62 筆、`run_impact_load_7d` 364 筆） |
| 訓練報告 | 正常。`report.py`：單次 + 年度總結 + 標誌性紀錄寫到 `REPORT_DIR`（作者本機指向 `~/Dropbox/garmincoach-reports`，74 份單次報告；Colab 版寫進 Drive 的 `garmincoach/reports`）；`sync` / `sync check` / `sync full` 結尾自動產生 |
| 排程 | 沒有常駐程式。`sync check`（1 次呼叫）/ `sync full`（約 35 次）兩個入口，由 cron、手動或 Colab 筆記本跑 |
| Colab / Google Drive | 已做（2026-12-09）。`colab/garmincoach.ipynb`；上傳到 Drive 用的資料夾作者已整理在本機 `~/garmincoach-drive/`（`.env`、token、db、raw、reports）。筆記本從 GitHub clone，**改碼要 push 才生效** |
| 已移除 | Telegram bot（2026-12-09）；AI 教練對話（OpenAI）、論文知識庫、網路搜尋、brief 整理包（同日）。舊的 knowledge.db / knowledge_raw / export 移到作者本機 `~/garmincoach-archive/`；資料庫裡舊的 `conversations` / `messages` / `llm_calls` / `qa_cache` / `web_searches` 表還在，程式不再碰 |
| 測試 | `tests/run.sh` 三支離線測試（pipeline / sync / report）在 Python 3.10 與 3.12 都全過 |

## 3. 目錄與模組地圖

```
garmin_project/
├── garmin_coach/
│   ├── config.py            路徑與環境變數：DATA_DIR / DB_PATH（GARMIN_COACH_DB 可覆蓋）/ TOKEN_DIR / REPORT_*          40 行
│   ├── client.py            GarminClient：登入 / token、fetch_daily（8 端點）、活動、physio、profile、history、tolerance    180
│   ├── normalize.py         原始 JSON → 模型：單位、心率漂移、解耦、區間、分段、指標歷史（含跑步耐受度週 / 日聚合）     642
│   ├── models.py            DailyRecovery / TrainingSession / SessionFeedback / PhysioSnapshot / Split                   243
│   ├── store.py             SQLite：模型表自動建欄 + CONTEXT_DDL（profile / events / notes / interests / metric_history） 282
│   ├── external.py          Open-Meteo 空氣品質                                                                            44
│   ├── context.py           個人情境：profile kv、events、notes、interests、snapshot()                                      146
│   ├── sync.py              sync_daily / sync_activities / fill_details / sync_physio / sync_profile / sync_history /
│   │                        sync_running_tolerance / check_new / full_sync / reprocess                                   288
│   ├── report.py            單次 / 年度 / 標誌性紀錄報告、CSV、after_sync、backfill、README_TEXT                           1376
│   └── cli.py               argparse 指令入口                                                                             313
├── colab/garmincoach.ipynb  Colab 筆記本（掛載 Drive、clone、路徑指到 Drive、sync check|full、報告、資料庫寫回）
├── tests/                   run.sh / synth.py / test_pipeline / test_sync / test_report
├── scripts/mfa_login.py     非互動 MFA 登入
├── docs/WEB_PLAN.md         2026-10 的多人版規劃（暫緩；描述的教練與 Telegram 已移除）
├── data/                    （gitignore）garmin_coach.db、raw/（daily / activities / physio / physio/tolerance）、logs/
├── briefs/                  （gitignore）REPORT_DIR 的預設位置
├── .env                     （gitignore，chmod 600）Garmin 帳密與路徑；.env.example 是範本
├── README.md / MANUAL.md / CLAUDE.md / HANDOFF.md
```

## 4. 資料流

### 4.1 同步（Garmin → SQLite）
1. `client.fetch_daily(day)` 打 8 個端點（user_summary、sleep、hrv、rhr、stress、training_readiness、training_status、max_metrics），每個用 `safe()` 包，失敗回 None 並記 warning。
2. 原始 JSON 存 `data/raw/daily/YYYY-MM-DD.json`、`data/raw/activities/<id>/*.json`、`data/raw/physio/`。**sync_daily 會先把舊 raw 裡有、這次沒抓到的區塊合併回來**（端點暫時逾時不會把好資料蓋成空值，2026-10-20 修）。
3. `normalize_*` 轉成模型 → `store.upsert_*`。今天與昨天永遠重抓，其他天已存在就略過（`--force` 全抓）。
4. 活動另外抓 splits、weather、hr/power zones、逐秒 details（算心率漂移與 Pa:Hr / Pw:Hr 解耦）、Open-Meteo AQI；`--list-only` 只存清單欄位，之後 `fill_details` 補。
5. `sync_history` 抓一年指標序列（VO2max、LT、預測、耐力 / 爬坡、熱適應、跑步耐受度 weekly + daily）；`sync_running_tolerance` 只抓耐受度兩種聚合（2 次呼叫，raw 寫 `physio/tolerance/<日期>.json`），`sync activities|details` 抓到新跑步時自動帶。
6. `reprocess` 用本地 raw 重新 normalize，不打 API（`history_*.json` 與 `physio/tolerance/*.json` 依日期一起套用）。

### 4.2 訓練報告（report.py）
目的：使用者把檔案丟給 ChatGPT 網頁版問問題，所以要「完整但好讀」。
- `session_report(store, activity_id)`：運動員基準（profile 的 hr_zones / power_zones 邊界 + 本次 `hr_zone_s` / `power_zone_s` 併成一表）、摘要（模型欄位 + raw `summaryDTO` 的體力、BB 變化、impactLoad、totalWork、waterEstimated）、環境、raw `splitSummaries`（跑 / 走）、分段表（`Split`）、逐秒降採樣表（`TS_COLS` 改名；間距依時長 15 / 30 / 60 秒或 `--step`；含衝擊係數 `directImpactLoadFactor`）、主觀回饋、訓練日恢復 + 前 6 天到隔天趨勢、跑步耐受度段（跑步才有，見下）、13 項指標月趨勢（`METRIC_LABELS`，`METRIC_HIDDEN` 排除每日負荷）、近 14 天訓練、近 8 週量、個人情境（`Context.snapshot` + notes）、`GLOSSARY`。
- `year_report(store, days)`：`activities_between` 一年 → 依項目總覽、每月 / 每週（`_sport_group` 分 run / ride / swim / strength / other）、跑步月表（≥20 分的平均配速 / 衝擊負荷 / 心率 / 有氧效率 / Pa:Hr）與最佳、跑步耐受度年段、騎 / 游月表、指標與恢復月趨勢、個人情境；另寫 `year_summary_activities.csv`（`ACTIVITY_CSV_FIELDS`）。
- `milestones_report(store)`：全部活動。超過 `REPORT_LONG_HOURS` 的訓練、Garmin PR（`is_pr`）、`tolerance_milestones_section`（最高週衝擊負荷前 5、耐受度最高點）、`pb_categories()`（group / label / cond / score / fmt；跑步各距離最快配速、最長、爬升、負荷、單次衝擊負荷、功率；騎、游、重訓）前 5、最快公里分段、破紀錄時間線。
- 跑步耐受度（2026-11-26）：`metric_history` 的 `run_tolerance`（value = 耐受度 m，extra impact_load / distance_m / start / end；進行中的週一天一筆快照）與 `run_impact_load_7d`（value = 7 天滾動負荷，extra tolerance / distance_m / phrase）。`tolerance_weeks` 依眾數週幾正規化週起日、同週只留最新快照、標 `partial` / `through` / `clipped`（Garmin 自己的短週保留並加註「資料從 X 起（不足整週）」）；`tolerance_days`；`TOLERANCE_PHRASES` 翻譯片語（LOW_LOAD_(\d+)DAYS 用 regex）；`_fmt_metric` 把 `run_tolerance` 轉 km；`TrainingSession.impact_load` 來自 summaryDTO.impactLoad（只有抓細節的活動有）。
- 寫檔：`write_session_report` → `sessions/<YYYY-MM-DD_HHMM_sport_id>.md`（+ `.csv`），最新一筆再複製成 `latest_session.md`；`write_year_report` → `year_summary.md` + CSV；`write_milestones_report` → `milestones.md`；第一次寫目錄時產生資料夾的 `README.md`（`README_TEXT`）。
- `after_sync(store, new_ids, force_summary)`：有細節（sources 含 activity）的新 id 各寫一份；list-only 略過；總結與標誌性紀錄在有新報告 / 不存在 / `summary_stale` 超過 24 小時 / `force_summary` 時重寫。失敗只記 log 不讓同步失敗。`backfill(days, limit, force)` 替有細節、沒有檔的舊活動補寫，`--force` 已有檔也重寫（格式更新後用）。
- 坑：Garmin 逐秒 `directRunCadence` 是單腳值，`directDoubleCadence` 才是步 / 分；`multi_sport` 顯示 km/h；`eventType` 全是 uncategorized，比賽只能靠 events 表。

### 4.3 排程與 Colab（2026-12-09）
- bot 時代的兩個排程迴圈變成 `sync.py` 的兩個函式與 CLI：`check_new`（`sync check`：抓 3 天活動清單 1 次呼叫，有新 id 才 `sync_daily` 今昨兩天 + 新活動有跑步則 `sync_running_tolerance` + `after_sync`；沒新活動但總結超過 24 小時也重寫總結）與 `full_sync`（`sync full`：daily 3 天 + activities + physio + profile + history 365，`after_sync(force_summary=True)`；約 35 次呼叫）。`--days` 沒給就是 3 天；`--no-report` 關報告。`tests/test_sync.py` 用假 Garmin 函式驗呼叫順序與報告策略。
- cron 範例：`*/30 * * * * cd ~/garmin_project && .venv/bin/python -m garmin_coach sync check >> data/logs/sync.log 2>&1`、`0 8 * * * ... sync full >> data/logs/sync.log 2>&1`。
- Colab：`colab/garmincoach.ipynb`（11 格）。Drive 資料夾 `garmincoach/`：`.env`（或 Colab Secrets `GARMIN_EMAIL` / `GARMIN_PASSWORD`，有的話優先）、`tokens/garmin_tokens.json`、`data/`（`garmin_coach.db` + `raw/` + `backups/`）、`reports/`。環境變數：`GARMIN_COACH_DATA`（Drive 的 data）、`GARMIN_COACH_DB`（Colab 本機 `/content/gc_local/garmin_coach.db`，第 5 格從 Drive 複製進來、第 7 格寫回並留 7 份備份）、`GARMINTOKENS`（Drive 的 tokens）、`REPORT_DIR`（Drive 的 reports）。`load_dotenv` 不覆蓋已存在的環境變數，所以 Drive 上 `.env` 裡的路徑會被筆記本蓋掉。
- 坑：Drive 的 FUSE 掛載對 SQLite 的鎖與 rename 不可靠，資料庫不要直接開在 Drive 上；寫回時先寫 `.db.tmp` 再 `os.replace`，失敗退回直接複製，最後 `drive.flush_and_unmount()`。Colab 的 Python 是 3.12：`PY=<3.12 直譯器> tests/run.sh` 全過（用 uv 建的 3.12 venv）；本機用假 Drive 目錄 + 真實 `sync check` 走過一次路徑覆蓋。Garmin 從 Google 的 IP 登入沒實測過，token 從電腦複製過去可省掉在 Colab 登入。一般 Colab 沒有排程（只有付費的 Colab Enterprise 有），要全自動就用常開機器的 cron。電腦與 Colab 不要同時對同一份資料庫同步（後寫回的蓋掉前面的）。

## 5. 資料庫（data/garmin_coach.db）

| 表 | 來源 | 重點欄位 |
|---|---|---|
| daily_recovery (約 60 欄) | 模型 DailyRecovery | hrv_*、resting_hr、sleep_*、stress_*、bb_*、readiness_*、recovery_time_hours、vo2max_*、acute/chronic_load、acwr、heat_acclimation_pct、steps… |
| activities (約 60 欄) | 模型 TrainingSession | 配速/功率/心率、hr_zone_s/power_zone_s（JSON）、hr_drift_pct、pa/pw_hr_decoupling_pct、跑步動態、TE、training_load、impact_load、天氣、aqi_us、pm25、海拔、splits（JSON）、detail_level、is_pr |
| session_feedback | 使用者主觀（`log`） | activity_id, rpe, feeling, pain, sick, notes |
| physio_snapshots | 生理指標快照 | lt_hr, lt_pace_s_per_km, run_ftp_w, cycling_ftp_w, pred_*_s, endurance_score, hill_score |
| metric_history | 一年指標序列 | date, metric, value, extra（pred_5k_s、lt_pace_s_per_km、vo2max_run、heat_acclimation_pct、run_tolerance、run_impact_load_7d…）；PK (date, metric) |
| profile | kv | garmin_body、sleep_window、hr_zones、power_zones、latest_weight、devices、home_location（可手動 set） |
| events | 使用者（`context event`） | kind(race/travel/family/work/illness/injury/constraint), title, start/end_date, status(active/done/cancelled), priority(A/B/C 或 NULL), notes |
| notes | 使用者（`context note`） | category(injury/illness/status/recovery/race_progress/preference/insight), content, source, active, expires_at |
| interests | 使用者（`context interest`） | term, count, definition, notes, first/last_seen |

欄位由 Pydantic 模型自動產生；**在 models.py 加欄位，store 啟動時會自動 ALTER TABLE**。巢狀資料存 JSON 字串。作者的資料庫裡還有舊版 AI 教練的 `conversations` / `messages` / `llm_calls` / `qa_cache` / `web_searches`（25 段對話、280 次模型呼叫的歷史），程式已不建立也不讀寫，想清掉 `DROP TABLE` 即可。

## 6. 設定（.env）

| 變數 | 說明 |
|---|---|
| GARMIN_EMAIL / GARMIN_PASSWORD | 只在 token 失效時用 |
| GARMIN_IS_CN / GARMINTOKENS / GARMIN_WEATHER_UNITS / GARMIN_API_PAUSE | garmin.cn（0）/ token 目錄（~/.garminconnect）/ 天氣單位（imperial）/ 呼叫間隔（0.4 s） |
| GARMIN_COACH_DATA / GARMIN_COACH_DB | 資料目錄（data/）/ 資料庫檔（預設在資料目錄下）；Colab 筆記本用這兩個把 raw 放 Drive、資料庫放本機 |
| EXTERNAL_AQI | 活動同步時打 Open-Meteo（1） |
| REPORT_DIR / REPORT_AUTO / REPORT_CSV / REPORT_STEP_S / REPORT_SUMMARY_DAYS / REPORT_LONG_HOURS | 報告目錄（作者本機 ~/Dropbox/garmincoach-reports，Colab 版是 Drive 的 garmincoach/reports；預設 briefs/）/ 同步後自動寫（1）/ 附 CSV（1）/ 逐秒表間距（0 = 自動）/ 總結天數（365）/ 標誌性紀錄的長時間門檻（2 小時） |

秘密只放 `.env`（gitignore、chmod 600）。**不要在任何輸出、commit、文件裡印出密碼**；要改 `.env` 直接寫檔。

## 7. 操作手冊

### 日常
```bash
cd ~/garmin_project
.venv/bin/python -m garmin_coach sync check            # 排程用：1 次呼叫看有沒有新訓練，有才補細節、今昨恢復、耐受度並寫報告
.venv/bin/python -m garmin_coach sync full             # 每天一次完整更新（約 35 次呼叫），一定重寫年度總結與標誌性紀錄
.venv/bin/python -m garmin_coach sync daily && .venv/bin/python -m garmin_coach sync activities --days 2
.venv/bin/python -m garmin_coach context show          # 看個人情境
.venv/bin/python -m garmin_coach context note list / event list / interest list
.venv/bin/python -m garmin_coach log latest --rpe 7 --feeling "..." --pain "..."
.venv/bin/python -m garmin_coach show activity 25147305678 / show day 2026-12-08
```

### 排程（cron / Colab）
- 沒有常駐程式。常開的 Linux 機器用 cron（§4.3 的兩行）。
- Colab：打開 `colab/garmincoach.ipynb`（GitHub 上的檔案可直接用 colab.research.google.com/github/... 開）→ MODE 選 check 或 full → 全部執行。
- Garmin token 失效需要 MFA 時：電腦跑 `python -m garmin_coach login`（互動）或 `scripts/mfa_login.py`（非互動）；Colab 用筆記本最後的「登入」格，或把電腦的 `garmin_tokens.json` 上傳到 Drive 的 `tokens/`。

### 訓練報告（給 ChatGPT 讀）
```bash
python -m garmin_coach report all                 # 最近一次訓練 + 年度總結 + 標誌性紀錄 → REPORT_DIR（含 CSV）
python -m garmin_coach report session 25147305678 --step 30
python -m garmin_coach report year --days 180
python -m garmin_coach report milestones --hours 2
python -m garmin_coach report backfill --days 365 # 替有細節、還沒有檔的舊訓練補寫（--force 已有檔也重寫：報告格式更新後用）
python -m garmin_coach sync tolerance --days 365  # 只更新跑步耐受度（週累計 + 每日 7 天負荷，2 次呼叫）
python -m garmin_coach report dir
```
平常不用手動：`sync` / `sync check` / `sync full` 結尾會自動寫。本機版 Dropbox 用戶端要在跑（`dropbox status`）檔案才會同步到手機；Colab 版直接寫進 Drive。

### 補舊活動的細節
```bash
python -m garmin_coach sync activities --from 2025-04-22 --to 2026-08-31 --list-only   # 先補清單（快）
python -m garmin_coach sync details --min-km 15 --days 365 --limit 20                  # 再分批補細節（每筆約 5 次呼叫）
```

### 改了 normalize 之後
`python -m garmin_coach reprocess`（不打 API），再 `report backfill --days 365 --force` 重寫報告。

### 備份
`sqlite3 data/garmin_coach.db ".backup /path/backup.db"`；`.env` 與 `~/.garminconnect` 一起存；`raw/` 建議一起（重抓有 429 風險）。Colab 版每次寫回在 Drive `data/backups/` 留 7 份。

## 8. 測試

| 測試 | 內容 |
|---|---|
| tests/test_pipeline.py | 合成 Garmin JSON → normalize → store → context；單位換算、解耦計算、snapshot |
| tests/test_sync.py | 假 Garmin 函式走 `check_new` / `full_sync`：呼叫順序與次數、有無新活動時的報告策略、總結過期重寫、`--days`、`report=False` |
| tests/test_report.py | 訓練報告：單次 / 年度總結 / 標誌性紀錄段落與 CSV、PB 前 5 排序與破紀錄時間線、逐秒步頻（單腳 ×2 / 雙腳）、配速或速度呈現、跑步耐受度（週分組、切齊 bucket、短週加註、片語翻譯）、after_sync 寫檔策略（list-only 不寫、總結 24 小時）、backfill、空資料庫 |

都用 `data/garmin_coach.db` 的複本（`TEST_DB` 可指定）；沒有真實資料庫或 `TEST_SYNTH=1` 時用 `tests/synth.py` 合成。`PY=<直譯器> tests/run.sh` 換 Python。

## 9. 已知問題與限制

1. 舊活動只有摘要（364 筆裡約 280 筆 list 級）；`sync details` 可補，補齊時才會寫報告。
2. Garmin 沒有 LT1，只有乳酸閾值（LT2）。
3. Garmin 對短時間大量請求敏感（429）；`API_PAUSE_SECONDS=0.4`，不要重複登入。
4. 活動若 Garmin 沒給天氣（室內、部分舊活動），weather 欄位為空；Open-Meteo 歷史天氣回填還沒做。
5. 筆記沒有自動過期清理（expires_at 有欄位）；久了要手動 `context note rm`。
6. `sync check` / `sync full` 預設只抓 3 天（`--days N` 可改）；沒有常駐程式，一般 Colab 沒有排程，要全自動得用 cron。
7. Colab 版每次執行都把資料庫整個複製到本機再寫回；電腦與 Colab 不要同時對同一份資料庫同步。
8. Garmin 從 Google 的 IP 登入沒實測。

## 10. 設計決策與踩過的坑（不要再踩）

- **Garmin 單位**：天氣 °F/mph；`recoveryTime` 是分鐘（曾誤當小時）；`lactateThresholdSpeed` 是 m/s ÷ 10（要 ×10，驗證 4:41/km 正確）；體重公克；步幅 cm；耐受度與衝擊負荷公尺（報告轉 km）。
- **MFA**：非互動環境 `input()` 會 EOF，用 `scripts/mfa_login.py` 等驗證碼檔案。
- **sync 不要蓋空值**：端點暫時逾時曾把好資料蓋成空；舊 raw 合併回來（2026-10-20）。
- **逐秒步頻**：`directRunCadence` 單腳值，`directDoubleCadence` 才是步 / 分（2026-11-21）。
- **跑步耐受度的假週**（2026-11-26）：Garmin 查詢範圍第一個 bucket 從起日切齊，每天滑動抓取就累積出假「週」。第一版把所有非週日起的列都丟掉，結果連 Garmin 自己給的真短週（週一起 6 天）也刪了；現在 normalize 只丟最早一筆非眾數週幾的列，報告端 `tolerance_weeks` 正規化週起日並標 `clipped`。
- **list-only 不寫報告**：沒有細節的活動 `after_sync` 略過，`fill_details` 補齊時才寫。
- **總結 24 小時策略**：`sync check` 沒新活動就什麼都不寫；`sync full` 一定重寫。
- **測試用複本**：真實 `garmin_coach.db` 不在測試裡改；測試塞的合成指標列用同 PK 覆蓋、斷言寫得對真實資料也成立。
- **Drive 上的 SQLite**：Colab 的 Drive 掛載不要直接開資料庫；複製到本機再寫回（§4.3）。
- **公開 repo**：文件與測試不放個人資料（email、住家、分享連結）；範例用假資料。

## 10a. 資安

**秘密**：只有 Garmin 帳密（`.env`，600、gitignore）與 OAuth token（`~/.garminconnect/` 700、檔 600）。git 全歷史確認沒有密碼（只有 .env.example 的佔位字串）。home 目錄本身是個沒有 remote 的 git repo，已在 `~/.git/info/exclude` 排除 `garmin_project/` 與 `.garminconnect/`。
**曾經過聊天的秘密**：Garmin 密碼、以及已停用的 OpenAI key 與 Telegram token，都曾貼在 Claude Code 對話裡（逐字稿在 `~/.claude/projects/…jsonl`，600）。如果要徹底，Garmin 改密碼；OpenAI key 與 Telegram token 去各平台撤銷。
**攻擊面**：沒有任何對外監聽的程式、沒有 AI 服務金鑰。Colab 版的秘密在你自己的 Drive（`garmincoach/.env`）或 Colab Secrets，筆記本的輸出格不要連同結果分享出去。
**程式面**：SQL 只有內部表名 / 欄名用 f-string，使用者值全部參數化；HTTP 呼叫有 timeout（Open-Meteo 10 s）；log 不含秘密。
**對外連線**：connect.garmin.com（讀）、open-meteo.com（活動經緯度與時間）；Colab 版多 GitHub 與 Google Drive。報告本身含個人情境，丟給 ChatGPT 前自己看一眼。

## 11. 變更紀錄（git log，舊→新）

| commit | 內容 |
|---|---|
| 1e74ea3 | 資料層、SQLite、記憶層、訓練後整理包 |
| 5d38850 | 用真實 Garmin 資料修單位；熱適應；reprocess |
| 74c4de2 | AI 教練三層工具、chat 迴圈、profile/history 同步 |
| e5aebc8 / 27192bf | 萃取去重；Responses API；token/費用追蹤；便宜萃取模型 |
| cb9f7b6 | 預設 gpt-6-luna；rpe=0 清除；名詞正規化 |
| 694ad9e / d9baa14 | 論文知識庫 RAG、search_knowledge、--retry-errors |
| b04af9e | preflight 健康狀態永遠是今天 |
| 8540f10 | 萃取筆記只記 Garmin 沒有的 |
| 4050ca2 | chat --continue 接續對話 |
| a002164 / 2fa0dfb / 91f9b7a | Telegram bot；@username 白名單；重啟接續、補結束舊對話、sync 保留舊資料 |
| 23cb966 | update_event 可設 priority/title；priority 限 A/B/C |
| 0449fa0 … 62d2eb8 | kb 主題加分與證據等級加權；記憶合併；sync details 補細節；finish 容錯與 RPE 解析 |
| ec50cd2 | 網路搜尋 search_web：websearch.py、pricing.py、web_searches 表、閘門/快取/紀錄、/web 與 `web` 指令、tests/test_web.py |
| 90812be / 42d080c | 回覆篇幅 300–1500；MANUAL.md 產品說明書 |
| 045c85e | 開新對話自動 sync（移除 /sync）；回答不標論文出處；閒置 30 分鐘；結束訊息只留摘要 |
| （公開版） | 公開到 GitHub：README 改成新使用者導向、MIT 授權、tests/synth.py 合成資料庫（沒有真實 DB 也能跑測試）、WEB_SEARCH_COUNTRY/TIMEZONE 可設定、文件去除個人識別資料、git 歷史從單一 commit 重新開始；知識庫發布：`kb export` / `kb download`（float16 打包 69 MB，GitHub Release）、`kb manifest` / `kb build --manifest`（`kb/papers.tsv` 論文清單）、tests/test_kb.py |
| （2026-11-21） | 訓練報告 `report.py`（單次 + 年度總結 + 標誌性紀錄 milestones.md，Markdown + CSV → REPORT_DIR / Dropbox）、`report` 指令、sync 後 `after_sync`、bot 每小時檢查 `AUTO_SYNC_MINUTES` + 每天 `DAILY_SYNC_AT` 完整更新 + 新報告推送、`/report`、`is_pr` 欄位、逐秒步頻改雙腳值、tests/test_report.py |
| （2026-11-26） | 跑步耐受度詳細資料：`run_impact_load_7d`（每日 7 天滾動負荷 + Garmin 狀態片語）、`TrainingSession.impact_load`、三份報告各加「跑步耐受度」段落、逐秒衝擊係數、PB 類別「最高單次衝擊負荷」、`sync tolerance` / `sync_running_tolerance`（新跑步自動帶）、`report backfill --force` |
| （2026-12-09） | 移除 Telegram（bot、排程迴圈、systemd、botctl、test_telegram、python-telegram-bot）；`sync check` / `sync full`（`sync.check_new` / `full_sync`）+ `tests/test_sync.py`；`GARMIN_COACH_DB` / `GARMIN_COACH_KB` 路徑覆蓋；`colab/garmincoach.ipynb`（Colab + Google Drive）；`tests/run.sh` 可用 `PY=` 換直譯器 |
| （2026-12-09） | 移除 Telegram（bot、排程迴圈、systemd、botctl、test_telegram、python-telegram-bot）；`sync check` / `sync full`（`sync.check_new` / `full_sync`）+ `tests/test_sync.py`；`GARMIN_COACH_DB` 路徑覆蓋；`colab/garmincoach.ipynb`（Colab + Google Drive）；`tests/run.sh` 可用 `PY=` 換直譯器 |
| （2026-12-09） | 移除 AI 教練對話（coach / tools / pricing、`chat` / `cost` / `tool`、scripts/ask.py）、論文知識庫（knowledge、`kb`、kb/papers.tsv）、網路搜尋（websearch、`web`）、brief 整理包；store 不再建對話 / 記帳 / 快取表；requirements 只剩 garminconnect / pydantic / requests / python-dotenv；測試剩 pipeline / sync / report；文件全面改寫 |

## 12. 路線圖（還沒做）

1. Open-Meteo 歷史天氣回填；地形分類。
2. 每週摘要（週負荷、恢復趨勢、指標變化）另寫一份檔到 REPORT_DIR。
3. 筆記過期與整併（`notes.expires_at`）。
4. 多人版網頁（`docs/WEB_PLAN.md`）**暫緩**，且其前提（AI 教練、Telegram）已移除，要做得重新規劃。

## 13. 接手檢查清單

```bash
cd ~/garmin_project && git status && git log --oneline -3
ls -la .env && grep -c . .env                      # 秘密都在（只有 Garmin 帳密與路徑）
.venv/bin/python -m garmin_coach stats             # DB 正常
.venv/bin/python -m garmin_coach sync check        # Garmin token 還有效（失效會要 MFA）、排程入口可跑（1 次呼叫）
tests/run.sh                                       # 三支離線測試
ls -lt $REPORT_DIR | head                          # 報告有在更新
```
