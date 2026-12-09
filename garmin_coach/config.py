"""集中管理路徑與環境變數。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = Path(os.getenv("GARMIN_COACH_DATA", PROJECT_ROOT / "data")).expanduser()
RAW_DIR = DATA_DIR / "raw"
BRIEF_DIR = PROJECT_ROOT / "briefs"
# 資料庫可單獨指到別處：Colab 上 Google Drive 的 FUSE 掛載不適合 SQLite，資料庫放本機、跑完再複製回 Drive（colab/ 筆記本就是這樣做）
DB_PATH = Path(os.getenv("GARMIN_COACH_DB") or (DATA_DIR / "garmin_coach.db")).expanduser()

GARMIN_EMAIL = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD = os.getenv("GARMIN_PASSWORD")
GARMIN_IS_CN = os.getenv("GARMIN_IS_CN", "0") == "1"
TOKEN_DIR = Path(os.getenv("GARMINTOKENS", "~/.garminconnect")).expanduser()

WEATHER_UNITS = os.getenv("GARMIN_WEATHER_UNITS", "imperial").lower()
EXTERNAL_AQI = os.getenv("EXTERNAL_AQI", "1") == "1"

# 訓練報告（report.py）：給 ChatGPT 等 AI 讀的 Markdown。REPORT_DIR 建議指向 Dropbox / Google Drive 同步資料夾（Colab 直接指到掛載的 Drive）；預設專案內 briefs/
REPORT_DIR = Path(os.getenv("REPORT_DIR") or BRIEF_DIR).expanduser()
REPORT_AUTO = os.getenv("REPORT_AUTO", "1") == "1"                      # 同步到新訓練（有細節）就自動寫單次報告、年度總結隔天重寫
REPORT_CSV = os.getenv("REPORT_CSV", "1") == "1"                        # 單次報告另附完整逐秒 CSV；年度總結另附活動清單 CSV
REPORT_STEP_S = int(os.getenv("REPORT_STEP_S", "0"))                    # 報告內逐秒表的間距（秒）；0 = 依時長自動（≤30 分 15 秒、≤90 分 30 秒、其餘 60 秒）
REPORT_SUMMARY_DAYS = int(os.getenv("REPORT_SUMMARY_DAYS", "365"))      # 年度總結涵蓋天數
REPORT_LONG_HOURS = float(os.getenv("REPORT_LONG_HOURS", "2"))        # 標誌性紀錄：超過幾小時的訓練算「長時間」

# Garmin 對短時間大量請求很敏感，每次呼叫間隔秒數
API_PAUSE_SECONDS = float(os.getenv("GARMIN_API_PAUSE", "0.4"))


def ensure_dirs() -> None:
    for d in (DATA_DIR, RAW_DIR / "daily", RAW_DIR / "activities", RAW_DIR / "physio", BRIEF_DIR):
        d.mkdir(parents=True, exist_ok=True)
