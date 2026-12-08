"""Shared calendar, CSI300 quote, and archive helpers for close-direction signals."""

import hashlib
import importlib.util
import json
import math
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib import request
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
ARCHIVE = Path("/Users/melo/doc-Dgf/short-term/_index_trend")
TOKEN_MODULE = Path("/Users/melo/src-skills/dailyTradeSum/me1o-tushare/scripts/fetch_daily_trade_sum.py")
CALENDAR_CACHE = Path(__file__).with_name("trade_cal_cache.json")
INDEX_CALENDAR_CACHE = ARCHIVE / "trade_cal_cache.json"
INDEX_QUOTE_CACHE = ARCHIVE / "quote_cache.json"
SOURCES = ("duoyu", "dgf", "brucegold", "brucechat")


def api(name: str, params: dict, fields: str) -> list[dict]:
    spec = importlib.util.spec_from_file_location("daily_trade_sum", TOKEN_MODULE)
    if spec is None or spec.loader is None:
        raise ValueError("Tushare token module unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    payload = {"api_name": name, "token": module.load_token(module.DEFAULT_ENV_FILE),
               "params": params, "fields": fields}
    req = request.Request(module.API_URL, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
    with request.urlopen(req, timeout=20) as response:
        result = json.load(response)
    if result.get("code") != 0:
        raise ValueError(f"Tushare {name}: {result.get('msg')}")
    data = result.get("data") or {}
    return [dict(zip(data["fields"], row)) for row in data.get("items", [])]


def atomic_cache_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as out:
            temporary = Path(out.name)
            json.dump(value, out, ensure_ascii=False, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sessions(start: date, end: date) -> list[date]:
    cache = {}
    for path in (CALENDAR_CACHE, INDEX_CALENDAR_CACHE):
        if path.is_file():
            cache.update(json.loads(path.read_text(encoding="utf-8")))
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    missing = [day for day in days if cache.get(day.isoformat()) not in ("0", "1")]
    if missing:
        rows = api("trade_cal", {"exchange": "SSE", "start_date": min(missing).strftime("%Y%m%d"),
                                 "end_date": max(missing).strftime("%Y%m%d")}, "cal_date,is_open")
        for row in rows:
            stamp = str(row["cal_date"])
            cache[f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"] = str(row["is_open"])
        if any(cache.get(day.isoformat()) not in ("0", "1") for day in missing):
            raise ValueError("Incomplete exchange calendar")
        atomic_cache_json(INDEX_CALENDAR_CACHE, cache)
    return [day for day in days if cache[day.isoformat()] == "1"]


def quote(day: date) -> dict:
    cache = json.loads(INDEX_QUOTE_CACHE.read_text(encoding="utf-8")) if INDEX_QUOTE_CACHE.is_file() else {}
    if day.isoformat() not in cache:
        rows = api("index_daily", {"ts_code": "000300.SH",
                                   "start_date": (day - timedelta(days=370)).strftime("%Y%m%d"),
                                   "end_date": day.strftime("%Y%m%d")},
                   "ts_code,trade_date,pre_close,open,close")
        for row in rows:
            if row.get("ts_code") != "000300.SH":
                raise ValueError("Unexpected index in Tushare daily quote")
            stamp = str(row["trade_date"])
            key = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
            values = {field: float(row[field]) for field in ("pre_close", "open", "close")}
            if not all(math.isfinite(value) and value > 0 for value in values.values()):
                raise ValueError("Invalid CSI300 daily quote")
            cache[key] = {"date": key, **values, "provider": "Tushare index_daily/000300.SH"}
        if day.isoformat() not in cache:
            raise ValueError(f"CSI300 Tushare daily index quote unavailable: {day}")
        atomic_cache_json(INDEX_QUOTE_CACHE, cache)
    return cache[day.isoformat()]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def classify(change: float) -> str:
    return "down" if change < -0.1 else "up" if change > 0.1 else "flat"


def archive_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    with path.open("xb") as out:
        out.write(content)
