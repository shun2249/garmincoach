"""訓練報告：把資料整理成 ChatGPT（或任何 AI 助理）能直接閱讀的 Markdown，寫到一個資料夾（建議指向 Dropbox 同步資料夾）。

兩種報告：
* session_report  – 單次訓練完整資料：運動員基準、摘要、區間時間、分段、降採樣逐秒表、主觀回饋、當天與前後的恢復、
                    體能指標、近期訓練、個人情境、名詞解釋。另附 CSV：Garmin 回傳的全部逐秒樣本（最多 2000 點，欄位全留）。
* year_report     – 過去一年總結：各項目總量、每月 / 每週量、跑步 / 騎車 / 游泳各自的月表與最佳、體能指標月趨勢、
                    恢復指標月平均、體重、賽事、傷病、個人情境、全部活動清單（另附 CSV）。

* milestones_report – 標誌性訓練紀錄（全部資料，不限一年）：超過 REPORT_LONG_HOURS 小時的訓練、Garmin 標記的 PR、
                    各類別個人最佳前 5 名（跑步各距離最快配速 / 最長 / 爬升 / 負荷 / 功率，騎車 NP / 功率 / 速度 / 爬升，游泳，多項，最快單公里分段）、破紀錄時間線。

after_sync(store, new_ids)：同步後呼叫；有細節的新訓練寫單次報告，年度總結與標誌性紀錄在有新訓練或超過一天沒更新時重寫。
檔案：<REPORT_DIR>/sessions/<日期_時間_項目_id>.md（+ .csv）、latest_session.md（最新一次的複本）、year_summary.md（+ _activities.csv）、milestones.md。
"""
from __future__ import annotations

import csv
import json
import logging
import re
import shutil
import statistics
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from . import config
from .context import Context
from .models import DailyRecovery, Split, TrainingSession, fmt_duration, fmt_pace, mps_to_pace
from .store import Store

log = logging.getLogger(__name__)

SPORT_LABELS = {
    "running": "跑步", "treadmill_running": "跑步機", "track_running": "田徑場跑步", "trail_running": "越野跑", "virtual_run": "虛擬跑",
    "cycling": "騎車", "road_biking": "公路車", "indoor_cycling": "室內騎", "virtual_ride": "虛擬騎", "mountain_biking": "登山車", "gravel_cycling": "礫石車",
    "lap_swimming": "泳池游泳", "open_water_swimming": "開放水域游泳", "strength_training": "重量訓練", "multi_sport": "多項（三鐵）",
    "walking": "走路", "hiking": "健行", "yoga": "瑜珈", "breathwork": "呼吸練習", "cardio": "有氧", "elliptical": "滑步機", "other": "其他",
}
METRIC_LABELS = {
    "vo2max_run": "VO2max（跑）", "vo2max_cycle": "VO2max（騎）", "lt_hr": "乳酸閾值心率", "lt_pace_s_per_km": "乳酸閾值配速", "run_ftp_w": "跑步 FTP (W)",
    "pred_5k_s": "預測 5K", "pred_10k_s": "預測 10K", "pred_half_s": "預測半馬", "pred_marathon_s": "預測全馬",
    "endurance_score": "耐力分數", "hill_score": "爬坡分數", "run_tolerance": "跑步耐受度 km/週", "heat_acclimation_pct": "熱適應 %",
}
METRIC_ORDER = list(METRIC_LABELS)
METRIC_HIDDEN = {"run_impact_load_7d"}      # 有專門段落（跑步耐受度），不進一般指標趨勢
# 逐秒資料欄位：Garmin metricDescriptors key → (CSV 欄名, 報告表格標題)；沒列的 key 在 CSV 原名保留
TS_COLS: dict[str, tuple[str, str]] = {
    "sumDuration": ("t_s", "時間"), "sumElapsedDuration": ("elapsed_s", ""), "sumMovingDuration": ("moving_s", ""), "directTimestamp": ("timestamp_ms", ""),
    "sumDistance": ("dist_m", "km"), "directHeartRate": ("hr_bpm", "HR"), "directSpeed": ("speed_mps", "配速/速度"), "directGradeAdjustedSpeed": ("gap_mps", "GAP"),
    "directPower": ("power_w", "功率"), "sumAccumulatedPower": ("acc_power_kj", ""), "directRunCadence": ("run_cadence_half_spm", ""), "directBikeCadence": ("cadence_rpm", "迴轉"),
    "directDoubleCadence": ("cadence_spm", "步頻"), "directFractionalCadence": ("cadence_frac", ""), "directStrideLength": ("stride_cm", "步幅cm"),
    "directGroundContactTime": ("gct_ms", "觸地ms"), "directVerticalOscillation": ("vert_osc_cm", "垂振cm"), "directVerticalRatio": ("vert_ratio_pct", "垂比%"),
    "directElevation": ("elev_m", "海拔m"), "directVerticalSpeed": ("vert_speed_mps", ""), "directAirTemperature": ("temp_c", "溫度"),
    "directAvailableStamina": ("stamina_pct", "體力%"), "directPotentialStamina": ("stamina_potential_pct", "潛在體力%"), "directBodyBattery": ("body_battery", "BB"),
    "directPerformanceCondition": ("perf_cond", "表現"), "directImpactLoadFactor": ("impact_load_factor", "衝擊係數"), "directRespirationRate": ("resp_brpm", "呼吸"),
    "directLatitude": ("lat", ""), "directLongitude": ("lon", ""),
}
GLOSSARY = [
    ("配速", "每公里所需時間（分:秒/km）；GAP = 依坡度修正後的等效平地配速。游泳配速以每 100 m 計"),
    ("HR drift", "後半段平均心率 ÷ 前半段平均心率 − 1。正值 = 同樣輸出心率上升（脫水、熱、耐力不足）"),
    ("Pa:Hr / Pw:Hr 脫鉤", "後半（心率/配速 或 心率/功率）÷ 前半 − 1；穩定有氧課一般 < 5% 視為耦合良好"),
    ("NP / IF / TSS", "標準化功率、強度因子（NP ÷ FTP）、訓練壓力分數（功率版負荷）"),
    ("有氧 TE / 無氧 TE", "Garmin 訓練效果 0–5：1 輕微、2 維持、3 提升、4 大幅提升、5 過度"),
    ("訓練負荷", "Garmin 以 EPOC 估算的單次負荷；急性負荷 = 7 天總和、慢性負荷 = 28 天平均，ACWR = 急性 ÷ 慢性"),
    ("HRV", "夜間心率變異（ms）；狀態 BALANCED / LOW / UNBALANCED / POOR 是相對個人基線"),
    ("Body Battery（BB）", "Garmin 以 HRV、壓力、睡眠、活動估的身體能量 0–100"),
    ("訓練準備度", "Garmin 綜合睡眠、恢復時間、HRV、急性負荷、睡眠紀錄、壓力紀錄的 0–100 分"),
    ("體力 / 潛在體力", "Garmin Stamina：當下可用體力 % 與若全力輸出時的潛在體力 %"),
    ("表現狀況", "Garmin Performance Condition：相對平常 VO2max 基準的即時偏差（−20 ~ +20）"),
    ("乳酸閾值（LT）", "Garmin 估的 LT2：能維持約 1 小時的強度（心率與配速）"),
    ("細節等級", "full = 有分段、區間、天氣與逐秒資料；list = 只有清單摘要（舊活動）"),
    ("跑步耐受度（Running Tolerance）", "Garmin 依近期跑量與身體反應估的「每週可承受的跑步衝擊負荷」，以公里等效表示；7 天滾動衝擊負荷超過它 = 短期加量過快、受傷風險升高"),
    ("衝擊負荷（Impact Load）", "跑步距離依強度與地形加權後的等效公里（跑得快、下坡多 → 同距離負荷較高）。有單次、7 天滾動、Garmin 週（週日–週六）累計三種；逐秒的「衝擊係數」是當下的加權倍率"),
    ("耐受度狀態", "Garmin 的狀態片語，原文附在括號：LOW_LOAD_xDAYS 低負荷（x 為片語裡的天數：1 / 7 / 14 / 28）、MEDIUM_LOAD 中等、HIGH_LOAD 高、ABOVE_TOLERANCE 超過耐受度、"
              "ABOVE_TOLERANCE_ONE_HARD_RUN 單次高強度跑造成的超過、HIGH_LOAD_WAS_ABOVE_TOLERANCE 剛從超過降回高負荷；沒看過的片語照原文列出"),
]


# ---------------------------------------------------------------- 小工具
def sport_label(sport: Optional[str]) -> str:
    return SPORT_LABELS.get(sport or "", sport or "?")


def is_run(sport: Optional[str]) -> bool:
    return bool(sport) and "run" in sport


def is_ride(sport: Optional[str]) -> bool:
    return bool(sport) and any(k in sport for k in ("cycl", "biking", "ride"))


def is_swim(sport: Optional[str]) -> bool:
    return bool(sport) and "swim" in sport


def _n(v: Any, nd: int = 1) -> str:
    """數字 → 字串；None → 空字串。整數不帶小數。"""
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return str(int(round(v))) if nd == 0 else f"{round(v, nd):g}"
    return str(v)


def _pct(part: Optional[float], total: Optional[float]) -> str:
    if not part or not total:
        return ""
    return f"{part / total * 100:.0f}%"


def fmt_pace100(s_per_km: Optional[float]) -> str:
    """游泳配速：每 100 m。"""
    if not s_per_km:
        return "-"
    m, s = divmod(int(round(s_per_km / 10)), 60)
    return f"{m}:{s:02d}/100m"


def speed_text(sport: Optional[str], avg_speed_mps: Optional[float], pace_s_per_km: Optional[float] = None) -> str:
    """依項目選擇配速或速度的呈現。"""
    pace = pace_s_per_km if pace_s_per_km is not None else mps_to_pace(avg_speed_mps)
    if is_swim(sport):
        return fmt_pace100(pace)
    if is_run(sport) or (sport and any(k in sport for k in ("walk", "hik"))):
        return fmt_pace(pace) if pace else "-"
    if avg_speed_mps:
        return f"{avg_speed_mps * 3.6:.1f} km/h"
    return f"{3600 / pace:.1f} km/h" if pace else "-"


