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
    # ---- 跑步耐受度：先塞合成的週累計 / 每日 7 天滾動指標（蓋掉同日期的真實值），之後每份報告都要看得到
    runs = [a for a in store.recent_activities(400) if R.is_run(a.sport) and "activity" in a.sources]
    assert runs, "測試資料要有有細節的跑步"
    ra = runs[0]; rd = ra.start_time.date()
    ws = rd - timedelta(days=(rd.weekday() + 1) % 7)                      # Garmin 週從週日起
    trows = []
    for k in range(1, 4):                                                   # 前 3 週完整（第 2 週超過耐受度）
        s0 = ws - timedelta(weeks=k); e0 = s0 + timedelta(days=6)
        trows.append((e0.isoformat(), "run_tolerance", 30000 + k * 100, {"impact_load": 34000 if k == 2 else 25000 + k * 1000, "distance_m": 24000,
                                                                          "week": f"{s0}~{e0}", "start": s0.isoformat(), "end": e0.isoformat()}))
    junk = ws - timedelta(days=24)                                          # 起日不是週日（週四起）的週：併進它所屬的週日週、加註「資料從 X 起」
    trows.append(((ws - timedelta(days=22)).isoformat(), "run_tolerance", 30000, {"impact_load": 1000, "distance_m": 1000, "week": f"{junk}~{ws - timedelta(days=22)}",
                                                                                 "start": junk.isoformat(), "end": (ws - timedelta(days=22)).isoformat()}))
    for off in (1, 2):                                                      # 進行中的週：兩筆快照，報告只能留最新那筆
        d0 = ws + timedelta(days=off)
        trows.append((d0.isoformat(), "run_tolerance", 31000, {"impact_load": 5000 * off, "distance_m": 4800 * off, "week": f"{ws}~{d0}"}))   # 舊格式沒有 start/end
    for i in range(-13, 2):
        d0 = rd + timedelta(days=i)
        trows.append((d0.isoformat(), "run_impact_load_7d", 20000 + i * 1000, {"tolerance": 31000, "distance_m": 19000 + i * 1000,
                                                                            "phrase": "ABOVE_TOLERANCE" if i == 0 else "LOW_LOAD_7DAYS" if i < -5 else "MEDIUM_LOAD"}))
    store.upsert_metrics(trows)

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

    # ---- 跑步耐受度段落（跑步報告）：本次衝擊負荷、當天 7 天滾動、該週累計、14 天表、12 週表；一週只一筆、舊快照被最新的蓋掉
    r3 = R.write_session_report(store, ra.activity_id, out, with_csv=False)
    md3 = Path(r3["md"]).read_text(encoding="utf-8")
    for h in ("## 跑步耐受度（Running Tolerance）", "### 近 14 天每日", "### 近 12 週（Garmin 週，週日起算）", f"{rd}（訓練日）",
              f"- 訓練當天（{rd}）7 天滾動：衝擊負荷 20.0 km，耐受度 31.0 km，負荷/耐受度 65%，Garmin 狀態 超過耐受度（ABOVE_TOLERANCE）",
              "低負荷（7 天）（LOW_LOAD_7DAYS）", "中等負荷（MEDIUM_LOAD）", "| 超過耐受度 |", f"該週累計（Garmin 週 {ws} ~ {ws + timedelta(days=6)}", "跑步耐受度（Running Tolerance）**：Garmin"):
        assert h in md3, h
    weeks = R.tolerance_weeks(store, rd - timedelta(weeks=11), rd)
    assert len({w["start"] for w in weeks}) == len(weeks) and weeks == sorted(weeks, key=lambda w: w["start"]), "一週只能一筆、由舊到新"
    assert all(date.fromisoformat(w["start"]).weekday() == 6 for w in weeks) and junk.isoformat() not in {w["start"] for w in weeks}, "起日一律正規化成週日"
    cl = next(w for w in weeks if w["start"] == (ws - timedelta(days=28)).isoformat())
    assert cl["clipped"] and cl["from"] == junk.isoformat() and not cl["partial"] and f"資料從 {junk} 起（不足整週）" in md3
    assert not any(w["clipped"] for w in weeks if w["start"] != cl["start"])
    wk = next(w for w in weeks if w["start"] == ws.isoformat())
    assert wk["end"] == (ws + timedelta(days=6)).isoformat() and wk["through"] >= (ws + timedelta(days=2)).isoformat() and wk["partial"] == (wk["through"] < wk["end"])
    full = next(w for w in weeks if w["start"] == (ws - timedelta(weeks=2)).isoformat())
    assert full["impact_load"] == 34000 and full["tolerance"] == 30200 and not full["partial"] and full["through"] == full["end"]
    days = R.tolerance_days(store, rd - timedelta(days=13), rd + timedelta(days=1))
    assert len(days) == 15 and days[-2]["phrase"] == "ABOVE_TOLERANCE" and days[0]["load"] == 7000
    if ra.impact_load:
        assert f"- 本次衝擊負荷：{ra.impact_load / 1000:.1f} km（距離" in md3 and f"- 衝擊負荷（Impact Load）：{ra.impact_load / 1000:.1f} km" in md3
    rides = [a for a in store.recent_activities(400) if not R.is_run(a.sport) and "activity" in a.sources]
    if rides:
        assert "## 跑步耐受度" not in R.session_report(store, rides[0].activity_id)[0], "非跑步沒有耐受度段落"
    assert R.tolerance_phrase("LOW_LOAD_1DAYS") == "低負荷（1 天）（LOW_LOAD_1DAYS）" and R.tolerance_phrase("MEDIUM_LOAD", with_raw=False) == "中等負荷"
    assert R.tolerance_phrase("SOMETHING_NEW") == "SOMETHING_NEW" and R.tolerance_phrase(None) == "" and R._fmt_metric("run_tolerance", 31674) == "31.7"
    assert R.tolerance_phrase("LOW_LOAD_28DAYS", with_raw=False) == "低負荷（28 天）" and R.tolerance_phrase("HIGH_LOAD_WAS_ABOVE_TOLERANCE", with_raw=False).startswith("高負荷")
    assert R._ratio(32370, 31674) == "102%" and R._ratio(None, 31674) == "" and R._km(5030) == "5.0" and R._kmu(None) is None
    from garmin_coach.normalize import normalize_activity, normalize_history
    assert normalize_activity({"activityId": 1, "activityType": {"typeKey": "running"}}, {"activity": {"summaryDTO": {"impactLoad": 5030.0}}}).impact_load == 5030
    hrows = normalize_history({"running_tolerance": [{"calendarDate": "2026-10-17", "totalImpactLoad": 900, "totalDistance": 900.0, "tolerance": 33000, "startOfWeek": "2026-10-14", "endOfWeek": "2026-10-17"},   # 最早且週三起：範圍切出來的 → 丟
                                                     {"calendarDate": "2026-10-24", "totalImpactLoad": 14370, "totalDistance": 14297.0, "tolerance": 33007, "startOfWeek": "2026-10-18", "endOfWeek": "2026-10-24"},
                                                     {"calendarDate": "2026-10-28", "totalImpactLoad": 3580, "totalDistance": 3567.0, "tolerance": 32564, "startOfWeek": "2026-10-25", "endOfWeek": "2026-10-28"}],   # 進行中
                               "running_tolerance_daily": [{"calendarDate": "2026-10-24", "acuteImpactLoad": 32370, "acuteDistance": 32761, "acuteTolerance": 31674, "runningToleranceFeedBackPhrase": "ABOVE_TOLERANCE"},
                                                           {"calendarDate": "2026-10-25"}]})
    assert hrows == [("2026-10-24", "run_tolerance", 33007.0, {"impact_load": 14370, "distance_m": 14297.0, "week": "2026-10-18~2026-10-24", "start": "2026-10-18", "end": "2026-10-24"}),
                     ("2026-10-28", "run_tolerance", 32564.0, {"impact_load": 3580, "distance_m": 3567.0, "week": "2026-10-25~2026-10-28", "start": "2026-10-25", "end": "2026-10-28"}),
                     ("2026-10-24", "run_impact_load_7d", 32370.0, {"tolerance": 31674, "distance_m": 32761, "phrase": "ABOVE_TOLERANCE"})], hrows
    mid = normalize_history({"running_tolerance": [{"calendarDate": "2026-11-14", "tolerance": 32590, "startOfWeek": "2026-11-08", "endOfWeek": "2026-11-14"},
                                                   {"calendarDate": "2026-11-21", "tolerance": 32201, "startOfWeek": "2026-11-16", "endOfWeek": "2026-11-21"},     # Garmin 自己給的週一起 6 天週 → 留
                                                   {"calendarDate": "2026-11-26", "tolerance": 31674, "startOfWeek": "2026-11-22", "endOfWeek": "2026-11-26"}]})
    assert [r[0] for r in mid] == ["2026-11-14", "2026-11-21", "2026-11-26"], mid
    print(f"tolerance: {len(weeks)} 週, {len(days)} 天")

    # ---- 逐秒：Garmin directRunCadence 是單腳值 → 有 directDoubleCadence 用它，沒有就 ×2；衝擊係數兩位小數
    fake = {"details": {"metricDescriptors": [{"key": "sumDuration", "metricsIndex": 0}, {"key": "directRunCadence", "metricsIndex": 1},
                                              {"key": "directHeartRate", "metricsIndex": 2}, {"key": "directSpeed", "metricsIndex": 3}, {"key": "sumDistance", "metricsIndex": 4},
                                              {"key": "directImpactLoadFactor", "metricsIndex": 5}],
                        "activityDetailMetrics": [{"metrics": [t, 85 + (t % 2), 120 + t, 3.0, 3.0 * t, 1.25]} for t in range(0, 60)]}}
    names, samples = R.timeseries(fake)
    assert samples[0]["cadence_spm"] == 170 and "cadence_spm" in names and "run_cadence_half_spm" in names and "impact_load_factor" in names
    hdr, rows = R.downsample(samples, 15, "running")
    assert hdr[0] == "時間" and "步頻" in hdr and "HR" in hdr and "配速/速度" in hdr and "衝擊係數" in hdr and len(rows) == 4, (hdr, len(rows))
    assert rows[0][hdr.index("步頻")] == "171" and rows[0][hdr.index("配速/速度")] == "5:33/km" and rows[0][hdr.index("km")] == "0.04" and rows[0][hdr.index("衝擊係數")] == "1.25"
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
              "## 個人情境", "## 全部活動清單", "## 附錄：名詞解釋", "個人最佳（一年內）", "| 衝擊負荷km |",
              "## 跑步耐受度（Running Tolerance）", "- 耐受度（km/週）：期初", "週衝擊負荷超過耐受度", "每日 Garmin 狀態分佈（", "### 每月（由每日 7 天滾動負荷統計）", "### 每週（Garmin 週，週日起算）"):
        assert h in ymd, h
    assert ymd.index("## 跑步耐受度") < ymd.index("## 體能指標趨勢") and "run_impact_load_7d" not in ymd, "每日負荷只在專門段落，不進一般指標表"
    assert y["activities"] > 0 and y["md"].endswith("year_summary.md")
    rows = list(csv.DictReader(open(y["csv"], encoding="utf-8")))
    assert len(rows) == y["activities"] and "training_load" in rows[0] and "hr_zone_s" in rows[0] and "impact_load" in rows[0]
    assert f"全部活動清單（{y['activities']} 筆" in ymd
    print(f"year: {y['start']}~{y['end']} {y['activities']} 筆, {y['chars']} 字")
    y90 = R.year_report(store, days=90)[1]; assert (y90["end"] - y90["start"]).days == 89

    # ---- 標誌性訓練紀錄（全部資料）
    all_acts = store.activities_between(date(1970, 1, 1), date.today())
    m = R.write_milestones_report(store, out)
    mmd = Path(m["md"]).read_text(encoding="utf-8")
    for h in ("## 運動員基準", f"## 超過 {m['hours']:g} 小時的訓練（{m['long']} 筆）", "## Garmin 標記的個人紀錄", "## 個人最佳（各類別前 5 名）", "### 跑步", "#### 最長距離",
              "## 破紀錄時間線", "## 附錄：名詞解釋", "## 跑步耐受度與週衝擊負荷", "#### 最高週衝擊負荷前", "耐受度最高點"):
        assert h in mmd, h
    if any(a.impact_load for a in all_acts):
        assert "#### 最高單次衝擊負荷" in mmd and "最高單次衝擊負荷：**" in mmd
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
    md, meta = R.milestones_report(st); assert "（沒有）" in md and meta["long"] == [] and meta["events"] == [] and "## 跑步耐受度" not in md
    assert "## 跑步耐受度" not in R.year_report(st)[0], "沒資料就沒有這一節"
print("ALL OK (report)")
