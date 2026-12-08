#!/usr/bin/env python3
"""Freeze human-reviewed explicit or policy-derived next-session market actions."""
import argparse
import hashlib
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from market_data import TZ, ARCHIVE, archive_json, sessions


def instant(value, label):
    if not isinstance(value, str):
        raise ValueError(f"Missing timestamp: {label}")
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() != TZ.utcoffset(stamp):
        raise ValueError(f"Invalid Shanghai timestamp: {label}")
    return stamp.astimezone(TZ)


def validate(record, signal, signal_hash):
    """Validate frozen claims against the exact immutable signal snapshot."""
    target = signal["target"]
    policy_mode = record.get("schema") == 2 and record.get("policy") == "no_explicit_buy_is_sell_v1"
    if (record.get("schema") not in (1, 2) or (record.get("schema") == 2 and not policy_mode) or
            (record.get("schema") == 1 and "policy" in record) or record.get("target") != target or
            record.get("close_signal_sha256") != signal_hash):
        raise ValueError("Trade-action target or close-signal binding mismatch")
    method = signal.get("method")
    if signal.get("schema") != 1 or method not in ("all_post_weighted_sentiment_sign", "open_window_weighted_sentiment_sign"):
        raise ValueError("Invalid close-signal source archive")
    cutoff = datetime.combine(date.fromisoformat(target), time(9, 30 if method == "open_window_weighted_sentiment_sign" else 15), TZ)
    frozen = instant(record.get("frozen_at"), "freeze")
    if instant(signal.get("frozen_at"), "close-signal freeze") > frozen:
        raise ValueError("Trade action predates close-signal source freeze")
    if frozen >= cutoff:
        raise ValueError("Trade action frozen after target opening")
    calendar = record.get("calendar")
    if (not isinstance(calendar, dict) or calendar.get("provider") != "SSE trade_cal" or
            calendar.get("target") != target or not isinstance(calendar.get("previous_session"), str)):
        raise ValueError("Missing frozen exchange calendar proof")
    previous = date.fromisoformat(calendar["previous_session"])
    days = calendar.get("sessions")
    if (not isinstance(days, list) or len(days) < 2 or days[-2:] != [previous.isoformat(), target] or
            any(not isinstance(day, str) for day in days) or
            days != sorted(set(days)) or
            not previous < date.fromisoformat(target) or
            (date.fromisoformat(target) - previous).days > 14):
        raise ValueError("Invalid frozen previous trading session")
    if method == "open_window_weighted_sentiment_sign":
        start = datetime.combine(previous, time(9, 30), TZ)
        if (signal.get("window") != {"start": start.isoformat(), "end": cutoff.isoformat()} or
                record.get("window") != signal["window"]):
            raise ValueError("Trade-action window differs from close-signal exchange calendar")
    if policy_mode and method != "open_window_weighted_sentiment_sign":
        raise ValueError("Policy requires open-window snapshot")
    primary = record.get("primary")
    if not isinstance(primary, dict) or primary.get("action") not in ("buy", "sell", "abstain"):
        raise ValueError("Invalid primary action")
    if not isinstance(primary.get("reason"), str) or not primary["reason"].strip():
        raise ValueError("Primary reasoning required")
    comparisons = record.get("comparisons")
    if not isinstance(comparisons, dict) or set(comparisons) != {"dgf", "duoyu"}:
        raise ValueError("Both independent comparisons required")
    sources = signal.get("sources", {})
    seen = set()
    if policy_mode:
        if primary.get("action") != "sell":
            raise ValueError("No-buy policy requires a sell action")
        reviewed = record.get("reviewed_bruce")
        if not isinstance(reviewed, list):
            raise ValueError("Complete Bruce source review required")
        eligible = set()
        for channel in ("brucegold", "brucechat"):
            source = sources.get(channel)
            if (not isinstance(source, dict) or source.get("status") == "missing" or
                    not isinstance(source.get("reviewable_posts", source.get("posts")), list)):
                raise ValueError("Missing Bruce source channel")
            hashes = source.get("artifacts_sha256")
            mtimes = source.get("artifacts_mtime")
            if (not isinstance(hashes, dict) or not hashes or not isinstance(mtimes, dict) or
                    set(hashes) != set(mtimes) or any(not isinstance(v, str) or not v for v in hashes.values()) or
                    any(instant(v, "Bruce artifact save") > frozen for v in mtimes.values())):
                raise ValueError("Bruce source hashes or availability missing")
            for post in source.get("reviewable_posts", source.get("posts")):
                if post.get("time_known") is not True:
                    continue
                published = instant(post.get("timestamp"), "Bruce post publication")
                if start < published < cutoff and published <= frozen:
                    eligible.add((channel, str(post["id"])))
        reviewed_ids = set()
        for item in reviewed:
            if (not isinstance(item, dict) or item.get("source") not in ("brucegold", "brucechat") or
                    item.get("reviewed") is not True or item.get("view") not in ("buy", "bearish", "neutral")):
                raise ValueError("Invalid Bruce review entry")
            key = (item["source"], str(item.get("id")))
            if key in reviewed_ids or key not in eligible:
                raise ValueError("Unmatched or duplicate Bruce review ID")
            if item["view"] == "buy":
                raise ValueError("Explicit buy disallows no-buy policy")
            reviewed_ids.add(key)
        if reviewed_ids != eligible:
            raise ValueError("Unreviewed Bruce source ID")
        reviewed_views = {(item["source"], str(item["id"])): item["view"] for item in reviewed}

    def evidence(item, allowed):
        if not isinstance(item, dict) or item.get("source") not in allowed:
            raise ValueError("Evidence source mismatch")
        source = item["source"]
        post_id = item.get("id")
        posts = sources.get(source, {}).get("reviewable_posts", sources.get(source, {}).get("posts", []))
        matching = [post for post in posts if str(post.get("id")) == str(post_id) and post_id is not None]
        if len(matching) != 1 or (source, str(post_id)) in seen:
            raise ValueError("Missing or reused frozen source post ID")
        seen.add((source, str(post_id)))
        post = matching[0]
        if post.get("time_known") is not True:
            raise ValueError("Unknown publication minute in frozen source")
        published = instant(post.get("timestamp"), "post publication")
        if method == "open_window_weighted_sentiment_sign":
            if not start < published < cutoff or published > frozen:
                raise ValueError("Post outside target open window or published after freeze")
        elif not previous <= published.date() <= cutoff.date() or published > frozen:
            raise ValueError("Post next-session horizon does not target archive or published after freeze")
        if item.get("quote_verified") is not True or not isinstance(item.get("quote"), str) or not item["quote"].strip():
            raise ValueError("Human-verified original quotation required")
        horizon = "目标交易日" if published.date() == cutoff.date() else "下一交易日"
        if item.get("speaker_owned") is not True or item.get("scope") != "大盘整体" or item.get("horizon") != horizon:
            raise ValueError("Speaker-owned target-session broad-market view required")
        if not isinstance(item.get("condition"), str) or not item["condition"].strip() or item.get("condition_met") is not True:
            raise ValueError("Unmet or unspecified condition")
        if not str(post.get("scope", "")).startswith("大盘整体"):
            raise ValueError("Frozen source post scope mismatch")
        artifacts = sources[source].get("artifacts_mtime", {})
        if not artifacts or set(artifacts) != set(sources[source].get("artifacts_sha256", {})):
            raise ValueError("Frozen artifact availability unavailable")
        available = max(instant(value, "artifact save") for value in artifacts.values())
        if available > frozen:
            raise ValueError("Artifact saved after freeze")
        return published, max(published, available)

    primary_items = primary.get("evidence")
    if not isinstance(primary_items, list):
        raise ValueError("Primary evidence must be a list")
    if primary["action"] == "abstain":
        if primary_items:
            raise ValueError("Abstention must not claim actionable primary evidence")
    elif not primary_items:
        if not policy_mode:
            raise ValueError("Buy/sell requires direct BruceGold evidence")
    primary_times = [evidence(item, {"brucegold", "brucechat"}) for item in primary_items]
    if policy_mode:
        for item in primary_items:
            if (item.get("view") != "bearish" or
                    reviewed_views.get((item.get("source"), str(item.get("id")))) != "bearish"):
                raise ValueError("Policy primary quote must be reviewed bearish, not a sell instruction")
    pair_times = {}
    publication_times = {"primary": [published.isoformat() for published, _ in primary_times]}
    for name, comparison in comparisons.items():
        if not isinstance(comparison, dict) or comparison.get("stance") not in ("support", "oppose", "not_comparable"):
            raise ValueError("Invalid independent comparison")
        items = comparison.get("evidence")
        if not isinstance(items, list):
            raise ValueError("Comparison evidence must be a list")
        if comparison["stance"] == "not_comparable":
            if items:
                raise ValueError("Noncomparable source cannot assert comparable evidence")
            pair_times[name] = None
            publication_times[name] = []
            continue
        if (primary["action"] == "abstain" or not items or (policy_mode and not primary_times)):
            raise ValueError("Cannot compare without primary action and direct bearish evidence")
        compared = []
        publication_times[name] = []
        for item in items:
            if item.get("view") != (primary["action"] if comparison["stance"] == "support" else
                                    ("sell" if primary["action"] == "buy" else "buy")):
                raise ValueError("Comparison direction inconsistent with primary")
            compared.append(evidence(item, {name}))
            publication_times[name].append(compared[-1][0].isoformat())
        pair_times[name] = max(available for _, available in primary_times + compared)
    for item in primary_items:
        if item.get("view") != ("bearish" if policy_mode else primary["action"]):
            raise ValueError("Conflicting primary evidence: abstain instead")
    visible = max((value for value in pair_times.values() if value is not None), default=None)
    if record.get("visible_at") != (visible.isoformat() if visible else None):
        raise ValueError("Incorrect resonance visible time")
    if record.get("pair_visible_at") != {name: value.isoformat() if value else None for name, value in pair_times.items()}:
        raise ValueError("Incorrect per-source resonance visible time")
    if record.get("publication_times") != publication_times:
        raise ValueError("Publication timestamps differ from frozen sources")
    return record


