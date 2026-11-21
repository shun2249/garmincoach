"""集中管理路徑與環境變數。"""
from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = Path(os.getenv("GARMIN_COACH_DATA", PROJECT_ROOT / "data")).expanduser()
RAW_DIR = DATA_DIR / "raw"
BRIEF_DIR = PROJECT_ROOT / "briefs"
DB_PATH = DATA_DIR / "garmin_coach.db"

GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
GARMIN_IS_CN = os.getenv("GARMIN_IS_CN", "0") == "1"
TOKEN_DIR = Path(os.getenv("GARMINTOKENS", "~/.garminconnect")).expanduser()

WEATHER_UNITS = os.getenv("GARMIN_WEATHER_UNITS", "imperial").lower()
EXTERNAL_AQI = os.getenv("EXTERNAL_AQI", "1") == "1"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
OPENAI_REASONING = os.getenv("OPENAI_REASONING") or None
OPENAI_EXTRACT_MODEL = os.getenv("OPENAI_EXTRACT_MODEL") or None   # 結束萃取用的便宜模型，空白沿用主模型   # none / low / medium / high；空白用模型預設

# 分流：簡單問題用 OPENAI_MODEL，深入問題（課表/策略/傷痛/多因素）用 OPENAI_DEEP_MODEL；空白 = 不分流
OPENAI_DEEP_MODEL = os.getenv("OPENAI_DEEP_MODEL", "gpt-6.1-sol") or None
OPENAI_ROUTER = (os.getenv("OPENAI_ROUTER", "auto") or "auto").lower()   # auto / simple / deep

# 問答重用：深入題的回答會存起來；之後向量相似度 ≥ REUSE_SIMILARITY 的舊問題（初篩）再由便宜模型確認是同一個請求，
# 就不送深入模型，改由便宜模型拿舊回答對照最新資料更新。中文短句相似度偏低，0.5 是初篩門檻。0 = 關閉
REUSE_SIMILARITY = float(os.getenv("REUSE_SIMILARITY", "0"))   # 2026-10-20 決定先不用，預設關閉
REUSE_DAYS = int(os.getenv("REUSE_DAYS", "30"))

# 每日 OpenAI 費用上限（美元）：超過就拒絕再呼叫模型，防止失控。0 = 不限制
OPENAI_DAILY_BUDGET_USD = float(os.getenv("OPENAI_DAILY_BUDGET_USD", "2"))
# PubMed E-utilities 禮貌參數用的聯絡 email（可空白；不要用 Garmin 帳號）
PUBMED_EMAIL = os.getenv("PUBMED_EMAIL", "")
# 預建知識庫（kb download）的下載位置：GitHub Release 資產 knowledge.db.xz（旁邊有 .sha256）；也可以填本機檔案路徑
KB_PACK_URL = os.getenv("KB_PACK_URL", "https://github.com/shun2249/garmincoach/releases/download/kb-2026-10-28/knowledge.db.xz")
# 預設來源 404（Release 還沒建、資產被移除）時改抓的備援來源；空白 = 不備援
KB_PACK_FALLBACK_URL = os.getenv("KB_PACK_FALLBACK_URL", "https://www.dropbox.com/scl/fi/1oltqeszy39whzupgu1fo/knowledge.db.xz?rlkey=p6rplqua9nc16nzr171co63ir&dl=1")
# 預設發布包的 sha256（釘在程式裡，網址旁邊沒有 .sha256 檔也能驗；備援來源也用這個）；自己換網址時可改或留空（留空就只看網址旁的 .sha256）
KB_PACK_SHA256 = os.getenv("KB_PACK_SHA256", "0eb3b01dec0a6428ac9486f504f1775af035d4099df4c2b4e95dd85c37b94491").strip().lower()

