"""Focused offline tests for independent close-direction freezing and settlement."""

import json
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import close_signal as close
from rolling_forecast import PostSignal

TZ = ZoneInfo("Asia/Shanghai")
TARGET = date(2026, 12, 8)
NOW = datetime(2026, 12, 7, 18, tzinfo=TZ)

def setup(tmp_path, monkeypatch, cards):
    directory = tmp_path / TARGET.isoformat()
    directory.mkdir(exist_ok=True)
    monkeypatch.setattr(close, "sessions", lambda start, end: [TARGET - timedelta(days=1), TARGET])
    monkeypatch.setattr(close, "quote", lambda day: {"date": day.isoformat(),
                         "pre_close": 4000 if day == TARGET else 3990,
                         "close": 4000 if day != TARGET else 4008, "open": 3999})
    paths = {}
    for name in cards:
        path = tmp_path / f"{name}.html"
        path.write_text(f"{name} original")
        os.utime(path, (NOW.timestamp() - 60, NOW.timestamp() - 60))
        paths[name] = path
    monkeypatch.setattr(close, "source_cards", lambda name, path: cards[name])
    return directory, paths


def post(day, score, scope="行业板块", scale="当日", hour=12, minute=0, known=True):
    return PostSignal(datetime(2026, 12, day, hour, minute), score, scope, scale, "evidence", known)


def test_four_sources_window_scope_and_no_signal(tmp_path, monkeypatch):
    cards = {"duoyu": {"recent": post(7, 1), "older": post(6, -1), "early": post(7, -2, hour=9)},
             "dgf": {"neutral": post(7, 0)},
             "brucegold": {"sector": post(7, -1)},
             "brucechat": {"unknown": post(7, -1, known=False)}}
    directory, paths = setup(tmp_path, monkeypatch, cards)
    raw, scoring = close.chat_paths(paths["brucechat"])
    raw.parent.mkdir()
    for path in (raw, scoring):
        path.write_text("sidecar")
        os.utime(path, (NOW.timestamp() - 60, NOW.timestamp() - 60))
    monkeypatch.setattr(close, "chat_capture_time", lambda path: NOW - timedelta(minutes=2))
    result = close.freeze(TARGET, tmp_path, paths, NOW)
    assert result["method"] == close.METHOD
    assert result["window"] == {"start": "2026-12-07T09:30:00+08:00", "end": "2026-12-08T09:30:00+08:00"}
    assert {key: row["direction"] for key, row in result["sources"].items()} == {
        "duoyu": "up", "dgf": None, "brucegold": "down", "brucechat": None}
    assert result["sources"]["duoyu"]["weighted_sentiment"] == 1
    assert result["sources"]["duoyu"]["total_count"] == 1
    assert result["sources"]["duoyu"]["nonzero_count"] == 1
    assert result["sources"]["duoyu"]["posts"][0]["weight"] == 1
    assert result["sources"]["dgf"]["total_count"] == 1
    assert result["sources"]["dgf"]["nonzero_count"] == 0
    assert [row["id"] for row in result["sources"]["dgf"]["reviewable_posts"]] == ["neutral"]
    assert result["sources"]["dgf"]["reviewable_posts"][0]["score"] == 0
    assert result["sources"]["brucechat"]["posts"] == []
    assert result["sources"]["brucechat"]["reviewable_posts"] == []
    assert result["sources"]["brucegold"]["posts"][0]["scope"] == "行业板块"
    assert "nine_class_freeze_sha256" not in result
    source = result["sources"]["duoyu"]
    path = str(paths["duoyu"].resolve())
    assert source["artifacts_mtime"][path] == datetime.fromtimestamp(paths["duoyu"].stat().st_mtime, TZ).isoformat()
    assert set(result["sources"]["brucechat"]["artifacts_mtime"]) == set(result["sources"]["brucechat"]["artifacts_sha256"])
    assert result["reference_close"] == 4000
    with pytest.raises(FileExistsError):
        close.freeze(TARGET, tmp_path, paths, NOW)
    assert not (directory / "freeze.json").exists()


