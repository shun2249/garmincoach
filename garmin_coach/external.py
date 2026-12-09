"""外部資料：Open-Meteo 空氣品質（免金鑰）。失敗時回傳 None，不影響同步。"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import requests

log = logging.getLogger(__name__)
AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"


def fetch_aqi(lat: float, lon: float, when: datetime, timeout: float = 10) -> Optional[dict[str, float]]:
    """回傳活動開始時刻最近一小時的 {"aqi_us": .., "pm25": ..}。"""
    day = when.date().isoformat()
    try:
        r = requests.get(
            AQ_URL,
            params={
                "latitude": lat, "longitude": lon,
                "hourly": "us_aqi,pm2_5",
                "start_date": day, "end_date": day,
                "timezone": "auto",
            },
            timeout=timeout,
        )
        r.raise_for_status()
        h = r.json().get("hourly") or {}
        times, aqi, pm = h.get("time") or [], h.get("us_aqi") or [], h.get("pm2_5") or []
        if not times:
            return None
        target = when.strftime("%Y-%m-%dT%H:00")
        idx = times.index(target) if target in times else min(range(len(times)), key=lambda i: abs(
            (datetime.fromisoformat(times[i]) - when).total_seconds()))
        out: dict[str, float] = {}
        if idx < len(aqi) and aqi[idx] is not None:
            out["aqi_us"] = aqi[idx]
        if idx < len(pm) and pm[idx] is not None:
            out["pm25"] = pm[idx]
        return out or None
    except Exception as e:  # noqa: BLE001
        log.warning("AQI 取得失敗: %s", e)
        return None
