#!/usr/bin/env python3
"""Attach a frozen BruceGold action and independent resonance to daily HTML."""

import argparse
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import tempfile
from datetime import date, datetime, time
from trade_action import validate as validate_trade_action
from stance_resonance import validate as validate_stance


NAMES = {"duoyu": "多鱼", "dgf": "大锅饭", "brucegold": "布鲁斯字幕", "brucechat": "布鲁斯群聊"}
START = "<!-- CSI300_NINE_CLASS_START -->"
END = "<!-- CSI300_NINE_CLASS_END -->"

def object_at(value, key):
    result = value[key]
    if not isinstance(result, dict):
        raise ValueError(f"Invalid object: {key}")
    return result


def number(value, label, minimum=0, maximum=None):
    if type(value) not in (int, float) or not math.isfinite(value) or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"Invalid number: {label}")
    return value


def esc(value):
    return html.escape(str(value), quote=True)






def trade_panel(record, stance=None):
    primary = record["primary"]
    policy_mode = record.get("policy") == "no_explicit_buy_is_sell_v1"
    names = {"buy": "买入宽基敞口", "sell": "卖出宽基敞口", "abstain": "不操作／证据不足"}
    labels = {"support": "同向支持", "oppose": "反向反对", "not_comparable": "不具可比性"}
    comparisons = record["comparisons"]
    support_count = sum(row["stance"] == "support" for row in comparisons.values())
    opposition = any(row["stance"] == "oppose" for row in comparisons.values())
    if primary["action"] == "buy" and support_count and not opposition:
        resonance = ("双源共振" if support_count == 2 else "单源共振") + "：可考虑提高宽基敞口"
    elif primary["action"] == "sell" and support_count:
        resonance = "同向风险控制" + ("；存在独立反对观点" if opposition else "")
    else:
        resonance = "无可用于提高敞口的同向共振" if primary["action"] == "buy" else "无同向行动共振"
    if stance is not None:
        directional = [item["relation"] for rows in stance["sources"].values() for item in rows]
        support = directional.count("same_scope_support")
        oppose = directional.count("same_scope_oppose")
        if oppose:
            resonance = f"观点层存在 {oppose} 条同口径反证，谨慎；同向 {support} 条"
        elif support and primary["action"] == "buy":
            resonance = f"同向 {support} 条：可考虑提高宽基敞口"
        elif support:
            resonance = f"同向 {support} 条：加强风险控制"
        else:
            resonance = "无同口径次日宽基共振"
    rows = []
    for key, source, item in [("primary", "BruceGold（字幕／群聊，同一作者）", primary),
                              *((name, NAMES[name], comparisons[name]) for name in ("dgf", "duoyu"))]:
        lines = []
        for evidence, published in zip(item["evidence"], record["publication_times"][key]):
            lines.append(f'{esc(evidence["source"])} #{esc(evidence["id"])}：<q>{esc(evidence["quote"])}</q>'
                         f'（发布 {esc(published)}；{esc(evidence["scope"])}／{esc(evidence["horizon"])}；'
                         f'条件：{esc(evidence["condition"])}）')
        conclusion = ("策略卖出／看空（无明确买入）" if policy_mode and key == "primary" else
                      names[item["action"]] if key == "primary" else labels[item["stance"]])
        moment = "—" if key == "primary" else record["pair_visible_at"][key] or "—"
        rows.append(f'<tr><td>{esc(source)}</td><td>{esc(conclusion)}</td>'
                    f'<td>{"<br>".join(lines) if lines else "—"}</td>'
                    f'<td>{esc(moment)}</td></tr>')
    return (f'<section aria-label="次日宽基行动与独立共振"><h2>② 次一交易日宽基行动与独立共振（{esc(record["target"])}）</h2>'
            f'<p>行动冻结 {esc(record["frozen_at"])}；后续盘前未收录。'
            f'策略信号：{esc("策略卖出／看空（无明确买入；非作者卖出指令）" if policy_mode else names[primary["action"]])}。</p>'
            f'<details><summary>判断依据</summary><p>{esc(primary["reason"])}</p></details>'
            f'<p>共振：{esc(resonance)}。字幕与群聊同一作者，不重复计数；观点分层见下。</p>'
            '<table><thead><tr><th>来源</th><th>结论</th><th>原话／发布时间与范围期限条件</th>'
            '<th>共振可见时刻</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></section>')