def test_balanced_nonzero_posts_abstain_without_flat(tmp_path, monkeypatch):
    _, paths = setup(tmp_path, monkeypatch, {"duoyu": {"up": post(7, 1), "down": post(7, -1)}})
    row = close.freeze(TARGET, tmp_path, paths, NOW)["sources"]["duoyu"]
    assert row["weighted_sentiment"] == 0
    assert row["status"] == "abstained" and row["direction"] is None
    assert len(row["posts"]) == 2


def test_target_day_preopen_post_contributes_to_signal(tmp_path, monkeypatch):
    _, paths = setup(tmp_path, monkeypatch, {"brucegold": {"preopen": post(8, 1, hour=8)}})
    frozen = close.freeze(TARGET, tmp_path, paths, datetime(2026, 12, 8, 8, 30, tzinfo=TZ))
    row = frozen["sources"]["brucegold"]
    assert [post["id"] for post in row["reviewable_posts"]] == ["preopen"]
    assert [post["id"] for post in row["posts"]] == ["preopen"]
    assert row["direction"] == "up" and row["total_count"] == 1


def test_cutoff_provenance_and_after_open(tmp_path, monkeypatch):
    cards = {"duoyu": {"future": post(7, 1, hour=19), "today": post(7, -1)}}
    _, paths = setup(tmp_path, monkeypatch, cards)
    result = close.freeze(TARGET, tmp_path, paths, NOW)
    assert [p["id"] for p in result["sources"]["duoyu"]["posts"]] == ["today"]
    other = tmp_path / "other"
    other.mkdir()
    os.utime(paths["duoyu"], (NOW.timestamp() + 1, NOW.timestamp() + 1))
    with pytest.raises(ValueError, match="modified after"):
        close.freeze(TARGET, other, paths, NOW)
    with pytest.raises(ValueError, match="already opened"):
        close.freeze(TARGET, other, paths, NOW + timedelta(days=1))
    with pytest.raises(ValueError, match="recognized source"):
        close.freeze(TARGET, other, {}, NOW)


def test_chat_sidecars_and_capture_must_precede_freeze(tmp_path, monkeypatch):
    _, paths = setup(tmp_path, monkeypatch, {"brucechat": {"one": post(7, 1)}})
    raw, scoring = close.chat_paths(paths["brucechat"])
    raw.parent.mkdir()
    for item in (raw, scoring):
        item.write_text("captured")
        os.utime(item, (NOW.timestamp() - 1, NOW.timestamp() - 1))
    os.utime(scoring, (NOW.timestamp() + 1, NOW.timestamp() + 1))
    with pytest.raises(ValueError, match="modified after"):
        close.freeze(TARGET, tmp_path, paths, NOW)
    os.utime(scoring, (NOW.timestamp() - 1, NOW.timestamp() - 1))
    monkeypatch.setattr(close, "chat_capture_time", lambda path: NOW + timedelta(seconds=1))
    with pytest.raises(ValueError, match="capture occurred after"):
        close.freeze(TARGET, tmp_path, paths, NOW)
def test_open_window_boundaries_and_afternoon_freeze(tmp_path, monkeypatch):
    cards = {"duoyu": {"at_start": post(7, -2, hour=9, minute=30),
                       "after_start": post(7, 1, hour=9, minute=31),
                       "before_end": post(8, 1, hour=9, minute=29),
                       "at_end": post(8, -2, hour=9, minute=30),
                       "unknown": post(7, -2, known=False)}}
    _, paths = setup(tmp_path, monkeypatch, cards)
    os.utime(paths["duoyu"], (NOW.timestamp() - 60, NOW.timestamp() - 60))
    row = close.freeze(TARGET, tmp_path, paths, datetime(2026, 12, 8, 9, 29, tzinfo=TZ))["sources"]["duoyu"]
    assert [item["id"] for item in row["reviewable_posts"]] == ["after_start", "before_end"]
    assert row["weighted_sentiment"] == 1
    other = tmp_path / "other"
    with pytest.raises(ValueError, match="already opened"):
        close.freeze(TARGET, other, paths, datetime(2026, 12, 8, 9, 30, tzinfo=TZ))


