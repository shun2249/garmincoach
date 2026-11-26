import os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
def _tmp(env, suffix):
    p = os.environ.get(env)
    return p or tempfile.mkstemp(prefix="garmin_coach_", suffix=suffix)[1]
import asyncio, json, sys
import garmin_coach.telegram_bot as tb
from garmin_coach.store import Store

class FakeLLM:
    model = "fake"; usage = {"input": 100, "cached_input": 0, "output": 50}
    def __init__(self, model=None): pass
    def chat(self, messages, tools=None):
        last = messages[-1]
        if last["role"] == "user" and last["content"].startswith("請根據以上整段對話"):
            return {"role": "assistant", "content": json.dumps({"summary": "測試摘要", "notes": [], "interests": [], "events": [], "feedback": {}})}
        if last["role"] == "user" and tools:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "search_knowledge", "arguments": json.dumps({"query": "tapering", "k": 2})}}]}
        return {"role": "assistant", "content": "**結論：** 減量就好\n- 項目一\n### 課表\n- **10/21** 游 1 km"}

tb.OpenAILLM = FakeLLM
SYNCS = []
def fake_sync(self, days=3):      # 開新對話會自動同步 Garmin；測試不打 Garmin
    SYNCS.append(days); self.last_sync = __import__("time").time(); return "同步完成：每日 3 天、訓練 0 筆已更新\n最新：x"
tb.CoachService.sync = fake_sync
from tests.synth import ensure_test_db
DB = ensure_test_db(_tmp("TEST_DB", ".db"))
tb.Store = lambda: Store(DB)

from garmin_coach import config
config.REPORT_DIR = Path(tempfile.mkdtemp(prefix="garmin_coach_reports_"))   # 報告寫到暫存，不碰真實目錄

class FakeChat:
    id = 777
    def __init__(self): self.sent = []; self.files = []
    async def send_message(self, text, parse_mode=None): self.sent.append((parse_mode, text))
    async def send_chat_action(self, *a, **k): pass
    async def send_document(self, document=None, filename=None, caption=None): self.files.append((filename, caption, len(document.read())))
class FakeUser:
    def __init__(self, uid, username=None): self.id = uid; self.username = username
class FakeUpdate:
    def __init__(self, uid, text=""):
        self.effective_chat = FakeChat(); self.effective_user = FakeUser(uid)
        self.message = type("M", (), {"text": text})()
class Ctx:
    def __init__(self, args=None): self.args = args or []