def stance_panel(record, signal):
    labels = {"same_scope_support": "同口径次日支持", "same_scope_oppose": "同口径次日反证",
              "cross_horizon_opposite": "跨周期反向线索（弱；不计严格次日反证）",
              "sector_opposite": "板块反向线索（非宽基次日反证）", "context": "背景／不计方向"}
    rows = []
    summaries = []
    for name in ("dgf", "duoyu"):
        candidates = record["sources"][name]
        displayed = [item for item in candidates if item["speaker"] != "institution"]
        authored = [item for item in candidates if item["speaker"] == "author"]
        direct = [item["score"] for item in authored if item["relation"] in ("same_scope_support", "same_scope_oppose")]
        summary = (f'同口径均分 {sum(direct) / len(direct):+.2f}（{len(direct)} 条）' if direct else '同口径 0 条')
        summaries.append(f'{NAMES[name]}展示 {len(displayed)}/{len(candidates)}（本人 {len(authored)}）；{summary}')
        for item in displayed:
            speaker = "本人" if item["speaker"] == "author" else "总结／转述"
            rows.append('<tr>' + ''.join(f'<td>{esc(value)}</td>' for value in
                    (NAMES[name], item["id"], item["published_at"], item["score"], speaker,
                     item["source_scope"], item["source_timescale"], item["horizon"], labels[item["relation"]])) +
                    f'<td><q>{esc(item["quote"])}</q>；{esc(item["reason"])}</td></tr>')
    return ('<section aria-label="立场层独立证据"><h3>立场层：作者观点与跨源线索（不等于买卖指令）</h3>'
            f'<p>审阅冻结 {esc(record["frozen_at"])}；{esc("；".join(summaries))}。</p>'
            '<table><thead><tr><th>来源</th><th>ID</th><th>发布时间</th><th>评分</th><th>发言归属</th><th>范围</th><th>原始期限</th><th>审阅期限</th><th>与布鲁斯次日观点关系</th><th>原话／分层原因</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></section>')