def test_subtitle_second_precision_survives_open_window_freeze(tmp_path, monkeypatch):
    import rolling_forecast

    _, paths = setup(tmp_path, monkeypatch, {"brucegold": {}})
    path = paths["brucegold"]
    path.write_text(''.join(
        f'<article class="sub-card"><p class="meta">发布时间：{published} · '
        f'<a href="https://www.douyin.com/video/{identifier}">视频</a></p>'
        '<p class="market-stance" data-source="analysis"><strong>市场态度：+1</strong>'
        '｜大盘整体｜下一交易日 — 依据：原话</p></article>'
        for identifier, published in (("at_start", "2026-12-07T09:30:00+08:00"),
                                      ("after_start", "2026-12-07T09:30:01+08:00"),
                                      ("before_end", "2026-12-08T09:29:59+08:00"),
                                      ("at_end", "2026-12-08T09:30:00+08:00"))))
    now = datetime(2026, 12, 8, 9, 29, 59, 500000, tzinfo=TZ)
    os.utime(path, (now.timestamp(), now.timestamp()))
    monkeypatch.setattr(close, "source_cards", rolling_forecast.source_cards)
    row = close.freeze(TARGET, tmp_path, paths, now)["sources"]["brucegold"]
    assert [post["id"] for post in row["reviewable_posts"]] == ["after_start", "before_end"]
    assert [post["timestamp"] for post in row["posts"]] == [
        "2026-12-07T09:30:01+08:00", "2026-12-08T09:29:59+08:00"]


def test_weekend_window_uses_true_prior_session_and_equal_weights(tmp_path, monkeypatch):
    monday = date(2026, 12, 14)
    friday = date(2026, 12, 11)
    cards = {"duoyu": {"friday_morning": PostSignal(datetime(2026, 12, 11, 9), -2, "市场", "当日", "", True),
                       "friday_afternoon": PostSignal(datetime(2026, 12, 11, 16), 1, "市场", "当日", "", True),
                       "saturday": PostSignal(datetime(2026, 12, 12, 12), 1, "市场", "当日", "", True),
                       "sunday_zero": PostSignal(datetime(2026, 12, 13, 12), 0, "市场", "当日", "", True)}}
    _, paths = setup(tmp_path, monkeypatch, cards)
    monkeypatch.setattr(close, "sessions", lambda start, end: [friday, monday])
    now = datetime(2026, 12, 13, 18, tzinfo=TZ)
    row = close.freeze(monday, tmp_path, paths, now)
    assert row["window"]["start"] == "2026-12-11T09:30:00+08:00"
    assert row["window"]["end"] == "2026-12-14T09:30:00+08:00"
    assert [p["id"] for p in row["sources"]["duoyu"]["posts"]] == ["friday_afternoon", "saturday"]
    assert row["sources"]["duoyu"]["total_count"] == 3
    assert row["sources"]["duoyu"]["weighted_sentiment"] == 1


def test_same_day_previous_session_requires_completed_close(tmp_path, monkeypatch):
    _, paths = setup(tmp_path, monkeypatch, {"duoyu": {"one": post(7, 1)}})
    os.utime(paths["duoyu"], (datetime(2026, 12, 7, 15, tzinfo=TZ).timestamp(),) * 2)
    with pytest.raises(ValueError, match="Previous completed session"):
        close.freeze(TARGET, tmp_path, paths, datetime(2026, 12, 7, 14, tzinfo=TZ))
    assert close.freeze(TARGET, tmp_path, paths, datetime(2026, 12, 7, 15, 5, tzinfo=TZ))["reference_close"] == 4000