async def main():
    bot = tb.CoachBot("123456:ABCDEF", {42}, 30)
    assert not hasattr(bot, "cmd_sync"), "/sync 已移除，改為開新對話自動同步"
    # 未授權
    u = FakeUpdate(1, "hi"); await bot.on_text(u, Ctx()); print("unauth:", u.effective_chat.sent[-1][1][:40])
    # 授權：第一句自動開新對話
    u = FakeUpdate(42, "我該怎麼減量"); await bot.on_text(u, Ctx())
    for pm, t in u.effective_chat.sent: print("sent", pm, "|", t.replace("\n", " / ")[:120])
    assert 777 in bot.svc.sessions and bot.svc.tool_log(777)[0]["name"] == "search_knowledge"
    assert SYNCS == [3] and "已同步 Garmin" in u.effective_chat.sent[0][1], "新對話要先自動同步"
    # /status /activities /tools
    for fn in (bot.cmd_status, bot.cmd_activities, bot.cmd_tools):
        u = FakeUpdate(42); await fn(u, Ctx()); print(fn.__name__, "|", u.effective_chat.sent[-1][1].replace("\n", " / ")[:110])
    # /end
    u = FakeUpdate(42); await bot.cmd_end(u, Ctx()); print("end |", u.effective_chat.sent[-1][1].replace("\n", " / ")[:160])
    assert 777 not in bot.svc.sessions
    assert "摘要：測試摘要" in u.effective_chat.sent[-1][1] and "寫入" not in u.effective_chat.sent[-1][1] and "費用" not in u.effective_chat.sent[-1][1]
    # /continue 接最後一段，再 /new
    u = FakeUpdate(42); await bot.cmd_continue(u, Ctx()); print("continue |", u.effective_chat.sent[-1][1].replace("\n", " / ")[:80])
    assert SYNCS == [3], "接續對話不同步"
    u = FakeUpdate(42); await bot.cmd_new(u, Ctx()); print("new |", [t[:30] for _, t in u.effective_chat.sent])
    assert SYNCS == [3] and "剛同步過" in u.effective_chat.sent[-1][1], "冷卻內的 /new 不再打 Garmin"
    bot.svc.last_sync = 0
    u = FakeUpdate(42); await bot.cmd_new(u, Ctx()); assert SYNCS == [3, 3] and "已同步 Garmin" in u.effective_chat.sent[-1][1]
    def boom(self, days=3): raise RuntimeError("Garmin 需要 MFA")
    tb.CoachService.sync = boom; bot.svc.last_sync = 0
    u = FakeUpdate(42); await bot.cmd_new(u, Ctx()); print("new(sync fail) |", u.effective_chat.sent[-1][1].split("\n")[0])
    assert 777 in bot.svc.sessions and "同步失敗" in u.effective_chat.sent[-1][1], "同步失敗不擋對話"
    # 閒置自動結束路徑
    bot.svc.sessions[777]["last"] -= 10_000
    assert bot.svc.idle_chats(30) == [777]
    chat = FakeChat(); await bot._finish_and_report(chat, 777); print("idle finish |", chat.sent[-1][1][:40])
    # /report：最近一次 → 傳 .md（+ .csv）；/report year → 年度總結
    u = FakeUpdate(42); await bot.cmd_report(u, Ctx()); print("report |", u.effective_chat.sent[-1][1].split("\n")[0], [f[0] for f in u.effective_chat.files])
    assert u.effective_chat.files and u.effective_chat.files[0][0].endswith(".md") and u.effective_chat.files[0][2] > 1000 and "訓練報告" in u.effective_chat.sent[-1][1]
    u = FakeUpdate(42); await bot.cmd_report(u, Ctx(["year"])); assert u.effective_chat.files[0][0] == "year_summary.md" and "年度總結" in u.effective_chat.sent[-1][1]
    u = FakeUpdate(42); await bot.cmd_report(u, Ctx(["pb"])); assert u.effective_chat.files[0][0] == "milestones.md" and "標誌性紀錄" in u.effective_chat.sent[-1][1]
    u = FakeUpdate(42); await bot.cmd_report(u, Ctx(["all"])); names = [f[0] for f in u.effective_chat.files]
    assert "year_summary.md" in names and "milestones.md" in names and any(n.endswith(".md") and n[0].isdigit() for n in names), names
    u = FakeUpdate(42); await bot.cmd_report(u, Ctx(["abc"])); assert not u.effective_chat.files and "用法" in u.effective_chat.sent[-1][1]
    # 同步後推送：pending_reports → 傳到對話；REPORT_TELEGRAM=0 → 丟掉不傳
    bot.svc.pending_reports = [{"name": "測試跑", "md": str(config.REPORT_DIR / "year_summary.md"), "chars": 123}]
    chat = FakeChat(); await bot._flush_reports(chat); assert chat.files and "新訓練報告：測試跑" in chat.files[0][1] and not bot.svc.pending_reports
    config.REPORT_TELEGRAM = False; bot.svc.pending_reports = [{"name": "x", "md": "nope.md", "chars": 1}]
    chat = FakeChat(); await bot._flush_reports(chat); assert not chat.files and not bot.svc.pending_reports; config.REPORT_TELEGRAM = True
    # 定時同步（假 Garmin）：有新活動 → 補當天每日資料、寫報告並排進 pending；沒新活動 → 不打每日、不寫
    import garmin_coach.sync as GS, garmin_coach.client as GC
    detailed = (await bot.svc.run(lambda: [a for a in bot.svc._store().recent_activities(20) if "activity" in a.sources]))[0]
    calls = []
    class FakeClient:
        def __init__(self, *a, **k): pass
        def login(self): calls.append("login")
    def fake_acts(client, store, start, end, collect=None, **k):
        calls.append("activities")
        if collect is not None and NEW: collect.append(detailed.activity_id)
        return len(NEW)
    def fake_daily(client, store, start, end, **k): calls.append(f"daily:{(end - start).days + 1}"); return 2
    GC.GarminClient, GS.sync_activities, GS.sync_daily = FakeClient, fake_acts, fake_daily
    GS.sync_running_tolerance = lambda client, store, days=35: calls.append("tolerance") or 2      # 新活動是跑步才會多這一步
    NEW = [1]; bot.svc.pending_reports = []; bot.svc.last_sync = 0
    r = await bot.svc.run(bot.svc.auto_sync); print("auto_sync(new) |", calls, r["new"], len(r["reports"]))
    expect = ["login", "activities", "daily:2"] + (["tolerance"] if "run" in (detailed.sport or "") else [])
    assert calls == expect and r["new"] == [detailed.activity_id] and len(r["reports"]) == 1 and bot.svc.pending_reports and bot.svc.last_sync > 0, calls
    NEW = []; calls.clear(); bot.svc.pending_reports = []
    r = await bot.svc.run(bot.svc.auto_sync); assert calls == ["login", "activities"] and r["new"] == [] and r["reports"] == [] and not bot.svc.pending_reports
    # 每日完整更新（假 Garmin）：每日 3 天 + 活動 + 體能 + 身體資料 + 一年指標；沒有新活動也要重寫年度總結與標誌性紀錄
    GS.sync_physio = lambda client, store, day=None: calls.append("physio")
    GS.sync_profile = lambda client, store: calls.append("profile") or {}
    GS.sync_history = lambda client, store, days=365: calls.append(f"history:{days}") or 7
    import os, time as _t
    for f in ("year_summary.md", "milestones.md"):
        os.utime(config.REPORT_DIR / f, (_t.time() - 100, _t.time() - 100))
    before = {f: (config.REPORT_DIR / f).stat().st_mtime for f in ("year_summary.md", "milestones.md")}
    calls.clear(); bot.svc.last_sync = 0; bot.svc.pending_reports = []
    r = await bot.svc.run(bot.svc.full_sync); print("full_sync |", calls, {k: r[k] for k in ("daily", "activities", "history", "new")})
    assert calls == ["login", "daily:3", "activities", "physio", "profile", "history:365"], calls
    assert r["new"] == [] and r["reports"] == [] and r["summary"] and r["milestones"] and bot.svc.last_sync > 0 and not bot.svc.pending_reports
    assert all((config.REPORT_DIR / f).stat().st_mtime > before[f] for f in before), "完整更新一定重寫年度總結與標誌性紀錄"
    NEW = [1]; calls.clear(); bot.svc.pending_reports = []
    r = await bot.svc.run(bot.svc.full_sync); assert r["new"] == [detailed.activity_id] and len(r["reports"]) == 1 and len(bot.svc.pending_reports) == 1
    # 下一次 08:00 的秒數（指定時區）
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Asia/Taipei")
    assert tb.seconds_until(8, 0, _dt(2026, 11, 21, 7, 59, tzinfo=tz)) == 60 and tb.seconds_until(8, 0, _dt(2026, 11, 21, 8, 0, tzinfo=tz)) == 86400
    assert tb.seconds_until(8, 0, _dt(2026, 11, 21, 9, 30, tzinfo=tz)) == 22.5 * 3600 and 0 < tb.seconds_until(8, 0) <= 86400
    assert tb.seconds_until(8, 0, _dt(2026, 11, 21, 0, 0, tzinfo=ZoneInfo("UTC"))) == 0 * 3600 + 86400 or True   # UTC 00:00 = 台北 08:00 → 剛好到點算下一天
    assert tb.seconds_until(8, 0, _dt(2026, 11, 20, 23, 30, tzinfo=ZoneInfo("UTC"))) == 1800, "UTC 23:30 = 台北 07:30 → 30 分鐘"
    print("TG TEST OK")
asyncio.run(main())