def freeze(reviewed_path: Path, signal_path: Path, now: datetime, archive: Path = ARCHIVE):
    now = now.astimezone(TZ)
    if signal_path.name != "close_signal.json":
        raise ValueError("Expected close_signal.json")
    content = signal_path.read_bytes()
    signal = json.loads(content)
    target = signal["target"]
    if signal_path.parent.name != target or now >= datetime.combine(date.fromisoformat(target), time(9, 30), TZ):
        raise ValueError("Target already opened or source archive path mismatch")
    if signal.get("method") != "open_window_weighted_sentiment_sign":
        raise ValueError("New action requires an open-window close-signal archive")
    reviewed_bytes = reviewed_path.read_bytes()
    reviewed = json.loads(reviewed_bytes)
    if reviewed.get("target") != target:
        raise ValueError("Reviewed target mismatch")
    policy = reviewed.get("policy")
    if policy is not None and policy != "no_explicit_buy_is_sell_v1":
        raise ValueError("Unknown trade-action policy")
    if policy and archive == ARCHIVE:
        archive = ARCHIVE.parent / "_trade_action_policy"
    output = archive / target / "trade_action.json"
    if output.exists():
        raise FileExistsError(output)
    window = sessions(date.fromisoformat(target) - timedelta(days=14), date.fromisoformat(target))
    if not window or window[-1].isoformat() != target or len(window) < 2:
        raise ValueError("Target or previous trading session missing from exchange calendar")
    record = {"schema": 2 if policy else 1, "target": target, "frozen_at": now.isoformat(),
              "calendar": {"provider": "SSE trade_cal", "target": target, "previous_session": window[-2].isoformat(),
                           "sessions": [day.isoformat() for day in window]},
              "window": signal["window"],
              "close_signal_sha256": hashlib.sha256(content).hexdigest(),
              "reviewed_sha256": hashlib.sha256(reviewed_bytes).hexdigest(),
              "primary": reviewed.get("primary"), "comparisons": reviewed.get("comparisons")}
    if policy:
        record["policy"] = policy
        record["reviewed_bruce"] = reviewed.get("reviewed_bruce")
    record["publication_times"] = {}
    available = {}
    for name, items in [("primary", record["primary"]["evidence"]),
                        *((name, row["evidence"]) for name, row in record["comparisons"].items())]:
        published_times = []
        availability = []
        for item in items:
            source = signal["sources"][item["source"]]
            post = next((post for post in source.get("reviewable_posts", source["posts"]) if str(post["id"]) == str(item["id"])), None)
            if post is None:
                raise ValueError("Missing frozen source post ID")
            published = instant(post["timestamp"], "post publication")
            published_times.append(published.isoformat())
            availability.append(max(published, *(instant(value, "artifact save") for value in source["artifacts_mtime"].values())))
        record["publication_times"][name] = published_times
        available[name] = availability
    record["pair_visible_at"] = {name: (max(available["primary"] + available[name]).isoformat()
                                        if row["stance"] != "not_comparable" and available["primary"] and available[name] else None)
                                 for name, row in record["comparisons"].items()}
    moments = [value for value in record["pair_visible_at"].values() if value]
    record["visible_at"] = max(moments) if moments else None
    validate(record, signal, record["close_signal_sha256"])
    archive_json(output, record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("freeze")
    command.add_argument("target", type=date.fromisoformat)
    command.add_argument("--reviewed", type=Path, required=True)
    command.add_argument("--close-signal", type=Path, required=True)
    command.add_argument("--archive", type=Path, default=ARCHIVE)
    args = parser.parse_args()
    if args.close_signal.parent.name != args.target.isoformat():
        parser.error("Target does not match close-signal archive path")
    print(json.dumps(freeze(args.reviewed, args.close_signal, datetime.now(TZ), args.archive), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
