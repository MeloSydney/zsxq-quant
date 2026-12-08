"""Consumer-facing summaries must not confuse a sector post with the A-share market."""

import sys
import json
import pytest
import extract_text
from pathlib import Path
import importlib.util

from datetime import date

import rolling_forecast as rolling


def _html(path, posts):
    path.write_text("<html>" + "".join(
        f'<article class="post-card" data-post-id="{identifier}" data-ts="2026-11-13 13:00">'
        f'<p class="market-stance" data-source="analysis"><strong>市场态度：{score:+d}</strong>'
        f'｜{scope}｜未来两个交易日 — 依据：独立判断</p></article>'
        for identifier, score, scope in posts
    ) + "</html>")


def test_subtitle_publication_preserves_seconds_and_timezone(tmp_path, capsys):
    path = tmp_path / "BruceGold.html"
    path.write_text(''.join(
        f'<article class="sub-card"><p class="meta">发布时间：{published} · '
        f'<a href="https://www.douyin.com/video/{identifier}">视频</a></p>'
        '<p class="market-stance" data-source="analysis"><strong>市场态度：+1</strong>'
        '｜大盘整体｜下一交易日 — 依据：原话</p></article>'
        for identifier, published in (("after-open", "2026-12-08T09:30:01+08:00"),
                                      ("utc", "2026-12-08T01:30:59Z"),
                                      ("before-open", "2026-12-09T09:29:59+08:00"))))
    cards = rolling.detailed_cards(path)
    assert cards["after-open"].timestamp == rolling.datetime(2026, 12, 8, 9, 30, 1)
    assert cards["utc"].timestamp == rolling.datetime(2026, 12, 8, 9, 30, 59)
    assert cards["before-open"].timestamp == rolling.datetime(2026, 12, 9, 9, 29, 59)
    extract_text.main(str(path))
    output = capsys.readouterr().out
    assert "2026-12-08 09:30:01+08:00" in output
    assert "2026-12-09 09:29:59+08:00" in output
    path.write_text(path.read_text().replace("2026-12-08T09:30:01+08:00", "2026-12-08T09:30+08:00"))
    with pytest.raises(ValueError, match="卡片缺少 ID、时间或市场态度"):
        rolling.detailed_cards(path)


def test_unscored_notice_is_not_a_forecast_sample(tmp_path, capsys):
    path = tmp_path / "1207-多鱼朋友圈_2026-12-03_2026-12-07.html"
    _html(path, [("market", 1, "大盘整体")])
    content = path.read_text().replace(
        "</html>",
        '<article class="post-card" data-post-id="notice" data-ts="2026-12-06 16:16" '
        'data-unscored="1"><h3>会议邀请</h3><div class="summary">通知</div></article></html>',
    )
    path.write_text(content)
    assert list(rolling.detailed_cards(path)) == ["market"]
    extract_text.main(str(path))
    output = capsys.readouterr().out
    assert "ID market" in output
    assert "ID notice" not in output
    path.write_text(content.replace(' data-unscored="1"', ""))
    with pytest.raises(ValueError, match="缺少 ID、时间或市场态度"):
        rolling.detailed_cards(path)


def test_market_direction_excludes_sector_without_merging_sources(tmp_path, monkeypatch, capsys):
    duoyu = tmp_path / "1116-多鱼朋友圈_2026-11-12_2026-11-16.html"
    dgf = tmp_path / "1116_大锅饭_2026-11-12_2026-11-16.html"
    _html(duoyu, [("market", -2, "大盘整体/仓位管理"),
                   ("neutral-market", 0, "大盘整体"),
                   ("sector1", 2, "光通信"), ("sector2", 2, "存储"),
                   ("sector3", 2, "新能源")])
    _html(dgf, [("other-market", 1, "大盘整体")])
    monkeypatch.setattr(rolling, "previous_complete_session", lambda _codes, _now: None)
    monkeypatch.setattr(sys, "argv", ["rolling_forecast.py", str(duoyu), str(dgf), "--codes", "300308", "--window-days", "5"])
    rolling.main()
    captured = capsys.readouterr()
    output = captured.out
    assert "阶段耗时（墙钟秒）：解析多鱼 " in captured.err
    assert "解析大锅饭 " in captured.err
    assert "上一完整交易日及成交额 " in captured.err
    assert "滚动窗口计算 " in captured.err
    assert "多鱼 全帖: 5篇（非零4篇），加权非零均分 +1.00" in output
    assert "多鱼" in output and "可比大盘信号: 2篇（非零1篇），加权非零均分 -2.00" in output
    assert "合并大盘方向" not in output
    assert "大锅饭 全帖: 1篇（非零1篇）" in output