def load(signal_file):
    if not signal_file.is_file():
        raise ValueError("Close-direction archive must be an existing file")
    if signal_file.name != "close_signal.json":
        raise ValueError("Expected close_signal.json")
    content = signal_file.read_bytes()
    record = json.loads(content)
    target = record.get("target")
    method = record.get("method")
    if (not isinstance(target, str) or date.fromisoformat(target).isoformat() != target
            or signal_file.parent.name != target or record.get("schema") != 1
            or method not in ("all_post_weighted_sentiment_sign", "open_window_weighted_sentiment_sign")):
        raise ValueError("Invalid close-direction archive target/path")
    number(record["reference_close"], "close reference", minimum=0.000001)
    legacy_hash = record.get("nine_class_freeze_sha256")
    if legacy_hash is not None:
        legacy = signal_file.with_name("freeze.json")
        legacy_content = legacy.read_bytes() if legacy.is_file() else b""
        if hashlib.sha256(legacy_content).hexdigest() != legacy_hash:
            raise ValueError("Historical nine-class provenance changed")
    timestamp = datetime.fromisoformat(record["frozen_at"])
    cutoff = datetime.combine(date.fromisoformat(target), time(9, 30 if method == "open_window_weighted_sentiment_sign" else 15), timestamp.tzinfo)
    if timestamp.tzinfo is None or timestamp >= cutoff:
        raise ValueError("Close-direction freeze occurs after target opening")
    if method == "open_window_weighted_sentiment_sign":
        window = record.get("window")
        if (not isinstance(window, dict) or set(window) != {"start", "end"} or
                window["end"] != cutoff.isoformat() or
                datetime.fromisoformat(window["start"]).tzinfo is None or
                datetime.fromisoformat(window["start"]) >= cutoff):
            raise ValueError("Invalid close-direction open window")
    sources = object_at(record, "sources")
    if not sources or set(sources) - set(NAMES):
        raise ValueError("Invalid close-direction sources")
    for name, source in sources.items():
        if not isinstance(source, dict) or not isinstance(source.get("posts"), list):
            raise ValueError("Invalid close-direction source")
        count = source.get("nonzero_count")
        total = source.get("total_count")
        if (type(count) is not int or type(total) is not int or
                count != len(source["posts"]) or not 0 <= count <= total):
            raise ValueError("Invalid close-direction sample counts")
        sentiment = source.get("weighted_sentiment")
        direction = "up" if sentiment is not None and number(sentiment, "sentiment", minimum=-2, maximum=2) > 0 else (
            "down" if sentiment is not None and sentiment < 0 else None)
        if source.get("direction") != direction or source.get("status") != ("predicted" if direction else "abstained"):
            raise ValueError("Close-direction and sentiment disagree")
        for post in source["posts"]:
            if not isinstance(post, dict) or not isinstance(post.get("scope"), str) or not isinstance(post.get("timescale"), str):
                raise ValueError("Invalid close-direction post")
            number(post["score"], "post score", minimum=-2, maximum=2)
    review_path = signal_file.with_name("close_review.json")
    reviewed = None
    if review_path.is_file():
        candidate = json.loads(review_path.read_bytes())
        if (candidate.get("schema") == 1 and candidate.get("target") == target and
                candidate.get("close_signal_sha256") == hashlib.sha256(content).hexdigest()):
            if candidate.get("actual_direction") not in ("down", "flat", "up"):
                raise ValueError("Invalid close-direction settlement")
            scores = object_at(candidate, "sources")
            if set(scores) != set(sources):
                raise ValueError("Close-direction review source mismatch")
            for name, source in sources.items():
                score = object_at(scores, name)
                expected = (source["direction"] == candidate["actual_direction"]
                            if source["status"] == "predicted" else None)
                if score.get("direction") != source["direction"] or score.get("hit") is not expected:
                    raise ValueError("Close-direction review inconsistent with freeze")
            reviewed = candidate
    action_path = signal_file.with_name("trade_action.json")
    panel = (f'<section aria-label="次日宽基行动与独立共振"><h2>② 次一交易日宽基行动与独立共振</h2>'
             '<p>未建立（旧收盘方向档案保留，不能补写行动）。不以历史逐源收盘预测推断买卖。</p></section>')
    if action_path.is_file():
        action_bytes = action_path.read_bytes()
        action = json.loads(action_bytes)
        validate_trade_action(action, record, hashlib.sha256(content).hexdigest())
        stance = None
        stance_path = signal_file.with_name("stance_resonance.json")
        if stance_path.is_file():
            stance = json.loads(stance_path.read_bytes())
            validate_stance(stance, record, action, hashlib.sha256(content).hexdigest(),
                            hashlib.sha256(action_bytes).hexdigest())
        panel = trade_panel(action, stance)
        if stance is not None:
            panel = panel[:-len('</section>')] + stance_panel(stance, record) + '</section>'
    return f"{START}\n{panel}\n{END}"


def attach(page, signal_file=None, *, reason=None):
    section = (load(signal_file) if reason is None else
               f'{START}\n<section aria-label="次日宽基行动与独立共振"><h2>② 次一交易日宽基行动与独立共振</h2>'
               f'<p>行动档案未建立：{esc(reason)}；不能补写行动或推断共振。</p></section>\n{END}')
    if not page.is_file():
        raise ValueError("Daily HTML must be an existing file")
    original = page.read_bytes()
    text = original.decode("utf-8")
    if text.count(START) != text.count(END) or text.count(START) > 1:
        raise ValueError("Invalid section markers")
    if START in text:
        pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
        updated = pattern.sub(lambda _: section, text, count=1)
    else:
        anchor = re.search(r'<p class="meta">', text)
        if anchor is None:
            anchor = re.search(r'</main>', text)
        if anchor is None:
            raise ValueError("Daily HTML main not found")
        updated = text[:anchor.start()] + section + "\n" + text[anchor.start():]
    if updated == text:
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=page.parent, prefix=f".{page.name}.", delete=False) as out:
            temporary = Path(out.name)
            os.fchmod(out.fileno(), page.stat().st_mode & 0o777)
            out.write(updated.encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, page)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("attach")
    command.add_argument("daily_html", type=Path)
    command.add_argument("close_signal_json", type=Path)
    status = commands.add_parser("status")
    status.add_argument("daily_html", type=Path)
    status.add_argument("reason")
    args = parser.parse_args()
    if args.command == "attach":
        attach(args.daily_html, args.close_signal_json)
    else:
        attach(args.daily_html, reason=args.reason)


if __name__ == "__main__":
    main()
