import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from index_report import END, START, attach


class AttachTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.page = root / "daily.html"
        self.page.write_text('<html><main><p>原报告 &amp; 内容</p><p class="meta">footer</p></main></html>', encoding="utf-8")
        self.directory = root / "2026-12-08"
        self.directory.mkdir()
        self.signal = self.directory / "close_signal.json"
        self.data = {"schema": 1, "target": "2026-12-08", "frozen_at": "2026-12-07T17:45:00+08:00",
                     "reference_close": 4600.25, "method": "all_post_weighted_sentiment_sign",
                     "sources": {"duoyu": {"status": "predicted", "direction": "up", "weighted_sentiment": 0.14,
                                            "nonzero_count": 1, "total_count": 8,
                                            "posts": [{"id": "sector", "score": 1, "scope": "电池", "timescale": "当日"}]},
                                 "dgf": {"status": "abstained", "direction": None, "weighted_sentiment": None,
                                         "nonzero_count": 0, "total_count": 7, "posts": []}}}
        self.save()

    def save(self):
        self.signal.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")

    def action_fixture(self, action="buy", dgf="support", duoyu="not_comparable"):
        self.data["method"] = "open_window_weighted_sentiment_sign"
        self.data["window"] = {"start": "2026-12-07T09:30:00+08:00", "end": "2026-12-08T09:30:00+08:00"}
        times = {"brucegold": "2026-12-07T16:10:00+08:00", "dgf": "2026-12-07T17:10:00+08:00",
                 "duoyu": "2026-12-07T17:20:00+08:00"}
        saved = {"brucegold": "2026-12-07T17:00:00+08:00", "dgf": "2026-12-07T18:00:00+08:00",
                 "duoyu": "2026-12-07T18:10:00+08:00"}
        self.data["frozen_at"] = "2026-12-07T18:20:00+08:00"
        for name in times:
            path = f"/archive/{name}.html"
            source = self.data["sources"].setdefault(name, {"status": "abstained", "direction": None,
                                                                "weighted_sentiment": None, "nonzero_count": 0,
                                                                "total_count": 1, "posts": []})
            source["artifacts_sha256"] = {path: "a" * 64}
            source["artifacts_mtime"] = {path: saved[name]}
            source["reviewable_posts"] = [{"id": name, "timestamp": times[name], "time_known": True,
                                           "scope": "大盘整体"}]
        self.save()
        def evidence(name, view):
            return {"source": name, "id": name, "quote": f"{name} 原话 <已核对>", "quote_verified": True,
                    "speaker_owned": True, "scope": "大盘整体", "horizon": "下一交易日",
                    "condition": "无条件", "condition_met": True, "view": view}
        primary = [evidence("brucegold", action)] if action != "abstain" else []
        stances = {"dgf": dgf, "duoyu": duoyu}
        compared = {name: ([evidence(name, action if stance == "support" else
                                    "sell" if action == "buy" else "buy")]
                           if stance != "not_comparable" else []) for name, stance in stances.items()}
        publication = {"primary": [times["brucegold"]] if primary else [],
                       **{name: [times[name]] if compared[name] else [] for name in stances}}
        pair = {name: (max(saved["brucegold"], saved[name]) if compared[name] else None)
                for name in stances}
        record = {"schema": 1, "target": self.data["target"], "frozen_at": "2026-12-07T18:30:00+08:00",
                  "close_signal_sha256": hashlib.sha256(self.signal.read_bytes()).hexdigest(),
                  "calendar": {"provider": "SSE trade_cal", "target": self.data["target"],
                               "previous_session": "2026-12-07", "sessions": ["2026-12-07", "2026-12-08"]},
                  "window": self.data["window"], "primary": {"action": action, "reason": "人工核对主判断",
                                                          "evidence": primary},
                  "comparisons": {name: {"stance": stance, "evidence": compared[name]}
                                  for name, stance in stances.items()},
                  "publication_times": publication, "pair_visible_at": pair,
                  "visible_at": max((value for value in pair.values() if value), default=None)}
        (self.directory / "trade_action.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        return record

    def test_action_support_and_independent_pair_visibility(self):
        record = self.action_fixture()
        attach(self.page, self.signal)
        text = self.page.read_text(encoding="utf-8")
        for phrase in ("买入宽基敞口", "单源共振：可考虑提高宽基敞口",
                       "2026-12-07T18:30:00+08:00", "2026-12-07T16:10:00+08:00",
                       "2026-12-07T17:10:00+08:00", "2026-12-07T18:00:00+08:00",
                       "同向支持", "不具可比性", "后续盘前未收录",
                       "brucegold 原话 &lt;已核对&gt;", "dgf 原话 &lt;已核对&gt;",
                       '<details><summary>判断依据</summary><p>人工核对主判断</p></details>'):
            self.assertIn(phrase, text)
        self.assertEqual(record["pair_visible_at"]["dgf"], "2026-12-07T18:00:00+08:00")
        self.assertNotIn("逐源预测沪深300", text)
        self.assertNotIn("非零均分", text)
        self.assertEqual(self.page.read_text().count(START), 1)
        self.assertIn("② 次一交易日宽基行动与独立共振（2026-12-08）", text)
        self.assertEqual(text.count("2026-12-08"), 1)
        self.assertNotIn("目标交易日", text)
        self.assertNotIn("严格取帖窗口", text)
        self.assertNotIn("无同口径直接证据／无共振可见时刻", text)
        self.assertNotIn("<th>目标交易日</th>", text)
        self.assertIn("<th>共振可见时刻</th>", text)

    def test_two_supports_and_opposition_gate_exposure(self):
        self.action_fixture(duoyu="support")
        attach(self.page, self.signal)
        self.assertIn("双源共振：可考虑提高宽基敞口", self.page.read_text())
        self.action_fixture(duoyu="oppose")
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertIn("买入宽基敞口", text)
        self.assertIn("反向反对", text)
        self.assertNotIn("可考虑提高宽基敞口", text)

    def test_sell_resonance_and_abstain_cannot_suggest_exposure(self):
        self.action_fixture(action="sell")
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertIn("同向风险控制", text)
        self.assertNotIn("可考虑提高宽基敞口", text)
        self.action_fixture(action="abstain", dgf="not_comparable")
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertIn("不操作／证据不足", text)
        self.assertNotIn("可考虑提高宽基敞口", text)
        invalid = self.action_fixture(action="abstain", dgf="support")
        before = self.page.read_bytes()
        with self.assertRaisesRegex(ValueError, "Cannot compare without primary action"):
            attach(self.page, self.signal)
        self.assertEqual(before, self.page.read_bytes())
        self.assertEqual(invalid["primary"]["action"], "abstain")

    def test_action_binding_failure_preserves_page(self):
        record = self.action_fixture()
        attach(self.page, self.signal)
        before = self.page.read_bytes()
        record["close_signal_sha256"] = "0" * 64
        (self.directory / "trade_action.json").write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            attach(self.page, self.signal)
        self.assertEqual(before, self.page.read_bytes())

    def test_attach_idempotent_without_nine_class_archive(self):
        attach(self.page, self.signal)
        first = self.page.read_bytes()
        attach(self.page, self.signal)
        self.assertEqual(first, self.page.read_bytes())
        text = first.decode()
        self.assertEqual(text.count(START), 1)
        self.assertEqual(text.count(END), 1)
        self.assertLess(text.index(END), text.index('class="meta"'))
        self.assertIn("原报告 &amp; 内容", text)
        self.assertIn("② 次一交易日宽基行动与独立共振", text)
        self.assertIn("未建立（旧收盘方向档案保留，不能补写行动）", text)
        for excluded in ("逐源预测沪深300", "买入宽基敞口", "+0.14", "1/8", "冻结使用的文件", "无方向依据", "③ 沪深300九类"):
            self.assertNotIn(excluded, text)
        self.assertFalse((self.directory / "freeze.json").exists())

    def test_attach_without_meta_before_main_and_replaces_markers(self):
        self.page.write_text('<html><main><p>原报告</p></main></html>', encoding="utf-8")
        self.action_fixture()
        attach(self.page, self.signal)
        original = self.page.read_text()
        self.assertLess(original.index("原报告"), original.index(START))
        self.assertLess(original.index(END), original.index("</main>"))
        attach(self.page, self.signal)
        self.assertEqual(original, self.page.read_text())
        attach(self.page, reason="档案无效")
        self.assertEqual(self.page.read_text().count(START), 1)
        self.assertIn("档案无效", self.page.read_text())

    def test_historical_hash_provenance_is_still_enforced_without_display(self):
        legacy = self.directory / "freeze.json"
        legacy.write_text("historical archive")
        self.data["nine_class_freeze_sha256"] = hashlib.sha256(legacy.read_bytes()).hexdigest()
        self.save()
        attach(self.page, self.signal)
        self.assertNotIn("historical archive", self.page.read_text())
        before = self.page.read_bytes()
        legacy.write_text("tampered")
        with self.assertRaisesRegex(ValueError, "provenance changed"):
            attach(self.page, self.signal)
        self.assertEqual(before, self.page.read_bytes())

    def test_review_hash_and_invalid_review(self):
        attach(self.page, self.signal)
        review = {"schema": 1, "target": self.data["target"],
                  "close_signal_sha256": hashlib.sha256(self.signal.read_bytes()).hexdigest(),
                  "actual_direction": "down", "sources": {"duoyu": {"direction": "up", "hit": False},
                                                           "dgf": {"direction": None, "hit": None}}}
        path = self.directory / "close_review.json"
        path.write_text(json.dumps(review), encoding="utf-8")
        attach(self.page, self.signal)
        self.assertIn("未建立（旧收盘方向档案保留，不能补写行动）", self.page.read_text(encoding="utf-8"))
        self.assertNotIn("真实收盘方向", self.page.read_text(encoding="utf-8"))
        review["close_signal_sha256"] = "0" * 64
        path.write_text(json.dumps(review), encoding="utf-8")
        attach(self.page, self.signal)
        self.assertNotIn("真实收盘方向", self.page.read_text(encoding="utf-8"))
        review["close_signal_sha256"] = hashlib.sha256(self.signal.read_bytes()).hexdigest()
        review["sources"]["duoyu"]["hit"] = True
        path.write_text(json.dumps(review), encoding="utf-8")
        before = self.page.read_bytes()
        with self.assertRaises(ValueError):
            attach(self.page, self.signal)
        self.assertEqual(before, self.page.read_bytes())

    def test_invalid_inputs_preserve_page(self):
        before = self.page.read_bytes()
        for broken in ('{', json.dumps({**self.data, "target": "2026-12-09"}),
                       json.dumps({**self.data, "sources": {"duoyu": {**self.data["sources"]["duoyu"],
                                                                          "direction": "down"}}})):
            with self.subTest(broken=broken[:30]):
                self.signal.write_text(broken, encoding="utf-8")
                with self.assertRaises((ValueError, json.JSONDecodeError)):
                    attach(self.page, self.signal)
                self.assertEqual(before, self.page.read_bytes())
        self.save()
        with self.assertRaises(ValueError):
            attach(self.page, self.directory)

    def test_status_replaces_old_panel_without_fabrication(self):
        old = f'{START}<section><h2>③ 沪深300九类点时预测</h2></section>{END}'
        self.page.write_text(self.page.read_text().replace('<p class="meta">', old + '<p class="meta">'))
        attach(self.page, reason='行情 <不可用> & 未确认')
        text = self.page.read_text(encoding="utf-8")
        self.assertEqual(text.count(START), 1)
        self.assertIn('行动档案未建立：行情 &lt;不可用&gt; &amp; 未确认', text)
        self.assertNotIn('③ 沪深300九类', text)
        attach(self.page, self.signal)
        self.assertIn('未建立（旧收盘方向档案保留，不能补写行动）', self.page.read_text(encoding="utf-8"))

    def test_legacy_binding_read_only(self):
        legacy = self.directory / "freeze.json"
        legacy.write_text("historical archive")
        self.data["nine_class_freeze_sha256"] = hashlib.sha256(legacy.read_bytes()).hexdigest()
        self.save()
        original = legacy.read_bytes()
        attach(self.page, self.signal)
        self.assertEqual(legacy.read_bytes(), original)
        before = self.page.read_bytes()
        legacy.write_text("tampered")
        with self.assertRaises(ValueError):
            attach(self.page, self.signal)
        self.assertEqual(before, self.page.read_bytes())
    def test_open_window_renders_cutoff_and_preserves_legacy(self):
        self.data["method"] = "open_window_weighted_sentiment_sign"
        self.data["window"] = {"start": "2026-12-07T09:30:00+08:00", "end": "2026-12-08T09:30:00+08:00"}
        self.save()
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertIn("未建立（旧收盘方向档案保留，不能补写行动）", text)
        self.assertNotIn("非零态度等权均分", text)
        self.assertNotIn("2026-12-07T09:30:00+08:00", text)
        self.data["frozen_at"] = "2026-12-08T09:15:00+08:00"
        self.save()
        attach(self.page, self.signal)
        self.data["frozen_at"] = "2026-12-08T09:30:00+08:00"
        self.save()
        with self.assertRaisesRegex(ValueError, "after target opening"):
            attach(self.page, self.signal)

    def test_old_archive_0915_cutoff(self):
        self.data["frozen_at"] = "2026-12-08T09:15:00+08:00"
        self.save()
        with self.assertRaisesRegex(ValueError, "after target opening"):
            attach(self.page, self.signal)


if __name__ == "__main__":
    unittest.main()