def test_market_direction_keeps_source_gaps_separate(tmp_path, monkeypatch, capsys):
    duoyu = tmp_path / "1116-多鱼朋友圈_2026-11-12_2026-11-16.html"
    dgf = tmp_path / "1116_大锅饭_2026-11-12_2026-11-16.html"
    _html(duoyu, [("neutral-news", 0, "大盘整体")])
    _html(dgf, [("market", -1, "大盘整体")])
    monkeypatch.setattr(rolling, "previous_complete_session", lambda _codes, _now: date(2026, 11, 13))
    monkeypatch.setattr(rolling, "turnover_snapshot", lambda _prior: {"status": "unavailable", "reason": "no dated data"})
    monkeypatch.setattr(sys, "argv", ["rolling_forecast.py", str(duoyu), str(dgf), "--codes", "300308", "--window-days", "5"])
    rolling.main()
    output = capsys.readouterr().out
    assert "可比大盘信号: 1篇（非零0篇），来源缺口" in output
    assert "合并大盘方向" not in output

def test_four_sources_keep_chat_independent_without_merged_score(tmp_path, monkeypatch, capsys):
    duoyu = tmp_path / "1205-多鱼朋友圈_2026-12-01_2026-12-05.html"
    dgf = tmp_path / "1205_大锅饭_2026-12-01_2026-12-05.html"
    chat = tmp_path / "1205_BruceGold_群聊.html"
    subtitle = tmp_path / "1205_BruceGold_字幕汇总.html"
    signal = lambda score: rolling.PostSignal(rolling.datetime(2026, 12, 1, 9), score,
                                              "大盘整体", "未来两个交易日", "判断")
    sources = {"duoyu": {"a": signal(1)}, "dgf": {"b": signal(1)},
               "brucegold": {"c": signal(1)}, "brucechat": {"d": signal(-1)}}
    monkeypatch.setattr(rolling, "source_cards", lambda source, _path: sources[source])
    monkeypatch.setattr(rolling, "previous_complete_session", lambda _codes, _now: None)
    monkeypatch.setattr(sys, "argv", ["rolling_forecast.py", str(duoyu), str(dgf),
                                    "--brucegold", str(subtitle), "--brucechat", str(chat),
                                    "--codes", "300308"])
    rolling.main()
    output = capsys.readouterr().out
    assert "布鲁斯群聊 全帖" in output
    assert "布鲁斯群聊 全帖: 1篇（非零1篇），加权非零均分 -1.00" in output
    assert "合并大盘方向" not in output


def test_recency_weights_three_days_and_target_preopen(tmp_path, monkeypatch, capsys):
    duoyu = tmp_path / "1205-多鱼朋友圈_2026-12-01_2026-12-05.html"
    dgf = tmp_path / "1205_大锅饭_2026-12-01_2026-12-05.html"
    def signal(day, hour, score, scope="大盘整体"):
        return rolling.PostSignal(rolling.datetime(2026, 12, day, hour), score,
                                  scope, "未来两个交易日", "判断")
    posts = {"old": signal(1, 9, -2), "middle": signal(2, 9, 0),
             "latest": signal(3, 9, 1), "preopen": signal(4, 9, 1),
             "excluded": signal(4, 10, -2), "sector": signal(3, 9, 2, "光通信")}
    monkeypatch.setattr(rolling, "source_cards", lambda source, _path: posts if source == "duoyu" else {})
    monkeypatch.setattr(rolling, "previous_complete_session", lambda _codes, _now: None)
    monkeypatch.setattr(sys, "argv", ["rolling_forecast.py", str(duoyu), str(dgf),
                                      "--codes", "300308"])
    rolling.main()
    output = capsys.readouterr().out
    window = output.split("窗口 2026-12-01 ~ 2026-12-03")[1].split("窗口 2026-12-02")[0]
    assert "每日权重由近及远 1, 0.8, 0.6" in window
    assert "多鱼 全帖: 5篇（非零4篇），加权非零均分 +0.78" in window
    assert "可比大盘信号: 4篇（非零3篇），加权非零均分 +0.31" in window


def test_recency_weights_one_and_five_days():
    signal = lambda day, score: rolling.PostSignal(rolling.datetime(2026, 12, day, 9), score,
                                                   "大盘整体", "未来两个交易日", "判断")
    posts = [signal(1, -2), signal(2, 0), signal(3, 0), signal(4, 0), signal(5, 2)]
    assert rolling.weighted_mean(posts, date(2026, 12, 5)) == pytest.approx(1.6 / 1.2)
    assert rolling.weighted_mean([posts[-1]], date(2026, 12, 5)) == 2
    assert rolling.weighted_mean(posts[1:4], date(2026, 12, 5)) is None


