#!/usr/bin/env python3
"""Freeze independently reviewed stance evidence without changing action archives."""
import argparse
import hashlib
import json
import os
import tempfile
from bs4 import BeautifulSoup
from datetime import date, datetime, time
from pathlib import Path

from market_data import TZ

from trade_action import instant, validate as validate_action

def source_quotes(source, expected_hash):
    if len(source["artifacts_sha256"]) != 1:
        raise ValueError("Expected one HTML artifact per independent source")
    path = Path(next(iter(source["artifacts_sha256"])))
    content = path.read_bytes()
    if digest(content) != expected_hash[str(path)]:
        raise ValueError("Source artifact changed since signal freeze")
    soup = BeautifulSoup(content, "html.parser")
    return {str(card["data-post-id"]): card.get_text(" ", strip=True)
            for card in soup.select("[data-post-id]")}


def compact(value):
    return "".join(value.split())


SOURCES = ("dgf", "duoyu")
RELATIONS = {"same_scope_support", "same_scope_oppose", "cross_horizon_opposite", "sector_opposite", "context"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(record, signal, action, signal_hash, action_hash, *, verify_quotes=False):
    target = signal["target"]
    if (record.get("schema") != 1 or record.get("target") != target or
            record.get("close_signal_sha256") != signal_hash or
            record.get("trade_action_sha256") != action_hash):
        raise ValueError("Stance archive binding mismatch")
    validate_action(action, signal, signal_hash)
    frozen = instant(record.get("frozen_at"), "stance freeze")
    if frozen < instant(action["frozen_at"], "action freeze") or frozen >= datetime.combine(date.fromisoformat(target), time(9, 30), TZ):
        raise ValueError("Stance freeze outside preopen interval")
    start = instant(signal["window"]["start"], "window start")
    end = instant(signal["window"]["end"], "window end")
    if signal.get("method") != "open_window_weighted_sentiment_sign" or end != datetime.combine(date.fromisoformat(target), time(9, 30), TZ):
        raise ValueError("Stance requires open-window snapshot")
    anchor = record.get("bruce_anchor")
    if not isinstance(anchor, dict) or anchor.get("source") not in ("brucegold", "brucechat") or anchor.get("direction") not in ("bullish", "bearish"):
        raise ValueError("Explicit Bruce directional anchor required")
    primary = action["primary"]["evidence"]
    if not any(row["source"] == anchor["source"] and str(row["id"]) == str(anchor.get("id")) and row["quote"] == anchor.get("quote") for row in primary):
        raise ValueError("Bruce anchor must match frozen direct quote")
    if anchor["direction"] != ("bearish" if action["primary"]["action"] == "sell" else "bullish"):
        raise ValueError("Bruce anchor direction mismatch")
    candidates = record.get("sources")
    if not isinstance(candidates, dict) or set(candidates) != set(SOURCES):
        raise ValueError("Both independent source reviews required")
    for name in SOURCES:
        source = signal["sources"][name]
        posts = source.get("reviewable_posts")
        if not isinstance(posts, list):
            raise ValueError("Missing frozen reviewable source posts")
        hashes, mtimes = source.get("artifacts_sha256"), source.get("artifacts_mtime")
        if not isinstance(hashes, dict) or not hashes or set(hashes) != set(mtimes or {}):
            raise ValueError("Missing source artifact provenance")
        latest = max(instant(value, "artifact save") for value in mtimes.values())
        if latest > frozen:
            raise ValueError("Source artifact unavailable at stance freeze")
        texts = source_quotes(source, hashes) if verify_quotes else None
        items = candidates[name]
        if not isinstance(items, list) or len(items) != len(posts):
            raise ValueError("Incomplete source review")
        by_id = {str(post["id"]): post for post in posts}
        if len(by_id) != len(posts) or {str(item.get("id")) for item in items if isinstance(item, dict)} != set(by_id):
            raise ValueError("Duplicate or missing source review ID")
        for item in items:
            post = by_id[str(item["id"])]
            published = instant(post["timestamp"], "publication")
            if (post.get("time_known") is not True or not start < published < end or published > frozen or
                    item.get("published_at") != post["timestamp"] or item.get("score") != post["score"] or
                    type(item.get("score")) is not int or item.get("source_scope") != post["scope"] or
                    item.get("source_timescale") != post["timescale"]):
                raise ValueError("Reviewed post differs from eligible frozen source")
            if (item.get("speaker") not in ("author", "quoted_other", "institution") or
                    item.get("relation") not in RELATIONS or not isinstance(item.get("reason"), str) or not item["reason"].strip() or
                    not isinstance(item.get("quote"), str) or not item["quote"].strip()):
                raise ValueError("Speaker, quotation and comparison rationale required")
            if item["relation"] != "context" and (item["speaker"] != "author" or item["score"] == 0):
                raise ValueError("Non-author or neutral post cannot count as directional evidence")
            if item["relation"] == "same_scope_support" or item["relation"] == "same_scope_oppose":
                if not post["scope"].startswith("大盘整体") or item.get("horizon") != "target_session":
                    raise ValueError("Strict resonance requires broad target-session view")
            if item["relation"] == "cross_horizon_opposite" and (not post["scope"].startswith("大盘整体") or item.get("horizon") != "longer_term"):
                raise ValueError("Cross-horizon evidence must be broad and longer-term")
            if item["relation"] == "sector_opposite" and (post["scope"].startswith("大盘整体") or item.get("horizon") not in ("target_session", "longer_term")):
                raise ValueError("Sector evidence cannot be broad resonance")
            if texts is not None and compact(item["quote"]) not in compact(texts.get(str(item["id"]), "")):
                raise ValueError("Reviewed quote absent from source post")
            expected_opposite = (item["score"] > 0) == (anchor["direction"] == "bearish")
            if item["relation"] != "context" and expected_opposite != (item["relation"] in ("same_scope_oppose", "cross_horizon_opposite", "sector_opposite")):
                raise ValueError("Relationship contradicts signed score and Bruce direction")
            if item["relation"] == "context" and item.get("horizon") not in ("target_session", "longer_term", "unclear"):
                raise ValueError("Context horizon missing")
    return record

def freeze(target, signal_path, action_path, reviewed_path, archive, now):
    now = now.astimezone(TZ)
    if signal_path.name != "close_signal.json" or action_path.name != "trade_action.json" or signal_path.parent != action_path.parent or signal_path.parent.name != target:
        raise ValueError("Frozen input paths must share target directory")
    signal_bytes, action_bytes = signal_path.read_bytes(), action_path.read_bytes()
    signal, action = json.loads(signal_bytes), json.loads(action_bytes)
    reviewed = json.loads(reviewed_path.read_bytes())
    record = {"schema": 1, "target": target, "frozen_at": now.isoformat(),
              "close_signal_sha256": digest(signal_bytes), "trade_action_sha256": digest(action_bytes),
              "bruce_anchor": reviewed["bruce_anchor"], "sources": reviewed["sources"]}
    validate(record, signal, action, digest(signal_bytes), digest(action_bytes), verify_quotes=True)
    output = archive / target / "stance_resonance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".stance_resonance.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze",))
    parser.add_argument("target")
    parser.add_argument("--close-signal", type=Path, required=True)
    parser.add_argument("--trade-action", type=Path, required=True)
    parser.add_argument("--reviewed", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(freeze(args.target, args.close_signal, args.trade_action, args.reviewed, args.archive, datetime.now(TZ)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