def _table(headers: list[str], rows: Iterable[Iterable[Any]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in rows:
        out.append("| " + " | ".join(str(c) if c is not None else "" for c in r) + " |")
    return out


def _join(parts: Iterable[tuple[str, Any]], sep: str = "，") -> Optional[str]:
    """[("標籤", 值), ...] → "標籤 值，標籤 值"；值為 None / 空字串的略過；全空回 None。"""
    xs = [(f"{lbl} {v}" if lbl else str(v)) for lbl, v in parts if v not in (None, "", "-")]
    return sep.join(xs) or None


def _kv(pairs: Iterable[tuple[str, Any]]) -> list[str]:
    return [f"- {k}：{v}" for k, v in pairs if v not in (None, "", "-", [], {})]


def _month(d: Optional[datetime | date]) -> str:
    return d.strftime("%Y-%m") if d else "?"


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _mean(vals: list[Any], nd: int = 1) -> Optional[float]:
    vals = [v for v in vals if v is not None]
    return round(statistics.mean(vals), nd) if vals else None


def _fmt_metric(metric: str, v: Optional[float]) -> str:
    if v is None:
        return ""
    if metric == "lt_pace_s_per_km":
        return fmt_pace(v)
    if metric.startswith("pred_"):
        return fmt_duration(v)
    if metric == "run_tolerance":                     # 原始值是公尺
        return f"{float(v) / 1000:.1f}"
    return _n(float(v), 1 if "vo2" in metric else 0)


def _raw_activity(activity_id: int) -> dict[str, Any]:
    path = config.RAW_DIR / "activities" / f"{activity_id}.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _display_name(s: TrainingSession) -> str:
    return s.name or sport_label(s.sport)


# ---------------------------------------------------------------- 共用段落
def _reading_guide(kind: str, generated: datetime) -> list[str]:
    common = [
        "> 這份檔案是從 Garmin 手錶同步下來的資料自動整理的，給 AI 助理閱讀後回答我的問題。",
        f"> 產生時間 {generated:%Y-%m-%d %H:%M}。單位：距離 km / m、配速 分:秒/km（游泳 /100m）、速度 km/h、心率 bpm、功率 W、溫度 °C、時間 時:分:秒。",
        "> 「運動員基準」一節是我的個人區間與閾值，解讀強度請以它為準，不要用一般人口的通則。空白代表 Garmin 沒有該欄資料。",
    ]
    if kind == "session":
        common.append("> 內容順序：基準 → 這次訓練摘要與區間 → 分段 → 逐秒表 → 主觀回饋 → 當天與前後的恢復 → 跑步耐受度（跑步才有）→ 體能指標 → 近期訓練 → 個人情境。名詞解釋在最後。")
    elif kind == "milestones":
        common.append("> 內容順序：基準 → 超過 N 小時的訓練 → Garmin 標記的個人紀錄 → 跑步耐受度與週衝擊負荷 → 各類別個人最佳前 5 名（含最快單公里分段）→ 破紀錄時間線。涵蓋資料庫裡全部活動，不限一年。")
    else:
        common.append("> 內容順序：基準 → 總覽 → 每月 / 每週量 → 各項目（跑步之後接跑步耐受度）→ 體能指標趨勢 → 恢復月平均 → 體重 → 賽事 → 傷病 → 個人情境 → 全部活動清單。名詞解釋在最後。")
    return common


def _zone_table(zones: Optional[dict[str, Any]], time_in: dict[str, float], unit: str) -> list[str]:
    """區間邊界 + 本次在區間的時間與比例。zones = profile 裡的 {"zones": {"z1": [lo, hi], ...}, ...}。"""
    bounds = (zones or {}).get("zones") or {}
    keys = sorted(set(bounds) | set(time_in), key=lambda k: int("".join(ch for ch in k if ch.isdigit()) or 0))
    if not keys:
        return []
    total = sum(time_in.values()) or None
    rows = []
    for k in keys:
        b = bounds.get(k)
        rng = f"{_n(b[0], 0)}–{_n(b[1], 0) if b[1] is not None else ''}{unit}" if b else ""
        rows.append([k.upper(), rng, fmt_duration(time_in[k]) if k in time_in else "", _pct(time_in.get(k), total)])
    return _table(["區間", "範圍", "時間", "比例"], rows)


def athlete_baseline(store: Store, sport: Optional[str] = None, zone_time: Optional[dict[str, dict[str, float]]] = None) -> list[str]:
    """運動員基準：身體資料、閾值、區間。zone_time = {"hr": {...}, "power": {...}} 時把本次區間時間併進表。"""
    prof = Context(store).get_profile()
    body = prof.get("garmin_body") or {}
    weight = prof.get("latest_weight") or {}
    hrz, pwz = prof.get("hr_zones") or {}, prof.get("power_zones") or {}
    physio = store.latest_physio()
    lines = ["## 運動員基準", ""]
    lines += _kv([
        ("性別 / 年齡", f"{body.get('gender', '')} {body.get('age', '')}".strip() or None),
        ("身高 / 體重", f"{_n(body.get('height_cm'), 0)} cm / {_n(weight.get('weight_kg') or body.get('weight_kg'))} kg"
         + (f"（{weight.get('date')} 量）" if weight.get("date") else "")),
        ("最大心率 / 安靜心率（區間設定）", f"{(hrz.get('default') or {}).get('max_hr', '')} / {(hrz.get('default') or {}).get('resting_hr', '')} bpm"
         if hrz.get("default") else None),
        ("乳酸閾值心率 / 配速", f"{body.get('lt_hr') or (physio.lt_hr if physio else '')} bpm / "
         f"{fmt_pace(body.get('lt_pace_s_per_km') or (physio.lt_pace_s_per_km if physio else None))}"),
        ("跑步 FTP / 自行車 FTP", f"{_n((pwz.get('running') or {}).get('ftp') or (physio.run_ftp_w if physio else None), 0)} W / "
         f"{_n((pwz.get('cycling') or {}).get('ftp') or (physio.cycling_ftp_w if physio else None), 0)} W"),
        ("VO2max 跑 / 騎", f"{_n(body.get('vo2max_running'))} / {_n(body.get('vo2max_cycling'))}"),
        ("耐力分數 / 爬坡分數", f"{_n(physio.endurance_score, 0)} / {_n(physio.hill_score, 0)}" if physio and (physio.endurance_score or physio.hill_score) else None),
        ("Garmin 比賽預測", ", ".join(f"{lbl} {fmt_duration(v)}" for lbl, v in (("5K", physio.pred_5k_s), ("10K", physio.pred_10k_s),
                                                                               ("半馬", physio.pred_half_s), ("全馬", physio.pred_marathon_s)) if v)
         if physio else None),
        ("習慣睡眠時段", f"{(prof.get('sleep_window') or {}).get('bed', '')}–{(prof.get('sleep_window') or {}).get('wake', '')}" if prof.get("sleep_window") else None),
        ("裝置", ", ".join(prof.get("devices") or []) or None),
    ])
    zt = zone_time or {}
    which_hr = "cycling" if is_ride(sport) and hrz.get("cycling") else "default"
    which_pw = "cycling" if is_ride(sport) else "running"
    hr_tbl = _zone_table(hrz.get(which_hr), zt.get("hr", {}), " bpm")
    if hr_tbl:
        lines += ["", f"心率區間（{'自行車' if which_hr == 'cycling' else '跑步/一般'}，方法 {(hrz.get(which_hr) or {}).get('method', '')}）" + ("，含本次各區間時間" if zt.get("hr") else ""), ""] + hr_tbl
    pw_tbl = _zone_table(pwz.get(which_pw), zt.get("power", {}), " W")
    if pw_tbl:
        lines += ["", f"功率區間（{'自行車' if which_pw == 'cycling' else '跑步'}）" + ("，含本次各區間時間" if zt.get("power") else ""), ""] + pw_tbl
    return lines


def _context_section(store: Store, today: date, full_notes: bool = True) -> list[str]:
    ctx = Context(store)
    snap = ctx.snapshot(today)
    lines = ["## 個人情境（教練記憶）", ""]
    prof = ctx.get_profile()
    free = {k: v for k, v in prof.items() if k not in ("devices", "garmin_body", "hr_zones", "latest_weight", "power_zones", "sleep_window", "home_location")}
    if free:
        lines += [f"- {k}：{v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)}" for k, v in free.items()]
    for e in snap.get("upcoming_races", []):
        lines.append(f"- 目標賽事：{e['title']} {e.get('start_date')}（剩 {e.get('days_to_go')} 天，優先級 {e.get('priority') or '-'}）{e.get('notes') or ''}")
    for e in snap.get("active_events", []):
        lines.append(f"- [{e['kind']}] {e['title']} {e.get('start_date') or ''}~{e.get('end_date') or ''} {e.get('notes') or ''}")
    notes = ctx.list_notes(limit=200 if full_notes else 30)
    if notes:
        lines += ["", "教練筆記（對話中記下、Garmin 沒有的資訊；新的在前）：", ""]
        lines += [f"- [{n['category']} {n['created_at'][:10]}] {n['content']}" for n in notes]
    if snap.get("interests"):
        lines += ["", "我常問的主題：" + ", ".join(f"{i['term']}(x{i['count']})" + (f"＝{i['definition']}" if i.get("definition") else "") for i in snap["interests"])]
    return lines


def _glossary() -> list[str]:
    return ["## 附錄：名詞解釋", ""] + [f"- **{k}**：{v}" for k, v in GLOSSARY]


def _recovery_rows(recs: list[DailyRecovery], mark: Optional[date] = None) -> list[str]:
    rows = []
    for r in recs:
        tag = " ←訓練日" if mark and r.date == mark else (" ←隔天" if mark and r.date == mark + timedelta(days=1) else "")
        rows.append([r.date.isoformat() + tag, _n(r.resting_hr), _n(r.hrv_last_night, 0), r.hrv_status or "", _n(r.sleep_score),
                     _n(r.sleep_total_min / 60 if r.sleep_total_min else None), _n(r.sleep_deep_min, 0), _n(r.sleep_rem_min, 0), _n(r.stress_avg),
                     f"{_n(r.bb_high)}/{_n(r.bb_low)}", _n(r.readiness_score), _n(r.recovery_time_hours, 0), _n(r.acwr, 2), _n(r.steps, 0)])
    return _table(["日期", "RHR", "HRV", "HRV狀態", "睡眠分", "睡眠h", "深睡min", "REM min", "壓力", "BB高/低", "準備度", "恢復h", "ACWR", "步數"], rows)


def _metric_trend_lines(store: Store, start: date, end: date, max_points: int = 12) -> list[str]:
    """每個指標一行：每月最後一個值，最多 max_points 點。"""
    lines = []
    for m in METRIC_ORDER + [x for x in store.metric_names() if x not in METRIC_ORDER and x not in METRIC_HIDDEN]:
        series = store.metric_series(m, start, end)
        if not series:
            continue
        by_month: dict[str, Any] = {}
        for r in series:
            by_month[r["date"][:7]] = r
        pts = list(by_month.items())[-max_points:]
        lines.append(f"- {METRIC_LABELS.get(m, m)}：" + " → ".join(f"{mo} {_fmt_metric(m, r['value'])}" for mo, r in pts))
    return lines


# ---------------------------------------------------------------- 逐秒資料
def timeseries(raw: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """原始 details → (CSV 欄名順序, 每筆樣本 dict)。全部欄位保留，已知的改成好讀的名字。"""
    details = raw.get("details") or {}
    descs = details.get("metricDescriptors") or []
    rows = details.get("activityDetailMetrics") or []
    if not descs or not rows:
        return [], []
    cols: list[tuple[int, str]] = []
    for d in descs:
        key, i = d.get("key"), d.get("metricsIndex")
        if key is None or i is None:
            continue
        cols.append((int(i), TS_COLS.get(key, (key, ""))[0]))
    cols.sort(key=lambda c: (0 if c[1] == "t_s" else 1, c[0]))
    names = [c[1] for c in cols]
    out = []
    for r in rows:
        m = r.get("metrics") or []
        rec = {}
        for i, name in cols:
            v = m[i] if i < len(m) else None
            if v is not None:
                rec[name] = round(v, 6) if isinstance(v, float) else v
        if "cadence_spm" not in rec and rec.get("run_cadence_half_spm") is not None:   # 舊裝置只有單腳步頻：×2
            rec["cadence_spm"] = rec["run_cadence_half_spm"] * 2
        out.append(rec)
    if "cadence_spm" not in names and "run_cadence_half_spm" in names:
        names.append("cadence_spm")
    return names, out


def auto_step(duration_s: Optional[float]) -> int:
    if config.REPORT_STEP_S > 0:
        return config.REPORT_STEP_S
    d = duration_s or 0
    return 15 if d <= 1800 else 30 if d <= 5400 else 60


def downsample(samples: list[dict[str, Any]], step_s: int, sport: Optional[str]) -> tuple[list[str], list[list[str]]]:
    """逐秒樣本 → 每 step_s 秒一列的表格（平均；距離取該段最大；時間用區段起點）。只留有資料的欄。"""
    if not samples:
        return [], []
    buckets: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for n, s in enumerate(samples):
        t = s.get("t_s", n)
        b = buckets[int(float(t) // step_s)]
        for k, v in s.items():
            if isinstance(v, (int, float)) and k not in ("t_s", "timestamp_ms", "lat", "lon", "elapsed_s", "moving_s"):
                b[k].append(float(v))
    spec = [("dist_m", "km"), ("speed_mps", "配速/速度"), ("gap_mps", "GAP"), ("hr_bpm", "HR"), ("power_w", "功率W"),
            ("cadence_spm", "步頻"), ("cadence_rpm", "迴轉"), ("stride_cm", "步幅cm"), ("gct_ms", "觸地ms"), ("vert_osc_cm", "垂振cm"), ("vert_ratio_pct", "垂比%"),
            ("elev_m", "海拔m"), ("temp_c", "溫度"), ("stamina_pct", "體力%"), ("stamina_potential_pct", "潛在%"), ("body_battery", "BB"),
            ("perf_cond", "表現"), ("resp_brpm", "呼吸"), ("impact_load_factor", "衝擊係數")]
    present = [(k, h) for k, h in spec if any(k in b for b in buckets.values())]
    if is_swim(sport) or is_ride(sport):
        present = [(k, h) for k, h in present if k != "gap_mps"]
    headers = ["時間"] + [h for _, h in present]
    rows = []
    for bi in sorted(buckets):
        b = buckets[bi]
        row = [fmt_duration(bi * step_s)]
        for k, _ in present:
            vals = b.get(k)
            if not vals:
                row.append("")
            elif k == "dist_m":
                row.append(f"{max(vals) / 1000:.2f}")
            elif k in ("speed_mps", "gap_mps"):
                row.append(speed_text(sport, statistics.mean(vals)))
            elif k in ("hr_bpm", "power_w", "cadence_spm", "cadence_rpm", "gct_ms", "stamina_pct", "stamina_potential_pct", "body_battery", "perf_cond", "elev_m"):
                row.append(str(int(round(statistics.mean(vals)))))
            elif k == "impact_load_factor":
                row.append(f"{statistics.mean(vals):.2f}")
            else:
                row.append(f"{statistics.mean(vals):.1f}")
        rows.append(row)
    return headers, rows


# ---------------------------------------------------------------- 跑步耐受度（Running Tolerance）
TOLERANCE_PHRASES = {"ABOVE_TOLERANCE": "超過耐受度", "ABOVE_TOLERANCE_ONE_HARD_RUN": "超過耐受度（單次高強度跑）", "HIGH_LOAD_WAS_ABOVE_TOLERANCE": "高負荷（剛從超過耐受度降下來）",
                     "HIGH_LOAD": "高負荷", "MEDIUM_LOAD": "中等負荷", "LOW_LOAD": "低負荷", "NO_DATA": "無資料"}
TOLERANCE_INTRO = ("Garmin 跑步耐受度：依近期跑量估的「每週可承受的跑步衝擊負荷」（公里等效）。衝擊負荷 = 跑步距離依強度、地形加權；"
                   "7 天滾動負荷超過耐受度表示短期加量過快。本節單位全部是 km（Garmin 原始值為公尺）。")


def tolerance_phrase(p: Optional[str], with_raw: bool = True) -> str:
    """Garmin 狀態片語 → 中文（預設附原文）；沒看過的片語照原文。"""
    if not p:
        return ""
    m = re.fullmatch(r"LOW_LOAD_(\d+)DAYS?", p)
    zh = f"低負荷（{m.group(1)} 天）" if m else TOLERANCE_PHRASES.get(p)
    if not zh:
        return p
    return f"{zh}（{p}）" if with_raw else zh


def _km(v: Any, nd: int = 1) -> str:
    return "" if v in (None, "") else f"{float(v) / 1000:.{nd}f}"


def _kmu(v: Any) -> Optional[str]:
    return None if v in (None, "") else f"{_km(v)} km"


def _ratio(load: Any, tol: Any) -> str:
    return f"{float(load) / float(tol) * 100:.0f}%" if load not in (None, "") and tol else ""


def tolerance_weeks(store: Store, start: date, end: date) -> list[dict[str, Any]]:
    """Garmin 週（通常日–六）的累計衝擊負荷 / 跑步距離 / 耐受度，一週一筆，取與 [start, end] 有交集的週。
    週起日以星期眾數正規化（Garmin 偶爾給週一起的 6 天週、舊資料可能有查詢範圍切出來的起日），原始起日放 from，不同就 clipped=True。
    進行中的週 Garmin 一天一筆快照（calendarDate = 抓取日），同一週只留最新那筆：partial=True、through=資料到哪天。"""
    rows = []
    for r in store.metric_series("run_tolerance", start - timedelta(days=6), end + timedelta(days=6)):
        ws = r.get("start") or str(r.get("week") or "")[:10]
        if len(ws) == 10:
            rows.append((date.fromisoformat(ws), r))
    if not rows:
        return []
    mode = Counter(d.weekday() for d, _ in rows).most_common(1)[0][0]
    by_week: dict[date, dict[str, Any]] = {}
    for d, r in rows:
        norm = d - timedelta(days=(d.weekday() - mode) % 7)
        cur = by_week.get(norm)
        if cur is None or r["date"] > cur["through"]:
            by_week[norm] = {"start": norm.isoformat(), "from": d.isoformat(), "end": (norm + timedelta(days=6)).isoformat(), "through": r["date"],
                             "tolerance": r.get("value"), "impact_load": r.get("impact_load"), "distance_m": r.get("distance_m")}
    out = []
    for norm in sorted(by_week):
        w = by_week[norm]
        w["partial"] = w["through"] < w["end"]
        w["clipped"] = w["from"] != w["start"]
        if norm <= end and norm + timedelta(days=6) >= start:
            out.append(w)
    return out


def tolerance_days(store: Store, start: date, end: date) -> list[dict[str, Any]]:
    """每天的 7 天滾動衝擊負荷 / 跑步距離 / 當時耐受度 / Garmin 狀態片語。"""
    return [{"date": r["date"], "load": r.get("value"), "tolerance": r.get("tolerance"), "distance_m": r.get("distance_m"), "phrase": r.get("phrase")}
            for r in store.metric_series("run_impact_load_7d", start, end)]


def _over(load: Any, tol: Any) -> bool:
    return load not in (None, "") and bool(tol) and float(load) > float(tol)


def _tolerance_week_table(weeks: list[dict[str, Any]]) -> list[str]:
    rows = []
    for w in weeks:
        note = (["超過耐受度"] if _over(w["impact_load"], w["tolerance"]) else []) + ([f"進行中（資料到 {w['through']}）"] if w["partial"] else []) \
            + ([f"資料從 {w['from']} 起（不足整週）"] if w["clipped"] else [])
        rows.append([f"{w['start']} ~ {w['end']}", _km(w["impact_load"]), _km(w["distance_m"]), _km(w["tolerance"]), _ratio(w["impact_load"], w["tolerance"]), "、".join(note)])
    return _table(["週（日–六）", "衝擊負荷 km", "跑步距離 km", "耐受度 km", "負荷/耐受度", "備註"], rows)


def _tolerance_day_table(days: list[dict[str, Any]], mark: Optional[date] = None) -> list[str]:
    rows = [[d["date"] + ("（訓練日）" if mark and d["date"] == mark.isoformat() else ""), _km(d["load"]), _km(d["distance_m"]), _km(d["tolerance"]),
             _ratio(d["load"], d["tolerance"]), tolerance_phrase(d["phrase"])] for d in days]
    return _table(["日期", "7 天衝擊負荷 km", "7 天跑步距離 km", "耐受度 km", "負荷/耐受度", "Garmin 狀態"], rows)


def _tolerance_day_line(d: dict[str, Any]) -> Optional[str]:
    return _join([("衝擊負荷", _kmu(d["load"])), ("耐受度", _kmu(d["tolerance"])), ("負荷/耐受度", _ratio(d["load"], d["tolerance"])), ("Garmin 狀態", tolerance_phrase(d["phrase"]))])


def tolerance_session_section(store: Store, s: TrainingSession, summ: dict[str, Any], day: date) -> list[str]:
    """單次跑步報告的段落：本次衝擊負荷、當天與隔天的 7 天滾動、該週累計、近 14 天每日表、近 12 週表。"""
    L = ["## 跑步耐受度（Running Tolerance）", "", TOLERANCE_INTRO, ""]
    weeks = tolerance_weeks(store, day - timedelta(weeks=11), day)
    days = tolerance_days(store, day - timedelta(days=13), day + timedelta(days=1))
    il = s.impact_load if s.impact_load is not None else summ.get("impactLoad")
    if not weeks and not days:
        return L + _kv([("本次衝擊負荷", _kmu(il))]) + ["", "（沒有跑步耐受度的歷史資料：手錶需支援 Running Tolerance；`sync tolerance` 或 `sync history` 可補）"]
    today = next((d for d in days if d["date"] == day.isoformat()), None)
    nxt = next((d for d in days if d["date"] == (day + timedelta(days=1)).isoformat()), None)
    wk = next((w for w in weeks if w["start"] <= day.isoformat() <= w["end"]), None)
    L += _kv([
        ("本次衝擊負荷", f"{_km(il)} km（距離 {s.distance_m / 1000:.2f} km，係數 {float(il) / s.distance_m:.2f}）" if il and s.distance_m else _kmu(il)),
        (f"訓練當天（{day}）7 天滾動", _tolerance_day_line(today) if today else None),
        (f"隔天（{day + timedelta(days=1)}）7 天滾動", _tolerance_day_line(nxt) if nxt else None),
        (f"該週累計（Garmin 週 {wk['start']} ~ {wk['end']}" + (f"，進行中，資料到 {wk['through']}" if wk["partial"] else "，整週")
         + (f"，資料從 {wk['from']} 起" if wk["clipped"] else "") + "）",
         _join([("衝擊負荷", _kmu(wk["impact_load"])), ("跑步距離", _kmu(wk["distance_m"])), ("耐受度", _kmu(wk["tolerance"])), ("負荷/耐受度", _ratio(wk["impact_load"], wk["tolerance"])),
                ("", "超過耐受度" if _over(wk["impact_load"], wk["tolerance"]) else None)]) if wk else None),
    ])
    if days:
        L += ["", "### 近 14 天每日（7 天滾動衝擊負荷；訓練日另標）", ""] + _tolerance_day_table(days, day)
    if weeks:
        L += ["", "### 近 12 週（Garmin 週，週日起算）", ""] + _tolerance_week_table(weeks)
    return L


def tolerance_year_section(store: Store, start: date, end: date, months: list[str]) -> list[str]:
    """年度總結的段落：耐受度期初期末 / 最高最低、完整週與超過耐受度的週、每日狀態分佈、每月統計、每週表。沒資料回空。"""
    weeks = tolerance_weeks(store, start, end)
    days = tolerance_days(store, start, end)
    if not weeks and not days:
        return []
    L = ["## 跑步耐受度（Running Tolerance）", "", TOLERANCE_INTRO, ""]
    full = [w for w in weeks if not w["partial"] and not w["clipped"] and w["impact_load"] is not None]
    tol = [w for w in weeks if w["tolerance"]]
    over = [w for w in full if _over(w["impact_load"], w["tolerance"])]
    if tol:
        hi, lo = max(tol, key=lambda w: w["tolerance"]), min(tol, key=lambda w: w["tolerance"])
        top = max(full, key=lambda w: w["impact_load"]) if full else None
        L += _kv([
            ("耐受度（km/週）", f"期初 {_km(tol[0]['tolerance'])} → 期末 {_km(tol[-1]['tolerance'])}；最高 {_km(hi['tolerance'])}（{hi['start']} 起那週）、最低 {_km(lo['tolerance'])}（{lo['start']} 起那週）"),
            ("完整週", f"{len(full)} 週，其中 {len(over)} 週衝擊負荷超過耐受度" + (f"：{'、'.join(w['start'] + ' 起' for w in over)}" if over else "") if full else None),
            ("每週平均（完整週）", f"衝擊負荷 {_km(_mean([w['impact_load'] for w in full], 0))} km、跑步距離 {_km(_mean([w['distance_m'] for w in full], 0))} km；"
                                f"最高一週 {_km(top['impact_load'])} km（{top['start']} 起）" if top else None),
        ])
    if days:
        cnt = Counter(d["phrase"] or "" for d in days)
        L += ["", f"每日 Garmin 狀態分佈（{len(days)} 天）：" + "、".join(f"{tolerance_phrase(p) or '無片語'} {n} 天" for p, n in cnt.most_common())]
        by_m: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for d in days:
            by_m[d["date"][:7]].append(d)
        rows = []
        for mo in months:
            xs = by_m.get(mo)
            if not xs:
                continue
            loads = [x["load"] for x in xs if x["load"] is not None]
            c = Counter(x["phrase"] for x in xs if x["phrase"])
            rows.append([mo, len(xs), _km(_mean(loads, 0)) if loads else "", _km(max(loads)) if loads else "", _km(xs[-1]["tolerance"]),
                         sum(1 for x in xs if _over(x["load"], x["tolerance"])), "、".join(f"{tolerance_phrase(p, with_raw=False)} {n}" for p, n in c.most_common())])
        L += ["", "### 每月（由每日 7 天滾動負荷統計）", ""]
        L += _table(["月", "有資料天數", "平均 7 天衝擊負荷 km", "最高 7 天衝擊負荷 km", "月底耐受度 km", "超過耐受度天數", "狀態天數"], rows)
    if weeks:
        L += ["", "### 每週（Garmin 週，週日起算）", ""] + _tolerance_week_table(weeks)
    return L


def tolerance_milestones_section(store: Store, end: date, n: int = 5) -> list[str]:
    """標誌性紀錄的段落：最高週衝擊負荷前 n（完整週）、耐受度最高點與最新值。沒資料回空。"""
    weeks = [w for w in tolerance_weeks(store, date(1970, 1, 1), end) if not w["partial"] and not w["clipped"] and w["impact_load"]]
    if not weeks:
        return []
    L = ["## 跑步耐受度與週衝擊負荷", "", TOLERANCE_INTRO, ""]
    top = sorted(weeks, key=lambda w: -w["impact_load"])[:n]
    L += [f"#### 最高週衝擊負荷前 {len(top)}（完整的 Garmin 週）", ""]
    L += _table(["名次", "週（日–六）", "衝擊負荷 km", "跑步距離 km", "耐受度 km", "負荷/耐受度"],
                [[i + 1, f"{w['start']} ~ {w['end']}", _km(w["impact_load"]), _km(w["distance_m"]), _km(w["tolerance"]), _ratio(w["impact_load"], w["tolerance"])] for i, w in enumerate(top)])
    tol = [w for w in weeks if w["tolerance"]]
    if tol:
        hi = max(tol, key=lambda w: w["tolerance"])
        L += ["", f"耐受度最高點 {_km(hi['tolerance'])} km/週（{hi['start']} 起那週）；最新完整週 {_km(tol[-1]['tolerance'])} km/週（{tol[-1]['start']} 起那週）。"
                  f"超過耐受度的週共 {sum(1 for w in weeks if _over(w['impact_load'], w['tolerance']))} 週。單次最高衝擊負荷見「個人最佳 → 跑步」。"]
    return L


# ---------------------------------------------------------------- 單次訓練報告
def _lap_table(s: TrainingSession, raw: dict[str, Any]) -> list[str]:
    laps = ((raw.get("splits") or {}).get("lapDTOs") if isinstance(raw.get("splits"), dict) else None) or []
    run, ride = is_run(s.sport), is_ride(s.sport)
    if laps:
        rows = []
        for i, lap in enumerate(laps):
            if not isinstance(lap, dict):
                continue
            spd = lap.get("averageSpeed")
            rows.append([
                lap.get("lapIndex") or i + 1, lap.get("intensityType") or "", _n(lap.get("distance"), 0), fmt_duration(lap.get("duration")),
                speed_text(s.sport, spd), fmt_pace(mps_to_pace(lap.get("avgGradeAdjustedSpeed"))) if run and lap.get("avgGradeAdjustedSpeed") else "",
                _n(lap.get("averageHR"), 0), _n(lap.get("maxHR"), 0), _n(lap.get("averagePower"), 0), _n(lap.get("normalizedPower"), 0),
                _n(lap.get("averageRunCadence") if run else lap.get("averageBikeCadence"), 0), _n(lap.get("strideLength"), 0) if run else "",
                _n(lap.get("groundContactTime"), 0) if run else "", _n(lap.get("verticalOscillation")) if run else "",
                f"{_n(lap.get('elevationGain'), 0)}/{_n(lap.get('elevationLoss'), 0)}", _n(lap.get("averageTemperature"), 0),
            ])
        hdr = ["#", "類型", "距離m", "時間", "配速/速度", "GAP", "平均HR", "最大HR", "功率W", "NP", "步頻/迴轉", "步幅cm", "觸地ms", "垂振cm", "爬升/下降m", "溫度"]
        return _table(hdr, rows)
    if s.splits:
        rows = [[sp.index, sp.intensity or "", _n(sp.distance_m, 0), fmt_duration(sp.duration_s), speed_text(s.sport, None, sp.avg_pace_s_per_km),
                 _n(sp.avg_hr), _n(sp.max_hr), _n(sp.avg_power, 0), _n(sp.avg_cadence, 0), f"{_n(sp.elevation_gain_m, 0)}/{_n(sp.elevation_loss_m, 0)}"] for sp in s.splits]
        return _table(["#", "類型", "距離m", "時間", "配速/速度", "平均HR", "最大HR", "功率W", "步頻", "爬升/下降m"], rows)
    return ["（這筆活動沒有分段資料" + ("" if "activity" in s.sources else "：只有清單摘要，`sync details` 可補") + "）"]


def session_report(store: Store, activity_id: Optional[int] = None, step_s: Optional[int] = None, now: Optional[datetime] = None) -> tuple[str, dict[str, Any]]:
    """回傳 (Markdown, meta)。meta 含 session、csv 欄名與樣本（給 write_session_report 寫 CSV）。"""
    s = store.get_activity(int(activity_id)) if activity_id else store.latest_activity()
    if s is None:
        raise ValueError("資料庫裡沒有這筆訓練（或沒有任何活動），請先 sync")
    now = now or datetime.now()
    day = s.start_time.date() if s.start_time else now.date()
    raw = _raw_activity(s.activity_id)
    summ = ((raw.get("activity") or {}).get("summaryDTO") or {}) if isinstance(raw.get("activity"), dict) else {}
    run, ride = is_run(s.sport), is_ride(s.sport)
    total = s.duration_s

    L: list[str] = [f"# 訓練報告：{_display_name(s)}（{s.start_time:%Y-%m-%d %H:%M}）" if s.start_time else f"# 訓練報告：{_display_name(s)}", ""]
    L += _reading_guide("session", now)
    L += ["", f"活動 ID {s.activity_id}；項目 {sport_label(s.sport)}（{s.sport}）；細節等級 {'full' if 'activity' in s.sources else 'list'}；資料來源 {', '.join(s.sources)}", ""]

    # 基準（含本次區間時間）
    L += athlete_baseline(store, s.sport, {"hr": s.hr_zone_s, "power": s.power_zone_s})

    # 摘要
    L += ["", "## 本次訓練摘要", ""]
    L += _kv([
        ("名稱 / 項目", f"{_display_name(s)} / {sport_label(s.sport)}"),
        ("開始時間", f"{s.start_time:%Y-%m-%d %H:%M}（{s.timezone or ''}）" if s.start_time else None),
        ("地點", s.location_name),
        ("時間（計時 / 移動 / 總經過）", f"{fmt_duration(s.duration_s)} / {fmt_duration(s.moving_s)} / {fmt_duration(s.elapsed_s)}"),
        ("距離", f"{s.distance_m / 1000:.2f} km" if s.distance_m else None),
        ("平均配速 / GAP 配速", f"{fmt_pace(s.avg_pace_s_per_km)} / {fmt_pace(s.avg_gap_pace_s_per_km) if s.avg_gap_pace_s_per_km else '-'}" if run else None),
        ("平均配速（/100m）", fmt_pace100(s.avg_pace_s_per_km) if is_swim(s.sport) else None),
        ("平均 / 最高速度", f"{s.avg_speed_mps * 3.6:.1f} / {s.max_speed_mps * 3.6:.1f} km/h" if s.avg_speed_mps and s.max_speed_mps else None),
        ("平均 / 最大 / 最低心率", f"{_n(s.avg_hr)} / {_n(s.max_hr)} / {_n(summ.get('minHR'), 0)} bpm"),
        ("HR drift / Pa:Hr 脫鉤 / Pw:Hr 脫鉤", f"{_n(s.hr_drift_pct)}% / {_n(s.pa_hr_decoupling_pct)}% / {_n(s.pw_hr_decoupling_pct)}%"
         if any(v is not None for v in (s.hr_drift_pct, s.pa_hr_decoupling_pct, s.pw_hr_decoupling_pct)) else None),
        ("平均 / 最大 / 標準化功率", f"{_n(s.avg_power, 0)} / {_n(s.max_power, 0)} / {_n(s.normalized_power, 0)} W" if s.avg_power else None),
        ("TSS / IF", f"{_n(s.tss, 0)} / {_n(s.intensity_factor, 2)}" if s.tss or s.intensity_factor else None),
        ("總功（kJ）", _n(summ.get("totalWork"), 0) if summ.get("totalWork") else None),
        ("步頻 / 步幅 / 觸地時間 / 垂直振幅 / 垂直比",
         f"{_n(s.avg_cadence, 0)} spm / {_n(s.avg_stride_len_m, 2)} m / {_n(s.avg_gct_ms, 0)} ms / {_n(s.avg_vertical_osc_cm)} cm / {_n(s.avg_vertical_ratio)} %" if run else None),
        ("平均迴轉", f"{_n(s.avg_cadence, 0)} rpm" if ride and s.avg_cadence else None),
        ("有氧 TE / 無氧 TE / 效果標籤", f"{_n(s.aerobic_te)} / {_n(s.anaerobic_te)} / {s.te_label or ''}"),
        ("訓練負荷", _n(s.training_load, 0)),
        ("本次估的 VO2max", _n(s.vo2max)),
        ("熱量 / 估計流失水分", f"{_n(s.calories)} kcal / {_n(summ.get('waterEstimated'), 0)} ml" if s.calories else None),
        ("體力（開始潛在 → 結束潛在；最低可用）", f"{_n(summ.get('beginPotentialStamina'), 0)}% → {_n(summ.get('endPotentialStamina'), 0)}%；{_n(summ.get('minAvailableStamina'), 0)}%"
         if summ.get("beginPotentialStamina") is not None else None),
        ("Body Battery 變化", _n(summ.get("differenceBodyBattery"), 0) if summ.get("differenceBodyBattery") is not None else None),
        ("衝擊負荷（Impact Load）", f"{_km(s.impact_load if s.impact_load is not None else summ.get('impactLoad'))} km（詳見「跑步耐受度」）"
         if (s.impact_load or summ.get("impactLoad")) else None),
        ("步數", _n(summ.get("steps"), 0) if summ.get("steps") else None),
        ("中 / 高強度分鐘", f"{_n(summ.get('moderateIntensityMinutes'), 0)} / {_n(summ.get('vigorousIntensityMinutes'), 0)}"
         if summ.get("moderateIntensityMinutes") is not None else None),
        ("手錶上的自評（感受 / 費力度 1–10）", f"{s.garmin_feeling or '-'} / {_n(s.garmin_perceived_effort)}" if s.garmin_feeling or s.garmin_perceived_effort else None),
        ("Garmin 個人紀錄", "是" if s.is_pr else None),
    ])
    L += ["", "### 環境", ""]
    L += _kv([
        ("天氣", s.weather_desc if s.weather_desc and s.weather_desc.lower() != "unknown" else None), ("氣溫 / 體感 / 露點", f"{_n(s.temp_c)} / {_n(s.apparent_temp_c)} / {_n(s.dew_point_c)} °C" if s.temp_c is not None else None),
        ("相對濕度", f"{_n(s.humidity_pct, 0)}%" if s.humidity_pct is not None else None),
        ("風", f"{_n(s.wind_kph)} km/h {s.wind_dir or ''}" if s.wind_kph is not None else None),
        ("手錶溫度（最低–最高）", f"{_n(s.device_temp_min_c)}–{_n(s.device_temp_max_c)} °C" if s.device_temp_max_c is not None else None),
        ("空氣品質 AQI(US) / PM2.5", f"{_n(s.aqi_us)} / {_n(s.pm25)}" if s.aqi_us is not None else None),
        ("爬升 / 下降 / 海拔範圍", f"{_n(s.elevation_gain_m, 0)} / {_n(s.elevation_loss_m, 0)} m；{_n(s.elevation_min_m, 0)}–{_n(s.elevation_max_m, 0)} m"
         if s.elevation_gain_m is not None else None),
    ])
    # Garmin 跑走分類
    ss = (raw.get("activity") or {}).get("splitSummaries") if isinstance(raw.get("activity"), dict) else None
    if ss:
        rows = [[x.get("splitType"), _n(x.get("distance"), 0), fmt_duration(x.get("duration")), speed_text(s.sport, x.get("averageSpeed")) if x.get("averageSpeed") else "",
                 _n(x.get("averageHR"), 0), _n(x.get("averagePower"), 0)] for x in ss if isinstance(x, dict) and x.get("duration")]
        if rows:
            L += ["", "Garmin 動作分類摘要（RWD_RUN 跑 / RWD_WALK 走 / RWD_STAND 站 / INTERVAL_ACTIVE 計時中）：", ""]
            L += _table(["類型", "距離m", "時間", "配速/速度", "平均HR", "功率W"], rows)

    # 分段
    L += ["", "## 分段（每圈 / 每公里 / 每趟）", ""]
    L += _lap_table(s, raw)

    # 逐秒表
    names, samples = timeseries(raw)
    step = step_s or auto_step(s.duration_s)
    L += ["", f"## 逐秒資料（每 {step} 秒一列，各欄為該段平均；距離為該段末）", ""]
    if samples:
        hdr, rows = downsample(samples, step, s.sport)
        L += [f"原始樣本 {len(samples)} 筆（Garmin 最多回 2000 點；完整欄位見同名 .csv：{', '.join(names)}）", ""]
        L += _table(hdr, rows)
    else:
        L.append("（沒有逐秒資料" + ("" if "activity" in s.sources else "：只有清單摘要，`sync details` 可補") + "）")

    # 主觀回饋
    fb = store.get_feedback(s.activity_id)
    if fb and any(v is not None for k, v in fb.model_dump().items() if k not in ("activity_id", "updated_at")):
        L += ["", "## 我的主觀回饋", ""]
        L += _kv([("RPE（1–10）", fb.rpe), ("體感", fb.feeling), ("疼痛", fb.pain), ("生病", "是" if fb.sick else None), ("備註", fb.notes)])

    # 恢復：訓練日完整欄位 + 前 6 天與隔天
    rec = store.get_daily(day)
    L += ["", f"## 生理恢復：訓練日（{day}）", ""]
    if rec:
        L += _kv([
            ("睡眠（前一晚）", _join([("時長", fmt_duration(rec.sleep_total_min * 60) if rec.sleep_total_min else None),
                                 ("分數", f"{_n(rec.sleep_score)}（{rec.sleep_quality}）" if rec.sleep_score and rec.sleep_quality else _n(rec.sleep_score)),
                                 ("深/淺/REM/醒", f"{_n(rec.sleep_deep_min, 0)}/{_n(rec.sleep_light_min, 0)}/{_n(rec.sleep_rem_min, 0)}/{_n(rec.sleep_awake_min, 0)} 分" if rec.sleep_deep_min is not None else None),
                                 ("時段", f"{rec.sleep_start:%H:%M}–{rec.sleep_end:%H:%M}" if rec.sleep_start and rec.sleep_end else None),
                                 ("SpO2", f"{_n(rec.sleep_avg_spo2)}%" if rec.sleep_avg_spo2 else None), ("呼吸", f"{_n(rec.sleep_avg_respiration)}/min" if rec.sleep_avg_respiration else None),
                                 ("BB 充電", _n(rec.sleep_body_battery_change))])),
            ("HRV", _join([("昨夜", f"{_n(rec.hrv_last_night, 0)} ms" if rec.hrv_last_night else None), ("5 分鐘最高", _n(rec.hrv_5min_high, 0)), ("週平均", _n(rec.hrv_weekly_avg, 0)),
                           ("狀態", rec.hrv_status), ("基線", f"{_n(rec.hrv_baseline_low, 0)}–{_n(rec.hrv_baseline_high, 0)}" if rec.hrv_baseline_low else None)])),
            ("安靜心率", _join([("", f"{_n(rec.resting_hr)} bpm" if rec.resting_hr else None), ("7 天平均", _n(rec.resting_hr_7d_avg)),
                            ("當天最低/最高", f"{_n(rec.min_hr)}/{_n(rec.max_hr)}" if rec.min_hr else None)])),
            ("壓力", _join([("平均", f"{_n(rec.stress_avg)}（{rec.stress_qualifier}）" if rec.stress_qualifier and rec.stress_qualifier != "UNKNOWN" else _n(rec.stress_avg)),
                           ("最高", _n(rec.stress_max)),
                           ("休息/低/中/高", f"{_n(rec.stress_rest_min, 0)}/{_n(rec.stress_low_min, 0)}/{_n(rec.stress_medium_min, 0)}/{_n(rec.stress_high_min, 0)} 分" if rec.stress_rest_min is not None else None)])),
            ("Body Battery", _join([("最高/最低", f"{_n(rec.bb_high)}/{_n(rec.bb_low)}" if rec.bb_high is not None else None), ("充", _n(rec.bb_charged)), ("耗", _n(rec.bb_drained)), ("最新", _n(rec.bb_latest))])),
            ("訓練準備度", _join([("", f"{_n(rec.readiness_score)}（{rec.readiness_level or ''}{'；' + rec.readiness_feedback if rec.readiness_feedback else ''}）" if rec.readiness_score is not None else None),
                              ("建議恢復", f"{_n(rec.recovery_time_hours, 0)} 小時" if rec.recovery_time_hours is not None else None)])),
            ("訓練狀態 / 負荷", _join([("", rec.training_status), ("急性", _n(rec.acute_load, 0)), ("慢性", _n(rec.chronic_load, 0)),
                                  ("ACWR", f"{_n(rec.acwr, 2)}（{rec.acwr_status}）" if rec.acwr is not None and rec.acwr_status else _n(rec.acwr, 2))], sep="；")),
            ("四週負荷焦點", f"低有氧 {_n(rec.load_aerobic_low, 0)} / 高有氧 {_n(rec.load_aerobic_high, 0)} / 無氧 {_n(rec.load_anaerobic, 0)}（{rec.load_balance_feedback or ''}）"
             if rec.load_aerobic_low is not None else None),
            ("VO2max / 體能年齡", _join([("跑", _n(rec.vo2max_run)), ("騎", _n(rec.vo2max_cycle)), ("體能年齡", _n(rec.fitness_age, 0))])),
            ("熱適應", f"{_n(rec.heat_acclimation_pct)}%（{rec.heat_trend or ''}）" if rec.heat_acclimation_pct is not None else None),
            ("日常活動", _join([("步數", _n(rec.steps, 0)), ("活動熱量", f"{_n(rec.active_kcal, 0)} kcal" if rec.active_kcal else None),
                             ("中/高強度", f"{_n(rec.intensity_min_moderate, 0)}/{_n(rec.intensity_min_vigorous, 0)} 分" if rec.intensity_min_moderate is not None else None),
                             ("日均 SpO2", f"{_n(rec.avg_spo2)}%" if rec.avg_spo2 else None)])),
        ])
    else:
        L.append("（當天沒有每日資料；`sync daily` 可補）")
    trend = store.daily_range(day - timedelta(days=6), day + timedelta(days=1))
    if trend:
        L += ["", "### 前 6 天到隔天的恢復趨勢", ""]
        L += _recovery_rows(trend, day)

    # 跑步耐受度（跑步才有）
    if run:
        L += [""] + tolerance_session_section(store, s, summ, day)

    # 體能指標趨勢
    L += ["", "## 體能指標（一年內每月最後一個值）", ""]
    tl = _metric_trend_lines(store, day - timedelta(days=365), day + timedelta(days=1))
    L += tl or ["（沒有指標歷史；`sync history` 可補）"]

    # 近期訓練
    recent = [x for x in store.activities_between(day - timedelta(days=13), day + timedelta(days=1)) if x.activity_id != s.activity_id]
    L += ["", "## 近 14 天其他訓練", ""]
    if recent:
        L += _table(["日期", "項目", "名稱", "km", "時間", "配速/速度", "平均HR", "功率W", "負荷", "有氧TE", "Pa:Hr%", "細節"],
                    [[x.start_time.strftime("%m-%d %H:%M") if x.start_time else "", sport_label(x.sport), x.name or "", _n(x.distance_m / 1000 if x.distance_m else None, 2),
                      fmt_duration(x.duration_s), speed_text(x.sport, x.avg_speed_mps, x.avg_pace_s_per_km), _n(x.avg_hr), _n(x.avg_power, 0), _n(x.training_load, 0),
                      _n(x.aerobic_te), _n(x.pa_hr_decoupling_pct), "full" if "activity" in x.sources else "list"] for x in recent])
    else:
        L.append("（沒有）")
    L += ["", "### 近 8 週訓練量", ""]
    L += _weekly_table(store.activities_between(_week_start(day) - timedelta(weeks=7), day), _week_start(day) - timedelta(weeks=7), day)

    # 情境、名詞
    L += [""] + _context_section(store, day, full_notes=False)
    L += [""] + _glossary()
    meta = {"session": s, "csv_names": names, "samples": samples, "step_s": step}
    return "\n".join(L) + "\n", meta


# ---------------------------------------------------------------- 年度總結
def _sport_group(sport: Optional[str]) -> str:
    if is_run(sport):
        return "run"
    if is_ride(sport):
        return "ride"
    if is_swim(sport):
        return "swim"
    if sport and "strength" in sport:
        return "strength"
    return "other"


def _weekly_table(acts: list[TrainingSession], start: date, end: date) -> list[str]:
    weeks: dict[date, dict[str, Any]] = {}
    w = _week_start(start)
    while w <= end:
        weeks[w] = {"n": 0, "h": 0.0, "load": 0.0, "run_km": 0.0, "ride_h": 0.0, "ride_km": 0.0, "swim_km": 0.0, "str": 0, "other": 0}
        w += timedelta(weeks=1)
    for a in acts:
        if not a.start_time:
            continue
        b = weeks.get(_week_start(a.start_time.date()))
        if b is None:
            continue
        g = _sport_group(a.sport)
        b["n"] += 1
        b["h"] += (a.duration_s or 0) / 3600
        b["load"] += a.training_load or 0
        if g == "run":
            b["run_km"] += (a.distance_m or 0) / 1000
        elif g == "ride":
            b["ride_h"] += (a.duration_s or 0) / 3600
            b["ride_km"] += (a.distance_m or 0) / 1000
        elif g == "swim":
            b["swim_km"] += (a.distance_m or 0) / 1000
        elif g == "strength":
            b["str"] += 1
        else:
            b["other"] += 1
    rows = [[f"{w.isoformat()}（W{w.isocalendar()[1]:02d}）", b["n"], f"{b['h']:.1f}", _n(b["load"], 0), f"{b['run_km']:.1f}", f"{b['ride_h']:.1f}", f"{b['ride_km']:.0f}",
             f"{b['swim_km']:.1f}", b["str"], b["other"]] for w, b in weeks.items()]
    return _table(["週（週一）", "次數", "小時", "負荷", "跑 km", "騎 h", "騎 km", "游 km", "重訓", "其他"], rows)


def _monthly_rows(acts: list[TrainingSession], months: list[str]) -> list[str]:
    agg: dict[str, dict[str, Any]] = {m: {"n": 0, "h": 0.0, "load": 0.0, "elev": 0.0, "run_km": 0.0, "ride_km": 0.0, "ride_h": 0.0, "swim_km": 0.0, "str": 0, "other": 0, "days": set()}
                                      for m in months}
    for a in acts:
        m = _month(a.start_time)
        b = agg.get(m)
        if b is None:
            continue
        g = _sport_group(a.sport)
        b["n"] += 1; b["h"] += (a.duration_s or 0) / 3600; b["load"] += a.training_load or 0; b["elev"] += a.elevation_gain_m or 0
        b["days"].add(a.start_time.date())
        if g == "run": b["run_km"] += (a.distance_m or 0) / 1000
        elif g == "ride": b["ride_km"] += (a.distance_m or 0) / 1000; b["ride_h"] += (a.duration_s or 0) / 3600
        elif g == "swim": b["swim_km"] += (a.distance_m or 0) / 1000
        elif g == "strength": b["str"] += 1
        else: b["other"] += 1
    rows = [[m, b["n"], len(b["days"]), f"{b['h']:.1f}", _n(b["load"], 0), _n(b["elev"], 0), f"{b['run_km']:.1f}", f"{b['ride_km']:.0f}", f"{b['ride_h']:.1f}", f"{b['swim_km']:.1f}",
             b["str"], b["other"]] for m, b in agg.items()]
    return _table(["月", "次數", "訓練天", "小時", "負荷", "爬升m", "跑 km", "騎 km", "騎 h", "游 km", "重訓", "其他"], rows)


def _best(acts: list[TrainingSession], key, cond=lambda a: True):
    cands = [a for a in acts if cond(a) and key(a) is not None]
    return max(cands, key=key) if cands else None


def _act_line(a: Optional[TrainingSession], extra: str = "") -> Optional[str]:
    if not a:
        return None
    return (f"{a.start_time:%Y-%m-%d} {a.name or sport_label(a.sport)}：{_n(a.distance_m / 1000 if a.distance_m else None, 2)} km {fmt_duration(a.duration_s)} "
            f"{speed_text(a.sport, a.avg_speed_mps, a.avg_pace_s_per_km)} HR {_n(a.avg_hr)}" + (f" {extra}" if extra else "") + f"（id {a.activity_id}）")


def _run_section(runs: list[TrainingSession], months: list[str]) -> list[str]:
    if not runs:
        return []
    L = ["## 跑步", ""]
    by_m: dict[str, list[TrainingSession]] = defaultdict(list)
    for a in runs:
        by_m[_month(a.start_time)].append(a)
    rows = []
    for m in months:
        xs = by_m.get(m, [])
        if not xs:
            rows.append([m, 0, "", "", "", "", "", "", "", ""]); continue
        km = sum((a.distance_m or 0) for a in xs) / 1000
        il = [a.impact_load for a in xs if a.impact_load]
        hr = _mean([a.avg_hr for a in xs if a.avg_hr and (a.duration_s or 0) >= 1200], 0)
        pace = _mean([a.avg_pace_s_per_km for a in xs if a.avg_pace_s_per_km and (a.duration_s or 0) >= 1200], 0)
        eff = _mean([a.avg_speed_mps * 60 / a.avg_hr for a in xs if a.avg_hr and a.avg_speed_mps and (a.duration_s or 0) >= 1200], 2)
        dec = _mean([a.pa_hr_decoupling_pct for a in xs if a.pa_hr_decoupling_pct is not None], 1)
        longest = max(xs, key=lambda a: a.distance_m or 0)
        rows.append([m, len(xs), f"{km:.1f}", _km(sum(il)) if il else "", f"{sum((a.duration_s or 0) for a in xs) / 3600:.1f}", fmt_pace(pace) if pace else "", _n(hr), _n(eff, 2), _n(dec),
                     f"{(longest.distance_m or 0) / 1000:.1f}"])
    L += _table(["月", "次數", "km", "衝擊負荷km", "小時", "平均配速(≥20分)", "平均HR(≥20分)", "有氧效率 m/min/bpm", "平均Pa:Hr%", "最長km"], rows)
    L += ["", "有氧效率 = 平均速度(m/min) ÷ 平均心率；同心率下數字越高代表效率越好（受氣溫、地形影響，請對照月份與溫度）。"
          "衝擊負荷只有抓了細節（full）的跑步才有，是該月有細節跑步的合計。", ""]
    L += ["個人最佳（一年內）：", ""]
    L += _kv([
        ("最長距離", _act_line(_best(runs, lambda a: a.distance_m))),
        ("≥5 km 最快平均配速", _act_line(_best(runs, lambda a: -a.avg_pace_s_per_km if a.avg_pace_s_per_km else None, lambda a: (a.distance_m or 0) >= 5000))),
        ("≥10 km 最快平均配速", _act_line(_best(runs, lambda a: -a.avg_pace_s_per_km if a.avg_pace_s_per_km else None, lambda a: (a.distance_m or 0) >= 10000))),
        ("≥21 km 最快平均配速", _act_line(_best(runs, lambda a: -a.avg_pace_s_per_km if a.avg_pace_s_per_km else None, lambda a: (a.distance_m or 0) >= 21000))),
        ("最高訓練負荷", _act_line(_best(runs, lambda a: a.training_load), )),
        ("最高單次衝擊負荷", _act_line(_best(runs, lambda a: a.impact_load, lambda a: (a.impact_load or 0) > 0), f"衝擊負荷 {_km(_best(runs, lambda a: a.impact_load, lambda a: (a.impact_load or 0) > 0).impact_load)} km")
         if any(a.impact_load for a in runs) else None),
        ("最大爬升", _act_line(_best(runs, lambda a: a.elevation_gain_m, lambda a: (a.elevation_gain_m or 0) > 0), )),
    ])
    prs = [a for a in runs if a.is_pr]
    if prs:
        L += ["", "Garmin 標記為個人紀錄（PR）的跑步：", ""] + [f"- {_act_line(a)}" for a in prs]
    return L


def _ride_section(rides: list[TrainingSession], months: list[str]) -> list[str]:
    if not rides:
        return []
    L = ["## 騎車（含室內）", ""]
    by_m: dict[str, list[TrainingSession]] = defaultdict(list)
    for a in rides:
        by_m[_month(a.start_time)].append(a)
    rows = []
    for m in months:
        xs = by_m.get(m, [])
        if not xs:
            rows.append([m, 0, "", "", "", "", "", "", "", ""]); continue
        indoor = sum(1 for a in xs if a.sport and ("indoor" in a.sport or "virtual" in a.sport))
        rows.append([m, len(xs), indoor, f"{sum((a.duration_s or 0) for a in xs) / 3600:.1f}", f"{sum((a.distance_m or 0) for a in xs) / 1000:.0f}",
                     _n(_mean([a.avg_power for a in xs if a.avg_power], 0)), _n(_mean([a.normalized_power for a in xs if a.normalized_power], 0)),
                     _n(_mean([a.avg_hr for a in xs if a.avg_hr], 0)), _n(_mean([a.pw_hr_decoupling_pct for a in xs if a.pw_hr_decoupling_pct is not None], 1)),
                     f"{max((a.duration_s or 0) for a in xs) / 3600:.1f}"])
    L += _table(["月", "次數", "室內", "小時", "km", "平均功率W", "平均NP", "平均HR", "平均Pw:Hr%", "最長h"], rows)
    L += ["", "個人最佳（一年內）：", ""]
    L += _kv([
        ("最長時間", _act_line(_best(rides, lambda a: a.duration_s))),
        ("最長距離", _act_line(_best(rides, lambda a: a.distance_m))),
        ("≥60 分最高 NP", _act_line(_best(rides, lambda a: a.normalized_power, lambda a: (a.duration_s or 0) >= 3600), )),
        ("最高訓練負荷", _act_line(_best(rides, lambda a: a.training_load))),
        ("最大爬升", _act_line(_best(rides, lambda a: a.elevation_gain_m, lambda a: (a.elevation_gain_m or 0) > 0))),
    ])
    return L


def _swim_section(swims: list[TrainingSession], months: list[str]) -> list[str]:
    if not swims:
        return []
    L = ["## 游泳", ""]
    by_m: dict[str, list[TrainingSession]] = defaultdict(list)
    for a in swims:
        by_m[_month(a.start_time)].append(a)
    rows = []
    for m in months:
        xs = by_m.get(m, [])
        if not xs:
            rows.append([m, 0, "", "", "", "", ""]); continue
        ow = sum(1 for a in xs if "open" in (a.sport or ""))
        rows.append([m, len(xs), ow, f"{sum((a.distance_m or 0) for a in xs) / 1000:.1f}", f"{sum((a.duration_s or 0) for a in xs) / 3600:.1f}",
                     fmt_pace100(_mean([a.avg_pace_s_per_km for a in xs if a.avg_pace_s_per_km], 0)), _n(_mean([a.avg_hr for a in xs if a.avg_hr], 0))])
    L += _table(["月", "次數", "開放水域", "km", "小時", "平均配速/100m", "平均HR"], rows)
    L += ["", "個人最佳（一年內）：", ""]
    L += _kv([("最長距離", _act_line(_best(swims, lambda a: a.distance_m))),
              ("≥1 km 最快配速", _act_line(_best(swims, lambda a: -a.avg_pace_s_per_km if a.avg_pace_s_per_km else None, lambda a: (a.distance_m or 0) >= 1000)))])
    return L


def _recovery_monthly(store: Store, start: date, end: date) -> list[str]:
    recs = store.daily_range(start, end)
    if not recs:
        return ["（沒有每日恢復資料）"]
    by_m: dict[str, list[DailyRecovery]] = defaultdict(list)
    for r in recs:
        by_m[r.date.strftime("%Y-%m")].append(r)
    rows = []
    for m in sorted(by_m):
        xs = by_m[m]
        status = defaultdict(int)
        for r in xs:
            if r.training_status:
                status[r.training_status] += 1
        hrv_low = sum(1 for r in xs if r.hrv_status and r.hrv_status != "BALANCED")
        rows.append([m, len(xs), _n(_mean([r.resting_hr for r in xs])), _n(_mean([r.hrv_last_night for r in xs], 0)), f"{hrv_low}/{sum(1 for r in xs if r.hrv_status)}",
                     _n(_mean([r.sleep_score for r in xs], 0)), _n(_mean([r.sleep_total_min / 60 for r in xs if r.sleep_total_min])),
                     _n(_mean([r.sleep_deep_min for r in xs], 0)), _n(_mean([r.sleep_rem_min for r in xs], 0)), _n(_mean([r.stress_avg for r in xs], 0)),
                     f"{_n(_mean([r.bb_high for r in xs], 0))}/{_n(_mean([r.bb_low for r in xs], 0))}", _n(_mean([r.readiness_score for r in xs], 0)),
                     _n(_mean([r.acwr for r in xs], 2)), _n(_mean([r.vo2max_run for r in xs])), _n(_mean([r.steps for r in xs], 0)),
                     ", ".join(f"{k}×{v}" for k, v in sorted(status.items(), key=lambda kv: -kv[1])[:3])])
    return _table(["月", "天數", "RHR", "HRV", "HRV非平衡天/有資料天", "睡眠分", "睡眠h", "深睡min", "REM min", "壓力", "BB高/低", "準備度", "ACWR", "VO2max", "步數", "訓練狀態（天數）"], rows)


def _weight_lines(store: Store) -> list[str]:
    prof = Context(store).get_profile()
    pts: dict[str, float] = {}
    body = prof.get("garmin_body") or {}
    lw = prof.get("latest_weight") or {}
    if lw.get("date") and lw.get("weight_kg"):
        pts[lw["date"]] = lw["weight_kg"]
    path = config.RAW_DIR / "physio" / "profile.json"
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        w = raw.get("weigh_ins") or {}
        for x in w.get("dailyWeightSummaries") or []:
            if isinstance(x, dict) and x.get("summaryDate") and x.get("latestWeight", {}).get("weight"):
                pts[x["summaryDate"]] = round(float(x["latestWeight"]["weight"]) / 1000, 1)
        for k in ("previousDateWeight",):
            x = w.get(k) or {}
            if x.get("calendarDate") and x.get("weight") not in (None, "None"):
                pts[x["calendarDate"]] = round(float(x["weight"]) / 1000, 1)
    if not pts and body.get("weight_kg"):
        return [f"- 目前設定體重 {body['weight_kg']} kg（沒有量測紀錄）"]
    return [f"- {d}：{kg} kg" for d, kg in sorted(pts.items())] or ["（沒有體重資料）"]


def year_report(store: Store, end: Optional[date] = None, days: Optional[int] = None, now: Optional[datetime] = None) -> tuple[str, dict[str, Any]]:
    now = now or datetime.now()
    end = end or now.date()
    days = days or config.REPORT_SUMMARY_DAYS
    start = end - timedelta(days=days - 1)
    acts = store.activities_between(start, end)
    months = []
    m = date(start.year, start.month, 1)
    while m <= end:
        months.append(m.strftime("%Y-%m"))
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    ctx = Context(store)

    L: list[str] = [f"# 訓練總結：{start} ~ {end}（{days} 天）", ""]
    L += _reading_guide("year", now)
    L += ["", f"共 {len(acts)} 筆活動；資料從 {acts[0].start_time:%Y-%m-%d} 到 {acts[-1].start_time:%Y-%m-%d}" if acts else "（這段期間沒有活動）", ""]
    L += athlete_baseline(store)

    # 總覽
    L += ["", "## 總覽（依項目）", ""]
    by_sport: dict[str, list[TrainingSession]] = defaultdict(list)
    for a in acts:
        by_sport[a.sport or "?"].append(a)
    rows = []
    for sp, xs in sorted(by_sport.items(), key=lambda kv: -len(kv[1])):
        rows.append([f"{sport_label(sp)}（{sp}）", len(xs), f"{sum((a.duration_s or 0) for a in xs) / 3600:.1f}", f"{sum((a.distance_m or 0) for a in xs) / 1000:.1f}",
                     _n(sum((a.training_load or 0) for a in xs), 0), _n(sum((a.elevation_gain_m or 0) for a in xs), 0), _n(_mean([a.avg_hr for a in xs if a.avg_hr], 0)),
                     sum(1 for a in xs if "activity" in a.sources)])
    rows.append(["**合計**", len(acts), f"{sum((a.duration_s or 0) for a in acts) / 3600:.1f}", f"{sum((a.distance_m or 0) for a in acts) / 1000:.1f}",
                 _n(sum((a.training_load or 0) for a in acts), 0), _n(sum((a.elevation_gain_m or 0) for a in acts), 0), "", sum(1 for a in acts if "activity" in a.sources)])
    L += _table(["項目", "次數", "小時", "km", "負荷", "爬升m", "平均HR", "有細節筆數"], rows)
    train_days = len({a.start_time.date() for a in acts if a.start_time})
    weeks = max(days / 7, 1)
    L += ["", f"訓練天數 {train_days} / {days} 天；平均每週 {len(acts) / weeks:.1f} 次、{sum((a.duration_s or 0) for a in acts) / 3600 / weeks:.1f} 小時。"]

    L += ["", "## 每月訓練量", ""] + _monthly_rows(acts, months)
    L += ["", "## 每週訓練量", ""] + _weekly_table(acts, start, end)
    L += [""] + _run_section([a for a in acts if _sport_group(a.sport) == "run"], months)
    tol = tolerance_year_section(store, start, end, months)
    if tol:
        L += [""] + tol
    L += [""] + _ride_section([a for a in acts if _sport_group(a.sport) == "ride"], months)
    L += [""] + _swim_section([a for a in acts if _sport_group(a.sport) == "swim"], months)
    others = [a for a in acts if _sport_group(a.sport) in ("strength", "other") and a.sport != "multi_sport"]
    if others:
        cnt: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for a in others:
            cnt[_month(a.start_time)][sport_label(a.sport)] += 1
        L += ["", "## 重訓與其他", ""] + [f"- {m}：" + ", ".join(f"{k} {v} 次" for k, v in cnt[m].items()) for m in months if m in cnt]
    multi = [a for a in acts if a.sport == "multi_sport"]
    if multi:
        L += ["", "多項（三鐵）活動：", ""] + [f"- {_act_line(a)}" for a in multi]

    # 指標趨勢：月 × 指標
    L += ["", "## 體能指標趨勢（每月最後一個值）", ""]
    metrics = [m for m in METRIC_ORDER if store.metric_series(m, start, end)]
    if metrics:
        table: dict[str, dict[str, str]] = defaultdict(dict)
        for m in metrics:
            for r in store.metric_series(m, start, end):
                table[r["date"][:7]][m] = _fmt_metric(m, r["value"])
        L += _table(["月"] + [METRIC_LABELS[m] for m in metrics], [[mo] + [table[mo].get(m, "") for m in metrics] for mo in months if mo in table])
        first_last = []
        for m in metrics:
            ser = store.metric_series(m, start, end)
            first_last.append(f"{METRIC_LABELS[m]} {ser[0]['date']} {_fmt_metric(m, ser[0]['value'])} → {ser[-1]['date']} {_fmt_metric(m, ser[-1]['value'])}")
        L += ["", "首尾變化：" + "；".join(first_last)]
    else:
        L.append("（沒有指標歷史；`sync history` 可補）")

    L += ["", "## 恢復與健康（月平均）", ""] + _recovery_monthly(store, start, end)
    L += ["", "## 體重紀錄", ""] + _weight_lines(store)

    # 賽事
    L += ["", "## 賽事", ""]
    races = [e for e in ctx.list_events(active_only=False, kind="race")]
    if races:
        for e in sorted(races, key=lambda e: e.get("start_date") or "9999"):
            line = f"- {e.get('start_date') or '日期未定'} {e['title']}（{e['status']}，優先級 {e.get('priority') or '-'}）{e.get('notes') or ''}"
            if e.get("start_date") and e["status"] == "done":
                day_acts = [a for a in acts if a.start_time and a.start_time.date().isoformat() == e["start_date"]]
                for a in day_acts:
                    line += f"\n  - 當天活動：{_act_line(a)}"
            L.append(line)
    else:
        L.append("（記憶裡沒有賽事）")

    # 傷病
    L += ["", "## 傷病與限制", ""]
    ev = [e for e in ctx.list_events(active_only=False) if e["kind"] in ("illness", "injury", "constraint")]
    notes = [n for n in ctx.list_notes(active_only=False, limit=500) if n["category"] in ("injury", "illness")]
    L += [f"- [{e['kind']} {e.get('start_date') or ''}~{e.get('end_date') or ''} {e['status']}] {e['title']} {e.get('notes') or ''}" for e in ev]
    L += [f"- [{n['category']} {n['created_at'][:10]}{'' if n['active'] else '，已結案'}] {n['content']}" for n in sorted(notes, key=lambda n: n["created_at"])]
    if not ev and not notes:
        L.append("（沒有紀錄）")

    L += [""] + _context_section(store, end, full_notes=True)

    # 全部活動
    L += ["", f"## 全部活動清單（{len(acts)} 筆，舊到新）", ""]
    fbs = {r[0]: r[1] for r in store.conn.execute("SELECT activity_id, rpe FROM session_feedback WHERE rpe IS NOT NULL")}
    L += _table(["日期", "項目", "名稱", "km", "時間", "配速/速度", "平均HR", "最大HR", "功率W", "NP", "負荷", "有氧TE", "無氧TE", "爬升m", "溫度", "Pa:Hr%", "RPE", "PR", "細節", "id"],
                [[a.start_time.strftime("%Y-%m-%d %H:%M") if a.start_time else "", sport_label(a.sport), (a.name or "").replace("|", "/"), _n(a.distance_m / 1000 if a.distance_m else None, 2),
                  fmt_duration(a.duration_s), speed_text(a.sport, a.avg_speed_mps, a.avg_pace_s_per_km), _n(a.avg_hr), _n(a.max_hr), _n(a.avg_power, 0), _n(a.normalized_power, 0),
                  _n(a.training_load, 0), _n(a.aerobic_te), _n(a.anaerobic_te), _n(a.elevation_gain_m, 0), _n(a.temp_c, 0), _n(a.pa_hr_decoupling_pct), _n(fbs.get(a.activity_id)),
                  "PR" if a.is_pr else "", "full" if "activity" in a.sources else "list", a.activity_id] for a in acts])
    L += [""] + _glossary()
    return "\n".join(L) + "\n", {"activities": acts, "start": start, "end": end}


# ---------------------------------------------------------------- 標誌性訓練紀錄
PB_TOP_N = 5
ACT_COLS = ["日期", "項目", "名稱", "km", "時間", "配速/速度", "平均HR", "最大HR", "功率W", "NP", "負荷", "有氧TE", "爬升m", "溫度", "Pa:Hr%", "細節", "id"]


def _dist(a: TrainingSession) -> float:
    return a.distance_m or 0.0


def _dur(a: TrainingSession) -> float:
    return a.duration_s or 0.0


def _indoor(a: TrainingSession) -> bool:
    return bool(a.sport) and any(k in a.sport for k in ("indoor", "virtual", "treadmill"))


def _act_cells(a: TrainingSession) -> list[Any]:
    return [a.start_time.strftime("%Y-%m-%d") if a.start_time else "", sport_label(a.sport), (a.name or "").replace("|", "/"),
            _n(_dist(a) / 1000 if a.distance_m else None, 2), fmt_duration(a.duration_s), speed_text(a.sport, a.avg_speed_mps, a.avg_pace_s_per_km),
            _n(a.avg_hr), _n(a.max_hr), _n(a.avg_power, 0), _n(a.normalized_power, 0), _n(a.training_load, 0), _n(a.aerobic_te), _n(a.elevation_gain_m, 0),
            _n(a.temp_c, 0), _n(a.pa_hr_decoupling_pct), "full" if "activity" in a.sources else "list", a.activity_id]


def pb_categories() -> list[dict[str, Any]]:
    """個人最佳的類別：group / label / cond（哪些活動算）/ score（越大越好）/ fmt（成績文字）。"""
    cats: list[dict[str, Any]] = []

    def add(group: str, label: str, cond: Any, score: Any, fmt: Any) -> None:
        cats.append({"group": group, "label": label, "cond": cond, "score": score, "fmt": fmt})

    for km in (5, 10, 15, 21.1, 30, 42.2):
        add("跑步", f"≥{km:g} km 最快平均配速",
            lambda a, km=km: is_run(a.sport) and _dist(a) >= km * 1000 - 50 and bool(a.avg_pace_s_per_km),
            lambda a: -a.avg_pace_s_per_km, lambda a: fmt_pace(a.avg_pace_s_per_km))
    add("跑步", "最長距離", lambda a: is_run(a.sport) and _dist(a) > 0, _dist, lambda a: f"{_dist(a) / 1000:.2f} km")
    add("跑步", "最長時間", lambda a: is_run(a.sport) and _dur(a) > 0, _dur, lambda a: fmt_duration(a.duration_s))
    add("跑步", "最大爬升", lambda a: is_run(a.sport) and (a.elevation_gain_m or 0) > 0, lambda a: a.elevation_gain_m, lambda a: f"{a.elevation_gain_m:.0f} m")
    add("跑步", "最高訓練負荷", lambda a: is_run(a.sport) and (a.training_load or 0) > 0, lambda a: a.training_load, lambda a: f"{a.training_load:.0f}")
    add("跑步", "最高單次衝擊負荷", lambda a: is_run(a.sport) and (a.impact_load or 0) > 0, lambda a: a.impact_load, lambda a: f"{a.impact_load / 1000:.1f} km")
    add("跑步", "≥20 分最高平均功率", lambda a: is_run(a.sport) and _dur(a) >= 1200 and (a.avg_power or 0) > 0, lambda a: a.avg_power, lambda a: f"{a.avg_power:.0f} W")
    add("騎車", "最長距離", lambda a: is_ride(a.sport) and _dist(a) > 0, _dist, lambda a: f"{_dist(a) / 1000:.1f} km")
    add("騎車", "最長時間", lambda a: is_ride(a.sport) and _dur(a) > 0, _dur, lambda a: fmt_duration(a.duration_s))
    add("騎車", "≥60 分最高標準化功率", lambda a: is_ride(a.sport) and _dur(a) >= 3600 and (a.normalized_power or 0) > 0, lambda a: a.normalized_power, lambda a: f"{a.normalized_power:.0f} W")
    add("騎車", "≥60 分最高平均功率", lambda a: is_ride(a.sport) and _dur(a) >= 3600 and (a.avg_power or 0) > 0, lambda a: a.avg_power, lambda a: f"{a.avg_power:.0f} W")
    add("騎車", "≥60 分最高平均速度（戶外）", lambda a: is_ride(a.sport) and not _indoor(a) and _dur(a) >= 3600 and (a.avg_speed_mps or 0) > 0,
        lambda a: a.avg_speed_mps, lambda a: f"{a.avg_speed_mps * 3.6:.1f} km/h")
    add("騎車", "最大爬升", lambda a: is_ride(a.sport) and (a.elevation_gain_m or 0) > 0, lambda a: a.elevation_gain_m, lambda a: f"{a.elevation_gain_m:.0f} m")
    add("騎車", "最高訓練負荷", lambda a: is_ride(a.sport) and (a.training_load or 0) > 0, lambda a: a.training_load, lambda a: f"{a.training_load:.0f}")
    add("游泳", "最長距離", lambda a: is_swim(a.sport) and _dist(a) > 0, _dist, lambda a: f"{_dist(a) / 1000:.2f} km")
    add("游泳", "≥1 km 最快配速", lambda a: is_swim(a.sport) and _dist(a) >= 950 and bool(a.avg_pace_s_per_km), lambda a: -a.avg_pace_s_per_km, lambda a: fmt_pace100(a.avg_pace_s_per_km))
    add("多項", "最長時間", lambda a: a.sport == "multi_sport" and _dur(a) > 0, _dur, lambda a: fmt_duration(a.duration_s))
    return cats


def pb_top(acts: list[TrainingSession], cat: dict[str, Any], n: int = PB_TOP_N) -> list[TrainingSession]:
    """某類別的前 n 名；同成績以較早達成的排前面。"""
    xs = [a for a in acts if cat["cond"](a)]
    xs.sort(key=lambda a: (-cat["score"](a), a.start_time or datetime.min))
    return xs[:n]


def pb_timeline(acts: list[TrainingSession], cats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """依時間順序列出每次刷新紀錄的活動：[{date, cat, act, prev}]；prev=None 表示該類別第一筆。"""
    events: list[dict[str, Any]] = []
    ordered = sorted([a for a in acts if a.start_time], key=lambda a: a.start_time)
    for cat in cats:
        best: Optional[TrainingSession] = None
        for a in ordered:
            if not cat["cond"](a):
                continue
            if best is None or cat["score"](a) > cat["score"](best):
                events.append({"date": a.start_time.date(), "cat": cat, "act": a, "prev": best})
                best = a
    events.sort(key=lambda e: (e["date"], e["cat"]["group"], e["cat"]["label"]))
    return events


def fastest_km_laps(acts: list[TrainingSession], n: int = PB_TOP_N) -> list[tuple[float, TrainingSession, Split]]:
    """有分段資料的跑步裡，距離 950–1050 m 的分段依配速排序（秒/公里）。"""
    rows: list[tuple[float, TrainingSession, Split]] = []
    for a in acts:
        if not is_run(a.sport):
            continue
        for sp in a.splits:
            if sp.distance_m and sp.duration_s and 950 <= sp.distance_m <= 1050 and sp.duration_s > 120:
                rows.append((sp.duration_s / sp.distance_m * 1000, a, sp))
    rows.sort(key=lambda r: (r[0], r[1].start_time or datetime.min))
    return rows[:n]


def milestones_report(store: Store, now: Optional[datetime] = None, long_hours: Optional[float] = None) -> tuple[str, dict[str, Any]]:
    now = now or datetime.now()
    hours = config.REPORT_LONG_HOURS if long_hours is None else long_hours
    acts = store.activities_between(date(1970, 1, 1), now.date())
    cats = pb_categories()
    first = acts[0].start_time.date().isoformat() if acts and acts[0].start_time else "?"
    L: list[str] = [f"# 標誌性訓練紀錄（全部資料 {first} ~ {now.date()}，{len(acts)} 筆活動）", ""]
    L += _reading_guide("milestones", now)
    L += [""] + athlete_baseline(store)

    long_ = [a for a in acts if _dur(a) > hours * 3600]
    L += ["", f"## 超過 {hours:g} 小時的訓練（{len(long_)} 筆）", ""]
    if long_:
        cnt = Counter(sport_label(a.sport) for a in long_)
        L += ["依項目：" + "、".join(f"{k} {v} 次" for k, v in cnt.most_common()), ""]
        L += _table(ACT_COLS, [_act_cells(a) for a in long_])
    else:
        L.append("（沒有）")

    prs = [a for a in acts if a.is_pr]
    L += ["", f"## Garmin 標記的個人紀錄（{len(prs)} 筆）", "",
          "Garmin 在活動上傳時依自己的規則（最快 1 km / 5 km / 10 km、最長距離等）標記的 PR；這裡列出被標記的活動，Garmin 沒說是哪一項。", ""]
    L += _table(ACT_COLS, [_act_cells(a) for a in prs]) if prs else ["（沒有）"]
    tol = tolerance_milestones_section(store, now.date())
    if tol:
        L += [""] + tol

    L += ["", f"## 個人最佳（各類別前 {PB_TOP_N} 名）", "", "同成績以較早達成的排前面。跑步配速類別以整筆活動的平均配速計，門檻為活動距離。", ""]
    for group in ("跑步", "騎車", "游泳", "多項"):
        blocks: list[str] = []
        for cat in [c for c in cats if c["group"] == group]:
            top = pb_top(acts, cat)
            if not top:
                continue
            blocks += [f"#### {cat['label']}", ""] + _table(["名次", "成績"] + ACT_COLS, [[i + 1, cat["fmt"](a)] + _act_cells(a) for i, a in enumerate(top)]) + [""]
        if blocks:
            L += [f"### {group}", ""] + blocks
    laps = fastest_km_laps(acts)
    if laps:
        L += ["#### 最快單公里分段（有分段資料的跑步，分段距離 950–1050 m）", ""]
        L += _table(["名次", "配速", "日期", "名稱", "分段#", "分段m", "分段時間", "分段HR", "分段功率W", "活動 id"],
                    [[i + 1, fmt_pace(pace), a.start_time.strftime("%Y-%m-%d") if a.start_time else "", a.name or "", sp.index, _n(sp.distance_m, 0),
                      fmt_duration(sp.duration_s), _n(sp.avg_hr), _n(sp.avg_power, 0), a.activity_id] for i, (pace, a, sp) in enumerate(laps)])

    events = pb_timeline(acts, cats)
    breaks = [e for e in events if e["prev"] is not None]
    firsts = [e for e in events if e["prev"] is None]
    L += ["", f"## 破紀錄時間線（刷新 {len(breaks)} 次，舊到新）", ""]
    for e in breaks:
        a, cat, prev = e["act"], e["cat"], e["prev"]
        L.append(f"- {e['date']} {cat['group']}・{cat['label']}：**{cat['fmt'](a)}**（前紀錄 {cat['fmt'](prev)}，{prev.start_time:%Y-%m-%d}）"
                 f"｜{a.name or sport_label(a.sport)}，{_n(_dist(a) / 1000 if a.distance_m else None, 2)} km {fmt_duration(a.duration_s)}，HR {_n(a.avg_hr) or '-'}，id {a.activity_id}")
    if not breaks:
        L.append("（沒有）")
    if firsts:
        L += ["", "各類別的第一筆資料（基準，不算刷新）：", ""]
        L += [f"- {e['date']} {e['cat']['group']}・{e['cat']['label']}：{e['cat']['fmt'](e['act'])}（{e['act'].name or sport_label(e['act'].sport)}，id {e['act'].activity_id}）" for e in firsts]
    L += [""] + _glossary()
    return "\n".join(L) + "\n", {"activities": acts, "long": long_, "prs": prs, "events": events, "hours": hours}


# ---------------------------------------------------------------- 寫檔
ACTIVITY_CSV_FIELDS = ["activity_id", "start_time", "sport", "name", "distance_m", "duration_s", "moving_s", "avg_speed_mps", "avg_pace_s_per_km", "avg_gap_pace_s_per_km",
                       "avg_hr", "max_hr", "hr_drift_pct", "pa_hr_decoupling_pct", "pw_hr_decoupling_pct", "avg_power", "max_power", "normalized_power", "tss", "intensity_factor",
                       "avg_cadence", "avg_stride_len_m", "avg_gct_ms", "avg_vertical_osc_cm", "avg_vertical_ratio", "aerobic_te", "anaerobic_te", "te_label", "training_load", "impact_load", "vo2max",
                       "calories", "temp_c", "apparent_temp_c", "humidity_pct", "wind_kph", "aqi_us", "pm25", "elevation_gain_m", "elevation_loss_m", "garmin_feeling",
                       "garmin_perceived_effort", "is_pr", "hr_zone_s", "power_zone_s"]

README_TEXT = """# Garmin 訓練報告

這個資料夾由 garmincoach 自動產生，內容是給 ChatGPT 等 AI 助理閱讀的訓練資料。把檔案上傳（或貼上）後就可以直接問問題。

- `latest_session.md`：最近一次訓練的完整報告（同名 .csv 是 Garmin 回傳的全部逐秒樣本）。
- `sessions/日期_時間_項目_id.md`：每一次訓練各一份，同步到新訓練時自動新增。
- `year_summary.md`：過去一年的訓練總結（同名 _activities.csv 是全部活動的欄位清單），有新訓練或超過一天會自動更新。
- `milestones.md`：標誌性訓練紀錄（全部資料）：超過 2 小時的訓練、Garmin 標記的 PR、跑步耐受度與週衝擊負荷、各類別個人最佳前 5 名、破紀錄時間線。

跑步報告與年度總結都有「跑步耐受度（Running Tolerance）」一節：單次衝擊負荷、每天的 7 天滾動負荷與 Garmin 狀態、每週（週日–週六）累計與耐受度。

建議用法：問單次訓練丟 `latest_session.md`；問趨勢、課表、年度回顧丟 `year_summary.md`；問 PB、長距離經驗、比賽目標設定丟 `milestones.md`。
"""


def _ensure_dir(out_dir: Optional[Path]) -> Path:
    d = Path(out_dir or config.REPORT_DIR).expanduser()
    (d / "sessions").mkdir(parents=True, exist_ok=True)
    readme = d / "README.md"
    if not readme.exists():
        readme.write_text(README_TEXT, encoding="utf-8")
    return d


def session_filename(s: TrainingSession) -> str:
    ts = s.start_time.strftime("%Y-%m-%d_%H%M") if s.start_time else "unknown"
    return f"{ts}_{s.sport or 'activity'}_{s.activity_id}"


def write_session_report(store: Store, activity_id: Optional[int] = None, out_dir: Optional[Path] = None, step_s: Optional[int] = None,
                         with_csv: Optional[bool] = None, update_latest: bool = True) -> dict[str, Any]:
    """寫 sessions/<name>.md（+ .csv），並複製成 latest_session.md（如果這筆是最新的）。"""
    with_csv = config.REPORT_CSV if with_csv is None else with_csv
    md, meta = session_report(store, activity_id, step_s)
    s: TrainingSession = meta["session"]
    d = _ensure_dir(out_dir)
    base = d / "sessions" / session_filename(s)
    md_path = base.with_suffix(".md")
    md_path.write_text(md, encoding="utf-8")
    csv_path = None
    if with_csv and meta["samples"]:
        csv_path = base.with_suffix(".csv")
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=meta["csv_names"], extrasaction="ignore")
            w.writeheader()
            w.writerows(meta["samples"])
    latest = store.latest_activity()
    if update_latest and latest and latest.activity_id == s.activity_id:
        shutil.copyfile(md_path, d / "latest_session.md")
        if csv_path:
            shutil.copyfile(csv_path, d / "latest_session.csv")
        elif (d / "latest_session.csv").exists():
            (d / "latest_session.csv").unlink()
    log.info("報告 %s（%d 字，逐秒 %d 筆）", md_path, len(md), len(meta["samples"]))
    return {"activity_id": s.activity_id, "name": _display_name(s), "md": str(md_path), "csv": str(csv_path) if csv_path else None,
            "chars": len(md), "samples": len(meta["samples"]), "step_s": meta["step_s"]}


def write_year_report(store: Store, out_dir: Optional[Path] = None, days: Optional[int] = None, with_csv: Optional[bool] = None) -> dict[str, Any]:
    with_csv = config.REPORT_CSV if with_csv is None else with_csv
    md, meta = year_report(store, days=days)
    d = _ensure_dir(out_dir)
    md_path = d / "year_summary.md"
    md_path.write_text(md, encoding="utf-8")
    csv_path = None
    if with_csv:
        csv_path = d / "year_summary_activities.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=ACTIVITY_CSV_FIELDS, extrasaction="ignore")
            w.writeheader()
            for a in meta["activities"]:
                row = a.model_dump(mode="json")
                row["hr_zone_s"] = json.dumps(row.get("hr_zone_s") or {}); row["power_zone_s"] = json.dumps(row.get("power_zone_s") or {})
                w.writerow(row)
    log.info("年度總結 %s（%d 字，%d 筆活動）", md_path, len(md), len(meta["activities"]))
    return {"md": str(md_path), "csv": str(csv_path) if csv_path else None, "chars": len(md), "activities": len(meta["activities"]),
            "start": meta["start"].isoformat(), "end": meta["end"].isoformat()}


def write_milestones_report(store: Store, out_dir: Optional[Path] = None, long_hours: Optional[float] = None) -> dict[str, Any]:
    md, meta = milestones_report(store, long_hours=long_hours)
    d = _ensure_dir(out_dir)
    md_path = d / "milestones.md"
    md_path.write_text(md, encoding="utf-8")
    log.info("標誌性紀錄 %s（%d 字；長時間 %d、PR %d、刷新 %d）", md_path, len(md), len(meta["long"]), len(meta["prs"]), sum(1 for e in meta["events"] if e["prev"]))
    return {"md": str(md_path), "chars": len(md), "long": len(meta["long"]), "prs": len(meta["prs"]), "events": sum(1 for e in meta["events"] if e["prev"]),
            "hours": meta["hours"], "activities": len(meta["activities"])}


def summary_stale(out_dir: Optional[Path] = None, max_age_h: float = 24) -> bool:
    p = Path(out_dir or config.REPORT_DIR).expanduser() / "year_summary.md"
    return not p.exists() or (time.time() - p.stat().st_mtime) > max_age_h * 3600


def after_sync(store: Store, new_ids: Iterable[int], out_dir: Optional[Path] = None, force_summary: bool = False) -> dict[str, Any]:
    """同步後：有細節的新訓練各寫一份報告（最新的那筆也更新 latest_session.md）；年度總結與標誌性紀錄在有新報告、不存在或超過一天時重寫。
    任何一步失敗只記 log，不讓同步失敗。"""
    out: dict[str, Any] = {"sessions": [], "summary": None, "milestones": None, "errors": []}
    ids = sorted({int(i) for i in new_ids}, key=lambda i: (store.get_activity(i).start_time if store.get_activity(i) and store.get_activity(i).start_time else datetime.min))
    for aid in ids:
        s = store.get_activity(aid)
        if not s or "activity" not in s.sources:      # list-only：細節補齊時（fill_details）再寫
            continue
        try:
            out["sessions"].append(write_session_report(store, aid, out_dir))
        except Exception as e:  # noqa: BLE001
            log.exception("寫訓練報告失敗 %s", aid)
            out["errors"].append(f"{aid}: {e}")
    if force_summary or out["sessions"] or summary_stale(out_dir):
        try:
            out["summary"] = write_year_report(store, out_dir)
        except Exception as e:  # noqa: BLE001
            log.exception("寫年度總結失敗")
            out["errors"].append(f"summary: {e}")
        try:
            out["milestones"] = write_milestones_report(store, out_dir)
        except Exception as e:  # noqa: BLE001
            log.exception("寫標誌性紀錄失敗")
            out["errors"].append(f"milestones: {e}")
    return out


def backfill(store: Store, days: int = 90, out_dir: Optional[Path] = None, limit: Optional[int] = None, force: bool = False) -> list[dict[str, Any]]:
    """替最近 N 天內有細節、還沒有報告檔的活動補寫報告（新到舊）；force=True 已有檔也重寫（報告格式更新後用）。"""
    d = _ensure_dir(out_dir)
    end = date.today()
    acts = [a for a in reversed(store.activities_between(end - timedelta(days=days), end)) if "activity" in a.sources]
    done = []
    for a in acts:
        if not force and (d / "sessions" / f"{session_filename(a)}.md").exists():
            continue
        done.append(write_session_report(store, a.activity_id, d))
        if limit and len(done) >= limit:
            break
    return done