def _chat_fixture(tmp_path):
    spec = importlib.util.spec_from_file_location("render_browser_chat", rolling.CHAT_RENDERER)
    producer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(producer)
    path = tmp_path / "1205_BruceGold_群聊.html"
    raw, scoring = rolling.chat_paths(path)
    raw.parent.mkdir()
    payload = {"group": producer.GROUP, "sender": producer.SENDER,
               "days": ["2026-12-03", "2026-12-04", "2026-12-05"],
               "complete": True, "captured_at": "2026-12-05T02:00:00Z",
               "messages": [
                   {"id": "one", "sender": producer.SENDER, "day": "2026-12-04",
                    "time_label": "昨天 09:20", "order": 0, "text": "市场偏空", "images": []},
                   {"id": "two", "sender": producer.SENDER, "day": "2026-12-05",
                    "time_label": "今天", "order": 0, "text": "继续观望", "images": []}]}
    blocks = producer.build_blocks(payload)
    scores = {"blocks": {block["block_id"]: {"score": -1, "evidence": "短期偏空",
                "scope": "大盘整体", "timescale": "未来两个交易日"} for block in blocks}}
    raw.write_text(json.dumps(payload, ensure_ascii=False))
    scoring.write_text(json.dumps(scores, ensure_ascii=False))
    path.write_text(producer.prepare(payload, scores)[0])
    return path, payload, scores, blocks, producer


def test_chat_cards_preserve_unknown_minute_and_extract_full_text(tmp_path, capsys):
    path, _, _, blocks, _ = _chat_fixture(tmp_path)
    cards = rolling.chat_cards(path)
    assert set(cards) == {block["block_id"] for block in blocks}
    known = next(card for card in cards.values() if card.time_known)
    unknown = next(card for card in cards.values() if not card.time_known)
    assert known.timestamp.strftime("%Y-%m-%d %H:%M") == "2026-12-04 09:20"
    assert unknown.timestamp.date() == date(2026, 12, 5)
    assert unknown.timestamp.hour == 23
    assert not unknown.timestamp < rolling.datetime(2026, 12, 5, 9, 30)
    extract_text.main(str(path))
    output = capsys.readouterr().out
    assert "未标精确分钟" in output and "市场偏空" in output and "继续观望" in output
    assert "大盘整体" in output and "未来两个交易日" in output


def test_chat_group_inherits_explicit_older_heading_minute(tmp_path):
    path, payload, scores, _, producer = _chat_fixture(tmp_path)
    payload["messages"].insert(1, {"id": "continuation", "sender": producer.SENDER,
                                   "day": "2026-12-04", "time_label": "", "order": 1,
                                   "text": "继续", "images": []})
    blocks = producer.build_blocks(payload)
    scores = {"blocks": {block["block_id"]: {"score": -1, "evidence": "短期偏空",
              "scope": "大盘整体", "timescale": "未来两个交易日"} for block in blocks}}
    raw, scoring = rolling.chat_paths(path)
    raw.write_text(json.dumps(payload, ensure_ascii=False))
    scoring.write_text(json.dumps(scores, ensure_ascii=False))
    path.write_text(producer.prepare(payload, scores)[0])
    grouped = next(card for ident, card in rolling.chat_cards(path).items()
                   if ident.startswith("2026-12-04:"))
    assert grouped.time_known
    assert grouped.timestamp.strftime("%H:%M") == "09:20"


def test_chat_cards_fail_closed_on_stale_html_and_metadata(tmp_path):
    path, payload, scores, blocks, producer = _chat_fixture(tmp_path)
    path.write_text(path.read_text() + "stale")
    with pytest.raises(ValueError, match="不一致"):
        rolling.chat_cards(path)
    path.write_text(producer.prepare(payload, scores)[0])
    _, scoring = rolling.chat_paths(path)
    scores["blocks"].pop(blocks[0]["block_id"])
    scoring.write_text(json.dumps(scores, ensure_ascii=False))
    with pytest.raises(ValueError, match="coverage"):
        rolling.chat_cards(path)


def test_chat_cards_require_review_and_capture_chronology(tmp_path):
    path, payload, scores, blocks, producer = _chat_fixture(tmp_path)
    _, scoring = rolling.chat_paths(path)
    scores["blocks"][blocks[0]["block_id"]]["scope"] = ""
    scoring.write_text(json.dumps(scores, ensure_ascii=False))
    path.write_text(producer.prepare(payload, scores)[0])
    with pytest.raises(ValueError, match="范围"):
        rolling.chat_cards(path)
    scores["blocks"][blocks[0]["block_id"]]["scope"] = "大盘整体"
    scoring.write_text(json.dumps(scores, ensure_ascii=False))
    path.write_text(producer.prepare(payload, scores)[0])
    payload["captured_at"] = "2026-12-04T00:00:00Z"
    raw, _ = rolling.chat_paths(path)
    raw.write_text(json.dumps(payload, ensure_ascii=False))
    with pytest.raises(ValueError, match="晚于采集"):
        rolling.chat_cards(path)
