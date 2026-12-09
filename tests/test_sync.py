"""sync.check_new / sync.full_sync（排程用的輕量檢查與完整更新）離線測試：假 Garmin 函式、資料庫複本，報告寫到暫存目錄。"""
import os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
def _tmp(env, suffix):
    p = os.environ.get(env)
    return p or tempfile.mkstemp(prefix="garmin_coach_", suffix=suffix)[1]
from tests.synth import ensure_test_db
DB = ensure_test_db(_tmp("TEST_DB", ".db"))
from garmin_coach import config
config.REPORT_DIR = Path(tempfile.mkdtemp(prefix="garmin_coach_reports_"))   # 報告寫到暫存，不碰真實目錄
config.REPORT_AUTO = True
import garmin_coach.sync as GS
from garmin_coach.store import Store

calls: list[str] = []
NEW: list[int] = []
SUMMARIES = ("year_summary.md", "milestones.md")
with Store(DB) as store:
    detailed = [a for a in store.recent_activities(20) if "activity" in a.sources][0]

    def fake_acts(client, store, start, end, collect=None, **k):
        calls.append("activities")
        if collect is not None and NEW:
            collect.append(detailed.activity_id)
        return len(NEW)

    def fake_daily(client, store, start, end, **k):
        calls.append(f"daily:{(end - start).days + 1}"); return 2
    GS.sync_activities, GS.sync_daily = fake_acts, fake_daily
    GS.sync_running_tolerance = lambda client, store, days=35: calls.append("tolerance") or 2      # 新活動是跑步才會多這一步
    GS.sync_physio = lambda client, store, day=None: calls.append("physio")
    GS.sync_profile = lambda client, store: calls.append("profile") or {}
    GS.sync_history = lambda client, store, days=365: calls.append(f"history:{days}") or 7
    client = object()

    # 輕量檢查：有新活動 → 補今昨每日資料（跑步再加耐受度）、寫 1 份單次報告，年度總結也一起產生
    NEW[:] = [1]
    r = GS.check_new(client, store); print("check_new(new) |", calls, r["new"], len(r["reports"]))
    expect = ["activities", "daily:2"] + (["tolerance"] if "run" in (detailed.sport or "") else [])
    assert calls == expect and r["new"] == [detailed.activity_id] and len(r["reports"]) == 1, calls
    assert Path(r["reports"][0]["md"]).exists() and all((config.REPORT_DIR / f).exists() for f in SUMMARIES)
    # 沒新活動、總結不過期 → 只有 1 次活動清單呼叫，不寫任何東西
    NEW[:] = []; calls.clear()
    r = GS.check_new(client, store); assert calls == ["activities"] and r["new"] == [] and r["reports"] == [] and r["summary"] is None, (calls, r)
    # 沒新活動但總結超過 24 小時 → 重寫總結
    for f in SUMMARIES:
        os.utime(config.REPORT_DIR / f, (time.time() - 90000, time.time() - 90000))
    calls.clear(); r = GS.check_new(client, store); assert calls == ["activities"] and r["summary"] and r["reports"] == [], (calls, r)
    # report=False → 有新活動也不寫
    NEW[:] = [1]; calls.clear(); r = GS.check_new(client, store, report=False); assert r["reports"] == [] and r["summary"] is None and calls[0] == "activities"

    # 完整更新：每日 3 天 + 活動 + 體能 + 身體資料 + 一年指標；沒有新活動也一定重寫年度總結與標誌性紀錄
    NEW[:] = []
    for f in SUMMARIES:
        os.utime(config.REPORT_DIR / f, (time.time() - 100, time.time() - 100))
    before = {f: (config.REPORT_DIR / f).stat().st_mtime for f in SUMMARIES}
    calls.clear()
    r = GS.full_sync(client, store); print("full_sync |", calls, {k: r[k] for k in ("daily", "activities", "history", "new")})
    assert calls == ["daily:3", "activities", "physio", "profile", "history:365"], calls
    assert r["new"] == [] and r["reports"] == [] and r["summary"] and r["milestones"]
    assert all((config.REPORT_DIR / f).stat().st_mtime > before[f] for f in SUMMARIES), "完整更新一定重寫年度總結與標誌性紀錄"
    calls.clear(); GS.full_sync(client, store, days=7); assert calls[0] == "daily:7"           # --days 給 7 → 每日抓 7 天
    NEW[:] = [1]; calls.clear()
    r = GS.full_sync(client, store); assert r["new"] == [detailed.activity_id] and len(r["reports"]) == 1   # 有新活動 → 多 1 份單次報告
    calls.clear(); r = GS.full_sync(client, store, report=False); assert r["reports"] == [] and r["summary"] is None and len(calls) == 5
print("ALL OK (sync)")
