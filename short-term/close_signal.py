#!/usr/bin/env python3
"""Freeze a separate, heuristic next-session CSI300 close-direction signal."""

import argparse
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path

from market_data import ARCHIVE, SOURCES, TZ, archive_json, classify, digest, quote, sessions
from rolling_forecast import chat_capture_time, chat_paths, source_cards

METHOD = "open_window_weighted_sentiment_sign"
LEGACY_METHOD = "all_post_weighted_sentiment_sign"


def freeze(target: date, archive: Path, inputs: dict[str, Path], now: datetime) -> dict:
    now = now.astimezone(TZ)
    directory = archive / target.isoformat()
    output = directory / "close_signal.json"
    if output.exists():
        raise FileExistsError(f"Close-direction archive already exists: {output}")
    window_end = datetime.combine(target, time(9, 30), TZ)
    if now >= window_end:
        raise ValueError("Target session has already opened (09:30 Asia/Shanghai)")
    if not inputs or any(name not in SOURCES for name in inputs):
        raise ValueError("Specify at least one recognized source")
    calendar = sessions(target - timedelta(days=16), target)
    if target not in calendar:
        raise ValueError("Target is not a trading session")
    prior = [day for day in calendar if day < target]
    if not prior:
        raise ValueError("Previous session unavailable")
    previous_day = prior[-1]
    if previous_day > now.date() or (previous_day == now.date() and now.time() < time(15, 5)):
        raise ValueError("Previous completed session unavailable")
    window_start = datetime.combine(previous_day, time(9, 30), TZ)
    previous = quote(previous_day)
    if previous["date"] != previous_day.isoformat():
        raise ValueError("Previous quote date mismatch")
    reference_close = previous["close"]

    rows = {}
    for name in SOURCES:
        provided = inputs.get(name)
        if provided is None:
            rows[name] = {"status": "abstained", "direction": None,
                          "weighted_sentiment": None, "posts": [], "reviewable_posts": [], "total_count": 0,
                          "nonzero_count": 0, "artifacts_sha256": {}, "artifacts_mtime": {}}
            continue
        path = provided
        artifacts = [path, *(chat_paths(path) if name == "brucechat" else ())]
        checksums = {}
        mtimes = {}
        for item in artifacts:
            if not item.is_file():
                raise ValueError(f"Missing source artifact: {item}")
            saved = datetime.fromtimestamp(item.stat().st_mtime, TZ)
            if saved > now:
                raise ValueError(f"Source artifact modified after freeze instant: {item}")
            checksums[str(item.resolve())] = digest(item)
            mtimes[str(item.resolve())] = saved.isoformat()
        captured = chat_capture_time(path) if name == "brucechat" else None
        if captured is not None and captured > now:
            raise ValueError(f"Chat capture occurred after freeze instant: {path}")
        posts = []
        reviewable_posts = []
        total_count = 0
        for ident, post in source_cards(name, path).items():
            # An inferred minute cannot establish either boundary of this open interval.
            if not post.time_known:
                continue
            stamp = post.timestamp.replace(tzinfo=TZ) if post.timestamp.tzinfo is None else post.timestamp.astimezone(TZ)
            if not window_start < stamp < window_end or stamp > now:
                continue
            day = stamp.date()
            reviewable_posts.append({"id": ident, "timestamp": stamp.isoformat(),
                                     "date": day.isoformat(), "score": post.score, "scope": post.scope,
                                     "timescale": post.timescale, "time_known": True})
            total_count += 1
            if post.score == 0:
                continue
            posts.append({"id": ident, "timestamp": stamp.isoformat(),
                          "date": day.isoformat(), "score": post.score, "weight": 1.0,
                          "scope": post.scope, "timescale": post.timescale,
                          "time_known": True})
        denominator = sum(post["weight"] for post in posts)
        mean = sum(post["score"] * post["weight"] for post in posts) / denominator if denominator else None
        direction = "up" if mean is not None and mean > 0 else "down" if mean is not None and mean < 0 else None
        rows[name] = {"status": "predicted" if direction else "abstained", "direction": direction,
                      "weighted_sentiment": mean, "posts": posts, "reviewable_posts": reviewable_posts,
                      "total_count": total_count, "nonzero_count": len(posts), "artifacts_sha256": checksums,
                      "artifacts_mtime": mtimes}
    if not any(row["artifacts_sha256"] for row in rows.values()):
        raise ValueError("No source input available")
    result = {"schema": 1, "target": target.isoformat(), "frozen_at": now.isoformat(),
              "reference_close": reference_close, "method": METHOD,
              "window": {"start": window_start.isoformat(), "end": window_end.isoformat()},
              "sources": rows}
    archive_json(output, result)
    return result



def review(target: date, archive: Path, now: datetime) -> dict:
    now = now.astimezone(TZ)
    if now < datetime.combine(target, time(15, 5), TZ):
        raise ValueError("Review only after target session 15:05 Asia/Shanghai")
    path = archive / target.isoformat() / "close_signal.json"
    signal = json.loads(path.read_text(encoding="utf-8"))
    method = signal.get("method")
    cutoff = time(9, 30) if method == METHOD else time(9, 15) if method == LEGACY_METHOD else None
    if cutoff is None or signal["target"] != target.isoformat() or datetime.fromisoformat(signal["frozen_at"]) >= datetime.combine(target, cutoff, TZ):
        raise ValueError("Invalid close-direction freeze timing")
    legacy_hash = signal.get("nine_class_freeze_sha256")
    if legacy_hash is not None and digest(path.with_name("freeze.json")) != legacy_hash:
        raise ValueError("Nine-class freeze provenance changed")
    market = quote(target)
    if market["date"] != target.isoformat() or not math.isclose(market["pre_close"], signal["reference_close"], rel_tol=0, abs_tol=0.02):
        raise ValueError("Tushare target/previous close differs from frozen reference")
    delta = 100 * (market["close"] / signal["reference_close"] - 1)
    actual = classify(delta)
    result = {"schema": 1, "target": target.isoformat(), "reviewed_at": now.isoformat(),
              "close_signal_sha256": digest(path), "quote": market,
              "close_vs_previous_pct": delta, "actual_direction": actual,
              "sources": {name: {"status": row["status"], "direction": row["direction"],
                                 "hit": row["direction"] == actual if row["status"] == "predicted" else None}
                          for name, row in signal["sources"].items()}}
    archive_json(path.parent / "close_review.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "review"))
    parser.add_argument("target", type=date.fromisoformat)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    for name in SOURCES:
        parser.add_argument(f"--{name}", type=Path)
    args = parser.parse_args()
    now = datetime.now(TZ)
    result = (freeze(args.target, args.archive,
                     {name: getattr(args, name) for name in SOURCES if getattr(args, name) is not None}, now)
              if args.command == "freeze" else review(args.target, args.archive, now))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