# 網路搜尋（OpenAI Responses API 內建 web_search）：費用高，只在本地資料（Garmin + 論文知識庫）拿不到時放行，結果完整記錄並快取
WEB_SEARCH_ENABLED = os.getenv("WEB_SEARCH_ENABLED", "1") == "1"
WEB_SEARCH_MODEL = os.getenv("WEB_SEARCH_MODEL") or OPENAI_MODEL          # 執行搜尋並整理結果的子模型（便宜的就好）
WEB_SEARCH_CONTEXT = (os.getenv("WEB_SEARCH_CONTEXT", "medium") or "medium").lower()   # low / medium / high：搜尋內容佔多少 context
WEB_SEARCH_MAX_CALLS = int(os.getenv("WEB_SEARCH_MAX_CALLS", "3"))        # 一次查詢內最多幾次 web_search 呼叫
WEB_SEARCH_DAILY_MAX = int(os.getenv("WEB_SEARCH_DAILY_MAX", "5"))        # 每天最多放行幾次（快取命中不算）
WEB_SEARCH_PER_CONVERSATION = int(os.getenv("WEB_SEARCH_PER_CONVERSATION", "3"))   # 同一段對話最多放行幾次（防止模型拆成一堆小查詢）
WEB_SEARCH_CALL_USD = float(os.getenv("WEB_SEARCH_CALL_USD", "0.01"))     # 每次 web_search 呼叫的工具費（USD），token 另計
WEB_CACHE_DAYS = int(os.getenv("WEB_CACHE_DAYS", "90"))                   # 快取有效天數
WEB_CACHE_DAYS_NOTFOUND = int(os.getenv("WEB_CACHE_DAYS_NOTFOUND", "14"))  # 結果是「未找到」的快取只保留這麼久（之後可能已公布）
WEB_CACHE_SIMILARITY = float(os.getenv("WEB_CACHE_SIMILARITY", "0.85"))   # 查詢向量相似度 ≥ 此值直接命中快取
WEB_CACHE_MAYBE = float(os.getenv("WEB_CACHE_MAYBE", "0.70"))             # 介於 MAYBE~SIMILARITY：由便宜模型確認是不是同一件事
WEB_SEARCH_COUNTRY = os.getenv("WEB_SEARCH_COUNTRY", "TW")                  # 搜尋結果偏向哪個國家（ISO 3166-1 兩碼）
WEB_SEARCH_TIMEZONE = os.getenv("WEB_SEARCH_TIMEZONE", "Asia/Taipei")       # 搜尋時的時區（IANA）
WEB_KB_FLOOR = float(os.getenv("WEB_KB_FLOOR", "0.45"))                   # 查詢與知識庫最高相似度低於此 → 知識庫顯然沒有，直接放行；以上 → 便宜模型判斷知識庫能否回答

# Telegram 介面（python -m garmin_coach telegram）
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or None
_tg_users = [x.strip().lstrip("@") for x in os.getenv("TELEGRAM_ALLOWED_USERS", "").replace(";", ",").split(",") if x.strip()]
TELEGRAM_ALLOWED_USERS = {int(x) for x in _tg_users if x.isdigit()}                 # 數字 user id（最可靠）
TELEGRAM_ALLOWED_USERNAMES = {x.lower() for x in _tg_users if not x.isdigit()}      # 或 @username（可改名，較不嚴格）
TELEGRAM_IDLE_MINUTES = int(os.getenv("TELEGRAM_IDLE_MINUTES", "30"))

# 訓練報告（report.py）：給 ChatGPT 等 AI 讀的 Markdown。REPORT_DIR 建議指向 Dropbox 同步資料夾；預設專案內 briefs/
REPORT_DIR = Path(os.getenv("REPORT_DIR") or BRIEF_DIR).expanduser()
REPORT_AUTO = os.getenv("REPORT_AUTO", "1") == "1"                      # 同步到新訓練（有細節）就自動寫單次報告、年度總結隔天重寫
REPORT_CSV = os.getenv("REPORT_CSV", "1") == "1"                        # 單次報告另附完整逐秒 CSV；年度總結另附活動清單 CSV
REPORT_STEP_S = int(os.getenv("REPORT_STEP_S", "0"))                    # 報告內逐秒表的間距（秒）；0 = 依時長自動（≤30 分 15 秒、≤90 分 30 秒、其餘 60 秒）
REPORT_SUMMARY_DAYS = int(os.getenv("REPORT_SUMMARY_DAYS", "365"))      # 年度總結涵蓋天數
REPORT_LONG_HOURS = float(os.getenv("REPORT_LONG_HOURS", "2"))        # 標誌性紀錄：超過幾小時的訓練算「長時間」
# Telegram bot 定時檢查 Garmin（分鐘；0 = 關閉）：抓最近 3 天活動清單（1 次呼叫），有新訓練才補細節、重抓今昨每日資料、寫報告，並把 Markdown 傳給白名單裡的數字 id
AUTO_SYNC_MINUTES = int(os.getenv("AUTO_SYNC_MINUTES", "60"))
# 每天固定一次的完整更新（HH:MM，依 WEB_SEARCH_TIMEZONE 的時區；空白 = 關閉）：每日恢復 3 天、活動、體能快照、身體資料、一年指標歷史，並重寫年度總結與標誌性紀錄
_daily_at = os.getenv("DAILY_SYNC_AT", "08:00").strip()
DAILY_SYNC_AT = (int(_daily_at.split(":")[0]), int(_daily_at.split(":")[1])) if re.fullmatch(r"\d{1,2}:\d{2}", _daily_at) and int(_daily_at.split(":")[0]) < 24 and int(_daily_at.split(":")[1]) < 60 else None
REPORT_TELEGRAM = os.getenv("REPORT_TELEGRAM", "1") == "1"              # 自動同步到新訓練時把報告檔傳到 Telegram

# Garmin 對短時間大量請求很敏感，每次呼叫間隔秒數
API_PAUSE_SECONDS = float(os.getenv("GARMIN_API_PAUSE", "0.4"))


def ensure_dirs() -> None:
    for d in (DATA_DIR, RAW_DIR / "daily", RAW_DIR / "activities", RAW_DIR / "physio", BRIEF_DIR):
        d.mkdir(parents=True, exist_ok=True)
