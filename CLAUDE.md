# CLAUDE.md — 給 Claude Code 的專案守則

先讀 `HANDOFF.md`（現況、模組地圖、坑）。README.md 是使用說明；`MANUAL.md` 是完整產品說明書（交接用），改功能後同步更新對應段落。

## 環境
- Python 3.10，一律用 `.venv/bin/python`；指令入口 `python -m garmin_coach ...`。Colab 是 Python 3.12，`PY=<直譯器> tests/run.sh` 可換直譯器跑測試。
- 秘密只在 `.env`（gitignore）。**絕對不要**在輸出、commit、文件印出 Garmin 密碼、OpenAI key；要改就直接寫檔。
- `data/`、`briefs/`、`.env` 不進 git。
- 這個 repo 是公開的：文件與測試不要寫進任何個人資料（email、住家位置、真實對話內容、Drive 分享連結）；範例用假資料。

## 改程式的規矩
- 介面文字（CLI、教練提示、報告）用繁體中文；程式註解中文即可。
- 改 `models.py` 欄位 → store 會自動 ALTER；改 `normalize.py` → 跑 `python -m garmin_coach reprocess` 回填。
- 改工具（`tools.py`）要同步改 `TOOL_SPECS` schema；模型常亂填欄位，驗證放在工具層。
- 網路搜尋（`search_web`）的閘門門檻（WEB_KB_FLOOR、WEB_CACHE_*）是用真實向量校準過的（HANDOFF §4.5），改 embedding 模型或知識庫大改後要重新校準。
- 報告格式改了用 `report backfill --days 365 --force` 重寫全部檔案。
- 每個功能做完 `tests/run.sh`，通過再 commit；commit 訊息英文一行為主。Colab 筆記本從 GitHub clone，改碼要 push 才會生效（push 前先問使用者）。

## 測試與驗證
- 真實對話測試用 `scripts/ask.py --copy "..."`（資料庫複本），不要污染真實記憶。
- 驗證教練回答時，對照資料庫數字與 `data/knowledge.db` 的引用是否存在。
- Garmin API 有 429 風險：不要重複登入、不要大量重抓；`sync` 已有節流。`sync full` 約 35 次呼叫，測試時一天跑一次就好。

## 排程與 Colab（Telegram 已於 2026-12-09 移除）
- 沒有常駐程式。排程入口兩個：`sync check`（1 次呼叫看有沒有新訓練，有才補細節、今昨恢復、跑步耐受度並寫報告）、`sync full`（每日完整更新並重寫年度總結與標誌性紀錄）。
- `colab/garmincoach.ipynb`：掛載 Google Drive → clone 本 repo → 用 `GARMIN_COACH_DATA` / `GARMIN_COACH_DB` / `GARMIN_COACH_KB` / `GARMINTOKENS` / `REPORT_DIR` 把資料指到 Drive（SQLite 複製到 Colab 本機、跑完寫回）→ `sync check|full` → 報告寫進 Drive。
- 改了路徑設定（`config.py` 的 DATA_DIR / DB_PATH / KB_DB_PATH / TOKEN_DIR / REPORT_DIR）要連筆記本第 4 格一起改。

## 常見任務入口
- 同步：`sync check` / `sync full` / `sync daily` / `sync activities --days N` / `sync all` / `sync tolerance --days N`（只更新跑步耐受度）
- 看 AI 拿到什麼：`tool preflight`、`tool get_health_status`
- 記憶：`context show|note|event|interest`
- 知識庫：`kb download`（抓發布版）/ `kb search` / `kb build --manifest`（照 kb/papers.tsv 重建）/ `kb build --topics X` / `kb stats`；發布新版：`kb export` + `kb manifest`（HANDOFF §7）
- 報告（給 ChatGPT 讀）：`report all` / `report session ID` / `report year` / `report milestones` / `report backfill --days N [--force]`，寫到 REPORT_DIR（Dropbox 或 Google Drive）；`sync` / `sync check` / `sync full` 結尾會自動產生（`report.after_sync`）
- 網路搜尋：`web list` / `web show ID`；`web search "..." --reason ...` 會真的上網（花錢）並寫進真實資料庫，測試請用 `scripts/ask.py --copy`