def test_missing_source_abstains_without_prior_forecast(tmp_path, monkeypatch):
    _, paths = setup(tmp_path, monkeypatch, {"duoyu": {"one": post(7, 1)}})
    rows = close.freeze(TARGET, tmp_path, paths, NOW)["sources"]
    assert rows["dgf"]["status"] == "abstained"
    assert rows["dgf"]["artifacts_sha256"] == {}
    assert rows["dgf"]["artifacts_mtime"] == {}
    assert rows["dgf"]["reviewable_posts"] == []


def test_review_is_independent_exclusive_and_checks_quote(tmp_path, monkeypatch):
    directory, paths = setup(tmp_path, monkeypatch, {"duoyu": {"one": post(7, 1)}})
    close.freeze(TARGET, tmp_path, paths, NOW)
    after = datetime(2026, 12, 8, 15, 5, tzinfo=TZ)
    with pytest.raises(ValueError, match="15:05"):
        close.review(TARGET, tmp_path, after - timedelta(minutes=1))
    monkeypatch.setattr(close, "quote", lambda day: {"date": day.isoformat(),
                         "pre_close": 4000, "close": 4008, "open": 3999})
    review = close.review(TARGET, tmp_path, after)
    assert review["actual_direction"] == "up"
    assert review["sources"]["duoyu"]["hit"] is True
    assert not (tmp_path / TARGET.isoformat() / "freeze.json").exists()
    assert review["close_signal_sha256"] == close.digest(tmp_path / TARGET.isoformat() / "close_signal.json")
    with pytest.raises(FileExistsError):
        close.review(TARGET, tmp_path, after)


def test_review_rejects_changed_legacy_binding_and_market_reference(tmp_path, monkeypatch):
    directory, paths = setup(tmp_path, monkeypatch, {"duoyu": {"one": post(7, 1)}})
    frozen = directory / "freeze.json"
    frozen.write_text("historical")
    signal = close.freeze(TARGET, tmp_path, paths, NOW)
    signal["nine_class_freeze_sha256"] = close.digest(frozen)
    (directory / "close_signal.json").write_text(json.dumps(signal))
    frozen.write_text("tampered")
    after = datetime(2026, 12, 8, 15, 5, tzinfo=TZ)
    with pytest.raises(ValueError, match="provenance changed"):
        close.review(TARGET, tmp_path, after)
    frozen.write_text("historical")
    monkeypatch.setattr(close, "quote", lambda day: {"date": day.isoformat(), "pre_close": 3900, "close": 4008})
    with pytest.raises(ValueError, match="previous close differs"):
        close.review(TARGET, tmp_path, after)
    assert not (directory / "close_review.json").exists()

def test_review_legacy_cutoff_preserves_historical_archive(tmp_path, monkeypatch):
    directory, paths = setup(tmp_path, monkeypatch, {"duoyu": {"one": post(7, 1)}})
    signal = close.freeze(TARGET, tmp_path, paths, NOW)
    signal["method"] = close.LEGACY_METHOD
    signal.pop("window")
    signal["frozen_at"] = "2026-12-08T09:14:59+08:00"
    (directory / "close_signal.json").write_text(json.dumps(signal))
    monkeypatch.setattr(close, "quote", lambda day: {"date": day.isoformat(), "pre_close": 4000, "close": 4008})
    assert close.review(TARGET, tmp_path, datetime(2026, 12, 8, 15, 5, tzinfo=TZ))["actual_direction"] == "up"
    (directory / "close_review.json").unlink()
    signal["frozen_at"] = "2026-12-08T09:15:00+08:00"
    (directory / "close_signal.json").write_text(json.dumps(signal))
    with pytest.raises(ValueError, match="freeze timing"):
        close.review(TARGET, tmp_path, datetime(2026, 12, 8, 15, 5, tzinfo=TZ))
