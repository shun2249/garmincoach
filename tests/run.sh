#!/usr/bin/env bash
# 跑全部離線測試（不打 Garmin / OpenAI）。都用資料庫複本，不會動到 data/garmin_coach.db。
set -eo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}   # 可用環境變數換直譯器（例如測 Python 3.12）
echo "== pipeline（合成資料：normalize / store / context / brief）"; $PY tests/test_pipeline.py | tail -1
echo "== coach（假 LLM：工具迴圈 / 記憶寫回 / 結束萃取）";        $PY tests/test_coach.py 2>/dev/null | tail -1
echo "== sync（假 Garmin：check 輕量檢查 / full 完整更新 / 報告策略）";   $PY tests/test_sync.py 2>/dev/null | tail -1
echo "== router（假 LLM：分流規則 / 跨模型上下文 / 模型選擇）";      $PY tests/test_router.py 2>/dev/null | tail -1
echo "== reuse（假 LLM + 假向量：相似問題重用 / 重新 / 不相關）";       $PY tests/test_reuse.py 2>/dev/null | tail -1
echo "== web（假子模型：網路搜尋閘門 / 快取 / 完整紀錄 / API 解析）";     $PY tests/test_web.py 2>/dev/null | tail -1
echo "== kb（假論文 + 假向量：float16 載入 / export↔download 往返 / sha256 / 論文清單重建）"; $PY tests/test_kb.py 2>/dev/null | tail -1
echo "== report（報告：單次 / 年度總結 / 標誌性紀錄段落與 CSV、逐秒步頻、PB 前 5 與時間線、after_sync 寫檔策略、backfill）"; $PY tests/test_report.py 2>/dev/null | tail -1
