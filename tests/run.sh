#!/usr/bin/env bash
# 跑全部離線測試（不打 Garmin）。都用資料庫複本或合成資料，不會動到 data/garmin_coach.db。
set -eo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}   # 可用環境變數換直譯器（例如測 Python 3.12）
echo "== pipeline（合成資料：normalize / store / context）"; $PY tests/test_pipeline.py | tail -1
echo "== sync（假 Garmin：check 輕量檢查 / full 完整更新 / 報告策略）"; $PY tests/test_sync.py 2>/dev/null | tail -1
echo "== report（報告：單次 / 年度總結 / 標誌性紀錄段落與 CSV、逐秒步頻、PB 前 5 與時間線、after_sync 寫檔策略、backfill）"; $PY tests/test_report.py 2>/dev/null | tail -1
