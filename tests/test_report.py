"""訓練報告（report.py）離線測試：單次報告 / 年度總結的段落與 CSV、逐秒步頻、配速顯示、after_sync 的寫檔策略、backfill。
用資料庫複本或合成資料（TEST_SYNTH=1），報告寫到暫存目錄，不碰真實 REPORT_DIR。"""
import csv, os, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
def _tmp(env, suffix):
    p = os.environ.get(env)
    return p or tempfile.mkstemp(prefix="garmin_coach_", suffix=suffix)[1]
from tests.synth import ensure_test_db
DB = ensure_test_db(_tmp("TEST_DB", ".db"))
from datetime import date, timedelta
from garmin_coach import report as R
from garmin_coach.store import Store

out = Path(tempfile.mkdtemp(prefix="garmin_coach_reports_"))

with Store(DB) as store:
    # ---- 單次訓練報告（最近一次）
    r = R.write_session_report(store, None, out)
    md = Path(r["md"]).read_text(encoding="utf-8")
    for h in ("## 運動員基準", "## 本次訓練摘要", "### 環境", "## 分段", "## 逐秒資料", "## 生理恢復", "## 體能指標", "## 近 14 天其他訓練", "### 近 8 週訓練量",
              "## 個人情境", "## 附錄：名詞解釋", "> 這份檔案是從 Garmin"):
        assert h in md, h
    assert r["md"].endswith(f"_{r['activity_id']}.md") and "/sessions/" in r["md"]
    assert (out / "latest_session.md").read_text(encoding="utf-8") == md, "最新一筆要複製成 latest_session.md"
    assert (out / "README.md").exists()
    if r["samples"]:
        rows = list(csv.DictReader(open(r["csv"], encoding="utf-8")))
        assert len(rows) == r["samples"] and "hr_bpm" in rows[0] and "t_s" in rows[0], "CSV 是全部逐秒樣本"
        assert (out / "latest_session.csv").exists()
        assert f"原始樣本 {r['samples']} 筆" in md
    print(f"session: {r['chars']} 字, 逐秒 {r['samples']} 筆, step {r['step_s']}s")

    # 指定 id、不附 CSV、不是最新 → 不動 latest
    older = store.recent_activities(5)[-1]
    before = (out / "latest_session.md").stat().st_mtime
    r2 = R.write_session_report(store, older.activity_id, out, with_csv=False)
    assert r2["csv"] is None and r2["activity_id"] == older.activity_id and (out / "latest_session.md").stat().st_mtime == before

    # ---- 逐秒：Garmin directRunCadence 是單腳值 → 有 directDoubleCadence 用它，沒有就 ×2
    fake = {"details": {"metricDescriptors": [{"key": "sumDuration", "metricsIndex": 0}, {"key": "directRunCadence", "metricsIndex": 1},
                                              {"key": "directHeartRate", "metricsIndex": 2}, {"key": "directSpeed", "metricsIndex": 3}, {"key": "sumDistance", "metricsIndex": 4}],
                        "activityDetailMetrics": [{"metrics": [t, 85 + (t % 2), 120 + t, 3.0, 3.0 * t]} for t in range(0, 60)]}}
    names, samples = R.timeseries(fake)
    assert samples[0]["cadence_spm"] == 170 and "cadence_spm" in names and "run_cadence_half_spm" in names
    hdr, rows = R.downsample(samples, 15, "running")
    assert hdr[0] == "時間" and "步頻" in hdr and "HR" in hdr and "配速/速度" in hdr and len(rows) == 4, (hdr, len(rows))
    assert rows[0][hdr.index("步頻")] == "171" and rows[0][hdr.index("配速/速度")] == "5:33/km" and rows[0][hdr.index("km")] == "0.04"
    fake2 = {"details": {"metricDescriptors": [{"key": "sumDuration", "metricsIndex": 0}, {"key": "directRunCadence", "metricsIndex": 1}, {"key": "directDoubleCadence", "metricsIndex": 2}],
                         "activityDetailMetrics": [{"metrics": [0, 85, 172]}]}}
    _, s2 = R.timeseries(fake2); assert s2[0]["cadence_spm"] == 172, "有雙腳值就用雙腳值"
    assert R.timeseries({}) == ([], []) and R.downsample([], 30, "running") == ([], [])

    # ---- 配速 / 速度呈現
    assert R.speed_text("running", 3.0) == "5:33/km" and R.speed_text("walking", 1.5) == "11:07/km"
    assert R.speed_text("cycling", 8.0) == "28.8 km/h" and R.speed_text("multi_sport", 5.0) == "18.0 km/h" and R.speed_text("indoor_cycling", None, 150.0) == "24.0 km/h"
    assert R.speed_text("lap_swimming", None, 1500.0) == "2:30/100m" and R.fmt_pace100(None) == "-"
    assert R.auto_step(1000) == 15 and R.auto_step(3600) == 30 and R.auto_step(7200) == 60

    # ---- 年度總結
    y = R.write_year_report(store, out)
    ymd = Path(y["md"]).read_text(encoding="utf-8")
    for h in ("## 運動員基準", "## 總覽（依項目）", "## 每月訓練量", "## 每週訓練量", "## 跑步", "## 體能指標趨勢", "## 恢復與健康", "## 體重紀錄", "## 賽事", "## 傷病與限制",
              "## 個人情境", "## 全部活動清單", "## 附錄：名詞解釋", "個人最佳（一年內）"):
        assert h in ymd, h
    assert y["activities"] > 0 and y["md"].endswith("year_summary.md")
    rows = list(csv.DictReader(open(y["csv"], encoding="utf-8")))
    assert len(rows) == y["activities"] and "training_load" in rows[0] and "hr_zone_s" in rows[0]
    assert f"全部活動清單（{y['activities']} 筆" in ymd
    print(f"year: {y['start']}~{y['end']} {y['activities']} 筆, {y['chars']} 字")
    y90 = R.year_report(store, days=90)[1]; assert (y90["end"] - y90["start"]).days == 89

    # ---- 標誌性訓練紀錄（全部資料）
    all_acts = store.activities_between(date(1970, 1, 1), date.today())
    m = R.write_milestones_report(store, out)
    mmd = Path(m["md"]).read_text(encoding="utf-8")
    for h in ("## 運動員基準", f"## 超過 {m['hours']:g} 小時的訓練（{m['long']} 筆）", "## Garmin 標記的個人紀錄", "## 個人最佳（各類別前 5 名）", "### 跑步", "#### 最長距離",
              "## 破紀錄時間線", "## 附錄：名詞解釋"):
        assert h in mmd, h
    assert m["md"].endswith("milestones.md") and m["activities"] == len(all_acts)
    assert m["long"] == sum(1 for a in all_acts if (a.duration_s or 0) > 7200) and m["prs"] == sum(1 for a in all_acts if a.is_pr)
    cats = R.pb_categories()
    run_long = next(c for c in cats if c["group"] == "跑步" and c["label"] == "最長距離")
    top = R.pb_top(all_acts, run_long)
    assert 1 <= len(top) <= 5 and all(top[i].distance_m >= top[i + 1].distance_m for i in range(len(top) - 1)), "前 5 名由大到小"
    ev = R.pb_timeline(all_acts, [run_long])
    assert ev and ev[0]["prev"] is None and all(ev[i]["act"].distance_m > ev[i - 1]["act"].distance_m for i in range(1, len(ev))), "時間線每筆都要比前紀錄好"
    assert ev[-1]["act"].activity_id == top[0].activity_id and all(ev[i]["date"] <= ev[i + 1]["date"] for i in range(len(ev) - 1))
    assert m["events"] == sum(1 for e in R.pb_timeline(all_acts, cats) if e["prev"] is not None)
    pace5 = next(c for c in cats if c["label"] == "≥5 km 最快平均配速")
    t5 = R.pb_top(all_acts, pace5); assert all((a.distance_m or 0) >= 4950 for a in t5) and all(t5[i].avg_pace_s_per_km <= t5[i + 1].avg_pace_s_per_km for i in range(len(t5) - 1))
    laps = R.fastest_km_laps(all_acts)
    assert len(laps) <= 5 and all(laps[i][0] <= laps[i + 1][0] for i in range(len(laps) - 1)) and all(950 <= sp.distance_m <= 1050 for _, _, sp in laps)
    assert R.write_milestones_report(store, out, long_hours=0.5)["long"] >= m["long"], "門檻降低筆數不會變少"
    print(f"milestones: 長時間 {m['long']}, PR {m['prs']}, 刷新 {m['events']}, 1km 分段 {len(laps)}")

    # ---- after_sync：list-only 的不寫、有細節的寫；年度總結在有新報告 / 不存在 / 超過一天時重寫
    out2 = Path(tempfile.mkdtemp(prefix="garmin_coach_reports2_"))
    acts = store.recent_activities(400)
    detailed = [a for a in acts if "activity" in a.sources]
    listonly = [a for a in acts if "activity" not in a.sources]
    ids = [detailed[0].activity_id] + ([listonly[0].activity_id] if listonly else [])
    r = R.after_sync(store, ids, out2)
    assert len(r["sessions"]) == 1 and r["sessions"][0]["activity_id"] == detailed[0].activity_id and r["summary"] and r["milestones"] and not r["errors"], r
    assert (out2 / "milestones.md").exists()
    r = R.after_sync(store, [], out2); assert r["sessions"] == [] and r["summary"] is None and r["milestones"] is None, "剛寫過的總結一天內不重寫"
    old_t = time.time() - 25 * 3600; os.utime(out2 / "year_summary.md", (old_t, old_t))
    r = R.after_sync(store, [], out2); assert r["summary"], "超過一天就重寫"
    r = R.after_sync(store, [999999999], out2); assert r["sessions"] == [] and r["summary"] is None, "不存在的 id 略過"
    r = R.after_sync(store, [], out2, force_summary=True); assert r["summary"] and r["milestones"]

    # ---- backfill：只補有細節且還沒有檔的；再跑一次沒有新的
    out3 = Path(tempfile.mkdtemp(prefix="garmin_coach_reports3_"))
    done = R.backfill(store, days=400, out_dir=out3)
    expect = [a for a in store.activities_between(date.today() - timedelta(days=400), date.today()) if "activity" in a.sources]
    assert len(done) == len(expect) and len(list((out3 / "sessions").glob("*.md"))) == len(expect), (len(done), len(expect))
    assert R.backfill(store, days=400, out_dir=out3) == []
    assert len(R.backfill(store, days=400, out_dir=Path(tempfile.mkdtemp()), limit=2)) == min(2, len(expect))
    print(f"backfill: {len(done)} 份")

    # ---- 檔名與基準
    assert R.session_filename(detailed[0]).endswith(f"_{detailed[0].sport}_{detailed[0].activity_id}")
    base = "\n".join(R.athlete_baseline(store, "running", {"hr": detailed[0].hr_zone_s, "power": detailed[0].power_zone_s}))
    assert "乳酸閾值" in base and ("心率區間" in base or "功率區間" in base)

# ---- 空資料庫：單次報告要給清楚錯誤，年度總結仍能產生
empty = tempfile.mkstemp(prefix="garmin_coach_empty_", suffix=".db")[1]; os.remove(empty)
with Store(empty) as st:
    try:
        R.session_report(st); raise AssertionError("空庫應該報錯")
    except ValueError as e:
        assert "sync" in str(e)
    md, meta = R.year_report(st); assert "這段期間沒有活動" in md and meta["activities"] == []
    md, meta = R.milestones_report(st); assert "（沒有）" in md and meta["long"] == [] and meta["events"] == []
print("ALL OK (report)")
