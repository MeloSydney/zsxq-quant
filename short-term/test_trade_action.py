import hashlib
import json
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from market_data import TZ
from trade_action import freeze, validate
from index_report import attach


class TradeActionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "2026-12-10"
        self.directory.mkdir()
        self.signal_file = self.directory / "close_signal.json"
        self.review_file = self.root / "reviewed.json"
        self.now = datetime(2026, 12, 9, 19, 0, tzinfo=TZ)
        calendar = patch("trade_action.sessions", side_effect=lambda start, end: [day for day in
                         (date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11),
                          date(2026, 12, 14)) if start <= day <= end])
        calendar.start()
        self.addCleanup(calendar.stop)
        self.signal = {"schema": 1, "target": "2026-12-10", "frozen_at": "2026-12-09T18:00:00+08:00",
                       "reference_close": 4000, "method": "open_window_weighted_sentiment_sign",
                       "window": {"start": "2026-12-09T09:30:00+08:00", "end": "2026-12-10T09:30:00+08:00"}, "sources": {}}
        for name in ("brucegold", "brucechat", "dgf", "duoyu"):
            self.signal["sources"][name] = {
                "status": "predicted", "direction": "up", "weighted_sentiment": 1,
                "nonzero_count": 1, "total_count": 1,
                "posts": [{"id": f"{name}-1", "timestamp": "2026-12-09T17:30:00+08:00",
                           "date": "2026-12-09", "score": 1, "weight": 1, "scope": "大盘整体",
                           "timescale": "未来两个交易日", "time_known": True}],
                "artifacts_sha256": {f"/{name}.html": "hash"},
                "artifacts_mtime": {f"/{name}.html": "2026-12-09T18:15:23+08:00"}}
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        self.review = {"target": "2026-12-10", "primary": {"action": "buy", "reason": "明确次日买入",
                       "evidence": [self.evidence("brucegold", "buy")]},
                       "comparisons": {"dgf": {"stance": "support", "evidence": [self.evidence("dgf", "buy")]},
                                       "duoyu": {"stance": "oppose", "evidence": [self.evidence("duoyu", "sell")]}}}
        self.save()

    def evidence(self, source, view):
        return {"source": source, "id": f"{source}-1", "quote": "明日加大宽基仓位" if view == "buy" else "明日减小宽基仓位",
                "quote_verified": True, "speaker_owned": True, "scope": "大盘整体", "horizon": "下一交易日",
                "condition": "无条件", "condition_met": True, "view": view}

    def save(self):
        self.review_file.write_text(json.dumps(self.review, ensure_ascii=False))

    def test_freeze_and_attach(self):
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["visible_at"], "2026-12-09T18:15:23+08:00")
        page = self.root / "daily.html"
        page.write_text('<p class="meta">footer</p>')
        attach(page, self.signal_file)
        text = page.read_text()
        self.assertIn("共振可见时刻", text)
        self.assertIn("发布 2026-12-09T17:30:00+08:00", text)
        self.assertIn("② 次一交易日宽基行动与独立共振（2026-12-10）", text)
        self.assertIn("反向反对", text)
        with self.assertRaises(FileExistsError):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.signal_file.write_text(self.signal_file.read_text() + " ")
        with self.assertRaisesRegex(ValueError, "binding"):
            attach(page, self.signal_file)

    def test_missing_id_unknown_minute_and_late_artifact(self):
        self.review["primary"]["evidence"][0]["id"] = "missing"
        self.save()
        with self.assertRaisesRegex(ValueError, "post ID"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.review["primary"]["evidence"][0]["id"] = "brucegold-1"
        self.signal["sources"]["brucegold"]["posts"][0]["timestamp"] = None
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        self.save()
        with self.assertRaisesRegex(ValueError, "timestamp"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.signal["sources"]["brucegold"]["posts"][0]["timestamp"] = "2026-12-09T17:30:00+08:00"
        self.signal["sources"]["dgf"]["artifacts_mtime"]["/dgf.html"] = "2026-12-09T20:00:00+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "after freeze"):
            freeze(self.review_file, self.signal_file, self.now, self.root)

    def test_same_author_and_abstention(self):
        self.review["comparisons"]["dgf"]["evidence"] = [self.evidence("brucechat", "buy")]
        self.save()
        with self.assertRaisesRegex(ValueError, "source mismatch"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.review["primary"] = {"action": "abstain", "reason": "无次日明确操作原话", "evidence": []}
        self.review["comparisons"] = {name: {"stance": "not_comparable", "evidence": []} for name in ("dgf", "duoyu")}
        self.save()
        result = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertIsNone(result["visible_at"])
        self.assertEqual(result["primary"]["action"], "abstain")
        page = self.root / "abstain.html"
        page.write_text('<p class="meta">footer</p>')
        attach(page, self.signal_file)
        self.assertIn("不操作／证据不足", page.read_text())
        self.assertIn("<summary>判断依据</summary><p>无次日明确操作原话</p>", page.read_text())

    def test_neutral_mood_post_can_support_explicit_next_session_action(self):
        dgf = self.signal["sources"]["dgf"]
        dgf["reviewable_posts"] = [{**dgf["posts"][0], "score": 0}]
        dgf["posts"] = []
        dgf["status"] = "abstained"
        dgf["direction"] = None
        dgf["weighted_sentiment"] = None
        dgf["nonzero_count"] = 0
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["comparisons"]["dgf"]["stance"], "support")
        self.assertEqual(self.signal["sources"]["dgf"]["nonzero_count"], 0)

    def test_preopen_post_requires_today_horizon_not_tomorrow(self):
        self.signal["sources"]["brucegold"]["reviewable_posts"] = [{
            **self.signal["sources"]["brucegold"]["posts"][0],
            "timestamp": "2026-12-10T08:35:00+08:00", "date": "2026-12-10"}]
        self.signal["sources"]["brucegold"]["artifacts_mtime"]["/brucegold.html"] = "2026-12-10T08:40:00+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        self.now = datetime(2026, 12, 10, 9, 0, tzinfo=TZ)
        self.review["primary"]["evidence"][0]["quote"] = "今日加大宽基仓位"
        self.save()
        with self.assertRaisesRegex(ValueError, "target-session"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.review["primary"]["evidence"][0]["horizon"] = "目标交易日"
        self.save()
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["publication_times"]["primary"], ["2026-12-10T08:35:00+08:00"])

    def test_target_and_cutoff(self):
        self.review["target"] = "2026-12-11"
        self.save()
        with self.assertRaisesRegex(ValueError, "target mismatch"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.review["target"] = "2026-12-10"
        self.save()
        with self.assertRaisesRegex(ValueError, "opened"):
            freeze(self.review_file, self.signal_file, datetime(2026, 12, 10, 9, 30, tzinfo=TZ), self.root)

    def test_friday_to_monday_and_stale_previous_session(self):
        self.directory.rename(self.root / "2026-12-14")
        self.directory = self.root / "2026-12-14"
        self.signal_file = self.directory / "close_signal.json"
        self.signal["target"] = self.review["target"] = "2026-12-14"
        self.signal["frozen_at"] = "2026-12-12T18:00:00+08:00"
        self.signal["window"] = {"start": "2026-12-11T09:30:00+08:00", "end": "2026-12-14T09:30:00+08:00"}
        self.now = datetime(2026, 12, 13, 19, tzinfo=TZ)
        for source in self.signal["sources"].values():
            source["posts"][0]["timestamp"] = "2026-12-12T17:30:00+08:00"
            source["artifacts_mtime"] = {key: "2026-12-12T18:15:23+08:00" for key in source["artifacts_mtime"]}
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        self.save()
        result = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(result["calendar"]["previous_session"], "2026-12-11")
        result["publication_times"]["dgf"] = ["2026-12-11T17:30:00+08:00"]
        with self.assertRaisesRegex(ValueError, "Publication timestamps"):
            validate(result, self.signal, result["close_signal_sha256"])
        self.signal["sources"]["dgf"]["posts"][0]["timestamp"] = "2026-12-10T17:30:00+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "outside target open window"):
            freeze(self.review_file, self.signal_file, self.now, self.root / "fresh")

    def test_distinct_pair_moments_and_unknown_comparison_minute(self):
        self.signal["sources"]["dgf"]["artifacts_mtime"]["/dgf.html"] = "2026-12-09T18:20:00+08:00"
        self.signal["sources"]["duoyu"]["artifacts_mtime"]["/duoyu.html"] = "2026-12-09T18:45:00+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["pair_visible_at"], {"dgf": "2026-12-09T18:20:00+08:00",
                                                      "duoyu": "2026-12-09T18:45:00+08:00"})
        record["pair_visible_at"]["dgf"] = record["pair_visible_at"]["duoyu"]
        with self.assertRaisesRegex(ValueError, "per-source resonance"):
            validate(record, self.signal, record["close_signal_sha256"])
        record["pair_visible_at"]["dgf"] = "2026-12-09T18:20:00+08:00"
        page = self.root / "daily.html"
        page.write_text('<p class="meta">footer</p>')
        attach(page, self.signal_file)
        text = page.read_text()
        self.assertIn("2026-12-09T18:20:00+08:00", text)
        self.assertIn("2026-12-09T18:45:00+08:00", text)
        self.signal["sources"]["dgf"]["posts"][0]["timestamp"] = None
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "timestamp"):
            freeze(self.review_file, self.signal_file, self.now, self.root / "fresh")
        self.signal["sources"]["dgf"]["posts"][0]["timestamp"] = "2026-12-09T17:30:00+08:00"
        self.signal["sources"]["dgf"]["posts"][0]["time_known"] = False
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "Unknown publication minute"):
            freeze(self.review_file, self.signal_file, self.now, self.root / "fresh")
    def test_strict_open_edges_and_calendar_window(self):
        for value in ("2026-12-09T09:30:00+08:00", "2026-12-09T09:29:00+08:00",
                      "2026-12-10T09:30:00+08:00"):
            with self.subTest(value=value):
                self.signal["sources"]["brucegold"]["posts"][0]["timestamp"] = value
                self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
                with self.assertRaisesRegex(ValueError, "outside target open window"):
                    freeze(self.review_file, self.signal_file, self.now, self.root)
        self.signal["sources"]["brucegold"]["posts"][0]["timestamp"] = "2026-12-09T09:30:01+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        second_record = freeze(self.review_file, self.signal_file, self.now, self.root / "second")
        self.assertEqual(second_record["publication_times"]["primary"], ["2026-12-09T09:30:01+08:00"])
        self.signal["sources"]["brucegold"]["posts"][0]["timestamp"] = "2026-12-09T17:30:00+08:00"
        self.signal["window"]["start"] = "2026-12-08T09:30:00+08:00"
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "window differs"):
            freeze(self.review_file, self.signal_file, self.now, self.root)

    def test_old_archive_cannot_create_new_action(self):
        self.signal["method"] = "all_post_weighted_sentiment_sign"
        self.signal.pop("window")
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "open-window"):
            freeze(self.review_file, self.signal_file, self.now, self.root)


    def policy_review(self, bearish=False):
        self.review["policy"] = "no_explicit_buy_is_sell_v1"
        self.review["reviewed_bruce"] = [
            {"source": source, "id": f"{source}-1", "reviewed": True,
             "view": "bearish" if source == "brucegold" and bearish else "neutral"}
            for source in ("brucegold", "brucechat")]
        self.review["primary"] = {
            "action": "sell", "reason": "未发现明确买入，按策略卖出/看空；非 BruceGold 明确卖出指令",
            "evidence": [{**self.evidence("brucegold", "sell"), "view": "bearish",
                          "quote": "明日宽基承压"}] if bearish else []}
        self.review["comparisons"] = {name: {"stance": "not_comparable", "evidence": []}
                                      for name in ("dgf", "duoyu")}
        self.save()

    def test_policy_sell_neutral_silence_and_legacy(self):
        self.policy_review()
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["schema"], 2)
        self.assertEqual(record["primary"]["action"], "sell")
        self.assertIsNone(record["visible_at"])
        validate(record, self.signal, record["close_signal_sha256"])
        legacy = {**record, "schema": 1, "primary": {"action": "abstain", "reason": "无明确指令", "evidence": []}}
        legacy.pop("policy")
        legacy.pop("reviewed_bruce")
        validate(legacy, self.signal, legacy["close_signal_sha256"])
        record["reviewed_bruce"].pop()
        with self.assertRaisesRegex(ValueError, "Unreviewed Bruce"):
            validate(record, self.signal, record["close_signal_sha256"])

    def test_policy_buy_missing_channel_and_unreviewed_id(self):
        self.policy_review()
        self.review["reviewed_bruce"][0]["view"] = "buy"
        self.save()
        with self.assertRaisesRegex(ValueError, "Explicit buy"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.policy_review()
        self.signal["sources"]["brucechat"]["artifacts_sha256"] = {}
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "hashes or availability"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.signal["sources"]["brucechat"]["artifacts_sha256"] = {"/brucechat.html": "hash"}
        self.signal["sources"]["brucechat"]["reviewable_posts"] = self.signal["sources"]["brucechat"]["posts"] + [
            {**self.signal["sources"]["brucechat"]["posts"][0], "id": "brucechat-2"}]
        self.signal_file.write_text(json.dumps(self.signal, ensure_ascii=False))
        with self.assertRaisesRegex(ValueError, "Unreviewed Bruce"):
            freeze(self.review_file, self.signal_file, self.now, self.root)

    def test_policy_comparison_requires_qualifying_bearish_quote(self):
        self.policy_review()
        self.review["comparisons"]["dgf"] = {"stance": "support", "evidence": [self.evidence("dgf", "sell")]}
        self.save()
        with self.assertRaisesRegex(ValueError, "direct bearish evidence"):
            freeze(self.review_file, self.signal_file, self.now, self.root)
        self.policy_review(bearish=True)
        self.review["comparisons"]["dgf"] = {"stance": "support", "evidence": [self.evidence("dgf", "sell")]}
        self.review["comparisons"]["duoyu"] = {"stance": "oppose", "evidence": [self.evidence("duoyu", "buy")]}
        self.save()
        record = freeze(self.review_file, self.signal_file, self.now, self.root)
        self.assertEqual(record["pair_visible_at"]["dgf"], "2026-12-09T18:15:23+08:00")
        self.assertEqual(record["comparisons"]["duoyu"]["stance"], "oppose")
        record["primary"]["evidence"][0]["view"] = "neutral"
        with self.assertRaisesRegex(ValueError, "reviewed bearish"):
            validate(record, self.signal, record["close_signal_sha256"])

if __name__ == "__main__":
    unittest.main()
