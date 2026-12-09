"""命令列介面：python -m garmin_coach <command>"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from . import config
from .context import EVENT_KINDS, NOTE_CATEGORIES, Context
from .models import SessionFeedback, fmt_duration, fmt_pace
from .store import Store


def _date(s: str) -> date:
    return date.fromisoformat(s)


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _client():
    from .client import GarminClient
    c = GarminClient()
    c.login()
    return c


# ---------- commands ----------

def cmd_login(args: argparse.Namespace) -> None:
    c = _client()
    print(f"登入成功：{c.api.full_name} ({c.api.display_name})，單位制 {c.api.unit_system}")
    print(f"token 存放於 {config.TOKEN_DIR}")


def cmd_sync(args: argparse.Namespace) -> None:
    from . import sync as S
    c = _client()
    with Store() as store:
        end = args.to or date.today()
        start = args.frm or (end - timedelta(days=args.days - 1))
        args.days_given = "--days" in sys.argv
        new_ids: list[int] = []
        if args.what in ("check", "full"):                      # 排程用：輕量檢查 / 完整更新（Colab 或 cron 跑這兩個就夠）
            days = args.days if args.days_given else 3
            report = config.REPORT_AUTO and not args.no_report
            if args.what == "full":
                r = S.full_sync(c, store, days=days, report=report)
                print(f"full: 每日 {r['daily']} 天、活動 {r['activities']} 筆（新 {len(r['new'])} 筆）、指標 {r['history']} 筆")
            else:
                r = S.check_new(c, store, days=days, report=report)
                print("check: " + (f"新活動 {len(r['new'])} 筆 {r['new']}" if r["new"] else "沒有新活動"))
            for x in r["reports"]:
                print(f"報告: {x['md']}")
            if r["summary"]:
                print(f"年度總結: {r['summary']['md']}")
            if r["milestones"]:
                print(f"標誌性紀錄: {r['milestones']['md']}")
            print("資料庫統計:", store.counts())
            return
        if args.what in ("all", "daily"):
            n = S.sync_daily(c, store, start, end, force=args.force)
            print(f"daily: {n} 天已更新")
        if args.what in ("all", "activities"):
            n = S.sync_activities(c, store, start, end, with_details=not args.no_details, force=args.force,
                                  external=None if not args.no_external else False, list_only=args.list_only, collect=new_ids)
            print(f"activities: {n} 筆已更新")
        if args.what == "details":
            n = S.fill_details(c, store, min_km=args.min_km, days=args.days if args.days_given else None, limit=args.limit,
                               external=None if not args.no_external else False, collect=new_ids)
            print(f"details: {n} 筆補齊細節")
        if args.what == "tolerance" or (args.what in ("activities", "details") and new_ids and S.has_new_runs(store, new_ids)):
            n = S.sync_running_tolerance(c, store, days=max(args.days, 35) if args.what == "tolerance" else 35)
            print(f"tolerance: {n} 筆跑步耐受度")
        if args.what in ("all", "physio"):
            S.sync_physio(c, store, end)
            print("physio: 已更新")
        if args.what in ("all", "profile"):
            prof = S.sync_profile(c, store)
            print("profile: " + ", ".join(prof))
        if args.what in ("all", "history"):
            n = S.sync_history(c, store, days=max(args.days, 365))
            print(f"history: {n} 筆指標")
        if config.REPORT_AUTO and not args.no_report:
            from .report import after_sync
            r = after_sync(store, new_ids)
            for x in r["sessions"]:
                print(f"報告: {x['md']}")
            if r["summary"]:
                print(f"年度總結: {r['summary']['md']}")
            if r["milestones"]:
                print(f"標誌性紀錄: {r['milestones']['md']}")
        print("資料庫統計:", store.counts())


def cmd_reprocess(args: argparse.Namespace) -> None:
    from .sync import reprocess
    with Store() as store:
        print(reprocess(store))


def cmd_activities(args: argparse.Namespace) -> None:
    with Store() as store:
        for s in store.recent_activities(args.limit, args.sport):
            print(f"{s.activity_id}  {s.start_time:%Y-%m-%d %H:%M}  {s.sport:<16} {(s.distance_m or 0)/1000:6.2f}km "
                  f"{fmt_duration(s.duration_s):>8} {fmt_pace(s.avg_pace_s_per_km):>9}  HR {s.avg_hr or '-':>3}  "
                  f"load {s.training_load or '-'}  drift {s.pa_hr_decoupling_pct if s.pa_hr_decoupling_pct is not None else '-'}%  {s.name}")


def cmd_show(args: argparse.Namespace) -> None:
    with Store() as store:
        if args.kind == "day":
            rec = store.get_daily(_date(args.key))
            _print_json(rec.model_dump(mode="json") if rec else {"error": "no data"})
        elif args.kind == "activity":
            s = store.get_activity(int(args.key))
            _print_json(s.model_dump(mode="json") if s else {"error": "no data"})
        elif args.kind == "physio":
            p = store.latest_physio()
            _print_json(p.model_dump(mode="json") if p else {"error": "no data"})


def cmd_log(args: argparse.Namespace) -> None:
    with Store() as store:
        aid = int(args.activity_id) if args.activity_id != "latest" else store.latest_activity().activity_id
        fb = SessionFeedback(activity_id=aid, rpe=args.rpe, feeling=args.feeling, pain=args.pain,
                             sick=True if args.sick else None, notes=args.notes)
        store.upsert_feedback(fb)
        _print_json(store.get_feedback(aid).model_dump(mode="json"))


def cmd_report(args: argparse.Namespace) -> None:
    """給 ChatGPT 讀的 Markdown 報告（report.py）。預設寫到 REPORT_DIR（Dropbox 或 Google Drive 同步資料夾）。"""
    from . import report as R
    out = Path(args.out).expanduser() if getattr(args, "out", None) else None        # dir 子指令沒有這兩個參數
    with_csv = None if not getattr(args, "no_csv", False) else False
    with Store() as store:
        if args.report_cmd == "dir":
            print(out or config.REPORT_DIR)
            return
        if args.report_cmd in ("session", "all"):
            aid = None if args.report_cmd == "all" or args.activity_id in (None, "latest") else int(args.activity_id)
            r = R.write_session_report(store, aid, out, step_s=getattr(args, "step", None) or None, with_csv=with_csv)
            print(f"訓練報告: {r['md']}（{r['chars']:,} 字，逐秒 {r['samples']} 筆" + (f"，CSV {r['csv']}" if r["csv"] else "") + "）")
        if args.report_cmd in ("year", "all"):
            r = R.write_year_report(store, out, days=getattr(args, "days", None) or None, with_csv=with_csv)
            print(f"年度總結: {r['md']}（{r['start']}~{r['end']}，{r['activities']} 筆活動，{r['chars']:,} 字" + (f"，CSV {r['csv']}" if r["csv"] else "") + "）")
        if args.report_cmd in ("milestones", "all"):
            r = R.write_milestones_report(store, out, long_hours=getattr(args, "hours", None))
            print(f"標誌性紀錄: {r['md']}（超過 {r['hours']:g} 小時 {r['long']} 筆、Garmin PR {r['prs']} 筆、刷新紀錄 {r['events']} 次，{r['chars']:,} 字）")
        if args.report_cmd == "backfill":
            done = R.backfill(store, days=args.days, out_dir=out, limit=args.limit, force=args.force)
            for x in done:
                print(f"補寫: {x['md']}")
            print(f"共 {len(done)} 份")
        if args.report_cmd == "sessions":
            print("（舊名稱）請用 report backfill")


def cmd_context(args: argparse.Namespace) -> None:
    with Store() as store:
        ctx = Context(store)
        sub = args.ctx_cmd
        if sub == "show":
            _print_json(ctx.snapshot())
        elif sub == "set":
            try:
                value: Any = json.loads(args.value)
            except json.JSONDecodeError:
                value = args.value
            ctx.set_profile(args.key, value)
            _print_json(ctx.get_profile())
        elif sub == "unset":
            ctx.delete_profile(args.key)
        elif sub == "event":
            if args.event_cmd == "add":
                eid = ctx.add_event(args.kind, args.title, args.date, args.end, args.priority, args.notes)
                print(f"event #{eid} 已新增")
            elif args.event_cmd == "list":
                for e in ctx.list_events(active_only=not args.all):
                    print(f"#{e['id']:<3} [{e['kind']}] {e['title']}  {e['start_date'] or ''}~{e['end_date'] or ''}  "
                          f"{e['status']} {e['priority'] or ''}  {e['notes'] or ''}")
            elif args.event_cmd == "done":
                ctx.update_event(args.id, status="done")
            elif args.event_cmd == "update":
                ctx.update_event(args.id, title=args.title, start_date=args.date, end_date=args.end,
                                 priority=args.priority, notes=args.notes, status=args.status)
        elif sub == "note":
            if args.note_cmd == "add":
                nid = ctx.add_note(args.category, args.content, source="user", expires_at=args.expires)
                print(f"note #{nid} 已新增")
            elif args.note_cmd == "list":
                for n in ctx.list_notes(active_only=not args.all, category=args.category):
                    print(f"#{n['id']:<3} [{n['category']}] {n['created_at'][:10]} ({n['source']}) {n['content']}")
            elif args.note_cmd == "rm":
                ctx.deactivate_note(args.id)
        elif sub == "interest":
            if args.interest_cmd == "add":
                ctx.touch_interest(args.term, args.definition, args.notes)
            for i in ctx.list_interests():
                print(f"{i['term']:<20} x{i['count']:<3} 最近 {i['last_seen'][:10]}  {i['definition'] or ''}")


def cmd_stats(args: argparse.Namespace) -> None:
    with Store() as store:
        _print_json({"counts": store.counts(), "weekly_load": store.weekly_load(date.today(), args.weeks)})


# ---------- parser ----------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garmin_coach", description="Garmin 訓練資料同步與報告（給 ChatGPT 等 AI 讀）")
    p.add_argument("-v", "--verbose", action="store_true")
    sp = p.add_subparsers(dest="cmd", required=True)

    sp.add_parser("login", help="登入 Garmin 並快取 token").set_defaults(fn=cmd_login)

    s = sp.add_parser("sync", help="同步資料到本地 SQLite")
    s.add_argument("what", nargs="?", choices=["all", "daily", "activities", "physio", "profile", "history", "details", "tolerance", "check", "full"], default="all",
                   help="check = 輕量檢查有沒有新訓練（1 次呼叫，有新的才補細節、今昨恢復、耐受度並寫報告）；full = 完整更新（恢復 3 天、活動、體能、身體資料、一年指標，"
                        "並重寫年度總結與標誌性紀錄，約 35 次呼叫）；details = 替只有摘要的活動補抓分段/逐秒（配 --min-km / --days / --limit）；"
                        "tolerance = 只更新跑步耐受度（2 次呼叫，--days 往前幾天）")
    s.add_argument("--min-km", type=float, default=0, help="details：只補至少這麼長的活動")
    s.add_argument("--limit", type=int, default=None, help="details：最多補幾筆")
    s.add_argument("--days", type=int, default=14, help="往前幾天（預設 14）")
    s.add_argument("--from", dest="frm", type=_date, help="起始日 YYYY-MM-DD")
    s.add_argument("--to", type=_date, help="結束日 YYYY-MM-DD")
    s.add_argument("--force", action="store_true", help="已存在也重抓")
    s.add_argument("--no-details", action="store_true", help="不抓逐秒資料（較快，但沒有 HR drift）")
    s.add_argument("--no-external", action="store_true", help="不抓 Open-Meteo AQI")
    s.add_argument("--list-only", action="store_true", help="活動只存清單欄位，不抓細節（回補一年歷史用）")
    s.add_argument("--no-report", action="store_true", help="同步後不產生訓練報告（預設依 REPORT_AUTO）")
    s.set_defaults(fn=cmd_sync)

    sp.add_parser("reprocess", help="用本地原始 JSON 重新整理（不打 API）").set_defaults(fn=cmd_reprocess)

    a = sp.add_parser("activities", help="列出最近活動")
    a.add_argument("--limit", type=int, default=15)
    a.add_argument("--sport")
    a.set_defaults(fn=cmd_activities)

    sh = sp.add_parser("show", help="顯示單筆結構化資料")
    sh.add_argument("kind", choices=["day", "activity", "physio"])
    sh.add_argument("key", nargs="?", default="")
    sh.set_defaults(fn=cmd_show)

    lg = sp.add_parser("log", help="記錄主觀回饋（RPE / 體感 / 疼痛 / 生病）")
    lg.add_argument("activity_id", help="活動 ID 或 latest")
    lg.add_argument("--rpe", type=int)
    lg.add_argument("--feeling")
    lg.add_argument("--pain")
    lg.add_argument("--sick", action="store_true")
    lg.add_argument("--notes")
    lg.set_defaults(fn=cmd_log)

    rp = sp.add_parser("report", help="給 ChatGPT 讀的訓練報告（單次 / 年度總結 / 標誌性紀錄；Markdown + CSV），寫到 REPORT_DIR（Dropbox / Google Drive 同步資料夾）")
    rsp = rp.add_subparsers(dest="report_cmd", required=True)
    rs = rsp.add_parser("session", help="單次訓練完整報告（預設最近一次）")
    rs.add_argument("activity_id", nargs="?", default="latest"); rs.add_argument("--step", type=int, help="逐秒表間距（秒），預設依時長自動")
    ry = rsp.add_parser("year", help="過去一年訓練總結"); ry.add_argument("--days", type=int, help="涵蓋天數，預設 REPORT_SUMMARY_DAYS（365）")
    rm = rsp.add_parser("milestones", help="標誌性訓練紀錄：超過 N 小時的訓練、Garmin PR、各類別個人最佳前 5、破紀錄時間線（全部資料）")
    rm.add_argument("--hours", type=float, help="幾小時以上算長時間，預設 REPORT_LONG_HOURS（2）")
    rsp.add_parser("all", help="最近一次訓練報告 + 年度總結 + 標誌性紀錄")
    rb = rsp.add_parser("backfill", help="替最近 N 天內有細節、還沒有報告檔的活動補寫報告")
    rb.add_argument("--days", type=int, default=90); rb.add_argument("--limit", type=int)
    rb.add_argument("--force", action="store_true", help="已有檔也重寫（報告格式更新後用）")
    rsp.add_parser("dir", help="印出報告輸出目錄")
    for sub in (rs, ry, rm, rsp.choices["all"], rb):
        sub.add_argument("--out", help="輸出目錄，預設 REPORT_DIR")
        sub.add_argument("--no-csv", action="store_true", help="不附 CSV")
    rp.set_defaults(fn=cmd_report)

    c = sp.add_parser("context", help="個人情境：基本資料 / 事件 / 筆記 / 關注詞彙")
    csp = c.add_subparsers(dest="ctx_cmd", required=True)
    csp.add_parser("show")
    cs = csp.add_parser("set"); cs.add_argument("key"); cs.add_argument("value")
    cu = csp.add_parser("unset"); cu.add_argument("key")
    ce = csp.add_parser("event"); esp = ce.add_subparsers(dest="event_cmd", required=True)
    ea = esp.add_parser("add"); ea.add_argument("kind", choices=EVENT_KINDS); ea.add_argument("title")
    ea.add_argument("--date"); ea.add_argument("--end"); ea.add_argument("--priority"); ea.add_argument("--notes")
    el = esp.add_parser("list"); el.add_argument("--all", action="store_true")
    ed = esp.add_parser("done"); ed.add_argument("id", type=int)
    eu = esp.add_parser("update"); eu.add_argument("id", type=int); eu.add_argument("--title"); eu.add_argument("--date")
    eu.add_argument("--end"); eu.add_argument("--priority"); eu.add_argument("--notes"); eu.add_argument("--status")
    cn = csp.add_parser("note"); nsp = cn.add_subparsers(dest="note_cmd", required=True)
    na = nsp.add_parser("add"); na.add_argument("category", choices=NOTE_CATEGORIES); na.add_argument("content"); na.add_argument("--expires")
    nl = nsp.add_parser("list"); nl.add_argument("--all", action="store_true"); nl.add_argument("--category")
    nr = nsp.add_parser("rm"); nr.add_argument("id", type=int)
    ci = csp.add_parser("interest"); isp = ci.add_subparsers(dest="interest_cmd", required=True)
    ia = isp.add_parser("add"); ia.add_argument("term"); ia.add_argument("--definition"); ia.add_argument("--notes")
    isp.add_parser("list")
    c.set_defaults(fn=cmd_context)

    st = sp.add_parser("stats", help="資料庫統計與週負荷")
    st.add_argument("--weeks", type=int, default=6)
    st.set_defaults(fn=cmd_stats)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("garminconnect").setLevel(logging.ERROR if not args.verbose else logging.DEBUG)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        sys.exit(130)
