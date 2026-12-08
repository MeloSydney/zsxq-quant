import hashlib
import json
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from market_data import TZ
from stance_resonance import freeze
from test_index_report import AttachTests
from index_report import attach, trade_panel

class StanceTests(unittest.TestCase):
    save = AttachTests.save
    action_fixture = AttachTests.action_fixture

    def setUp(self):
        AttachTests.setUp(self)
        self.action_fixture(action="sell", dgf="not_comparable", duoyu="not_comparable")
        action_path = self.directory / "trade_action.json"
        action = json.loads(action_path.read_text())
        action["primary"]["evidence"][0]["view"] = "bearish"
        action["schema"] = 2
        action["policy"] = "no_explicit_buy_is_sell_v1"
        action["reviewed_bruce"] = [{"source": "brucegold", "id": "brucegold", "reviewed": True, "view": "bearish"}]
        self.data["sources"]["brucechat"] = {"status": "abstained", "direction": None, "weighted_sentiment": None,
                                               "total_count": 0, "nonzero_count": 0, "posts": [], "reviewable_posts": [],
                                               "artifacts_sha256": {"/archive/chat": "a" * 64},
                                               "artifacts_mtime": {"/archive/chat": "2026-12-07T17:00:00+08:00"}}
        reviews = {}
        for name, score, scope, timescale, relation, horizon in (
            ("dgf", 1, "大盘整体", "春节前", "cross_horizon_opposite", "longer_term"),
            ("duoyu", 1, "科创", "未来两个交易日", "sector_opposite", "target_session")):
            text = f'<article data-post-id="{name}"><p>{name} 观点</p></article>'.encode()
            artifact = self.directory / f'{name}.html'
            artifact.write_bytes(text)
            self.data["sources"][name]["artifacts_sha256"] = {str(artifact): hashlib.sha256(text).hexdigest()}
            self.data["sources"][name]["artifacts_mtime"] = {str(artifact): "2026-12-07T18:00:00+08:00"}
            self.data["sources"][name]["reviewable_posts"][0].update(score=score, scope=scope, timescale=timescale)
            self.data["sources"][name]["posts"] = [dict(self.data["sources"][name]["reviewable_posts"][0])]
            self.data["sources"][name].update(nonzero_count=1, total_count=1, weighted_sentiment=1, direction="up", status="predicted")
            reviews[name] = [{"id": name, "published_at": self.data["sources"][name]["reviewable_posts"][0]["timestamp"],
                              "score": score, "source_scope": scope, "source_timescale": timescale,
                              "speaker": "author", "quote": f"{name} 观点", "reason": "人工核对期限与范围",
                              "relation": relation, "horizon": horizon}]
        self.save()
        action["close_signal_sha256"] = hashlib.sha256(self.signal.read_bytes()).hexdigest()
        action_path.write_text(json.dumps(action, ensure_ascii=False))
        self.reviewed = self.directory / "review.json"
        self.reviewed.write_text(json.dumps({"bruce_anchor": {"source": "brucegold", "id": "brucegold",
                              "direction": "bearish", "quote": action["primary"]["evidence"][0]["quote"]},
                              "sources": reviews}, ensure_ascii=False))
        self.now = datetime(2026, 12, 7, 18, 40, tzinfo=TZ)

    def freeze_stance(self):
        return freeze(self.data["target"], self.signal, self.directory / "trade_action.json", self.reviewed,
                      self.directory.parent, self.now)

    def test_weak_oppositions_visible_despite_action_noncomparability(self):
        record = self.freeze_stance()
        self.assertEqual(len(record["sources"]["dgf"]), 1)
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertNotIn("对照布鲁斯原话", text)
        self.assertIn("立场层：作者观点与跨源线索", text)
        self.assertIn("跨周期反向线索", text)
        self.assertIn("板块反向线索", text)
        self.assertIn("不具可比性", text)
        self.assertIn("同口径 0 条", text)
        self.assertIn("<th>发布时间</th>", text)
        self.assertNotIn("<th发布时间", text)
        self.assertIn("审阅冻结", text)
        self.assertNotIn("源文件保存", text)
        self.assertIn("<th>发言归属</th>", text)
        with self.assertRaises(FileExistsError):
            self.freeze_stance()

    def test_incomplete_review_and_wrong_quote_rejected_without_archive(self):
        data = json.loads(self.reviewed.read_text())
        data["sources"]["dgf"] = []
        self.reviewed.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.freeze_stance()
        data["sources"]["dgf"] = [{**data["sources"]["duoyu"][0], "id": "dgf", "published_at": self.data["sources"]["dgf"]["reviewable_posts"][0]["timestamp"],
                                      "source_scope": "大盘整体", "source_timescale": "春节前", "relation": "cross_horizon_opposite", "horizon": "longer_term"}]
        self.reviewed.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "quote absent"):
            self.freeze_stance()
        self.assertFalse((self.directory / "stance_resonance.json").exists())


    def test_institution_hidden_but_quoted_summary_displayed_and_archived(self):
        reviewed = json.loads(self.reviewed.read_text())
        for name, speaker in (("dgf", "institution"), ("duoyu", "quoted_other")):
            reviewed["sources"][name][0].update(speaker=speaker, relation="context")
        self.reviewed.write_text(json.dumps(reviewed, ensure_ascii=False))
        frozen = self.freeze_stance()
        self.assertEqual({name: len(rows) for name, rows in frozen["sources"].items()}, {"dgf": 1, "duoyu": 1})
        attach(self.page, self.signal)
        text = self.page.read_text()
        self.assertIn("大锅饭展示 0/1（本人 0）", text)
        self.assertIn("多鱼展示 1/1（本人 0）", text)
        self.assertIn("<th>发言归属</th>", text)
        self.assertNotIn("<td>institution</td>", text)
        self.assertIn("<td>总结／转述</td>", text)
        self.assertNotIn("dgf 观点", text)
        self.assertIn("duoyu 观点", text)


    def test_stance_support_and_opposition_control_exposure_hint(self):
        action = json.loads((self.directory / "trade_action.json").read_text())
        stance = {"sources": {"dgf": [{"relation": "same_scope_support"}], "duoyu": []}}
        bearish = trade_panel(action, stance)
        self.assertIn("同向 1 条：加强风险控制", bearish)
        self.assertNotIn("可考虑提高宽基敞口", bearish)
        action["primary"]["action"] = "buy"
        bullish = trade_panel(action, stance)
        self.assertIn("可考虑提高宽基敞口", bullish)
        stance["sources"]["duoyu"] = [{"relation": "same_scope_oppose"}]
        contested = trade_panel(action, stance)
        self.assertIn("同口径反证，谨慎", contested)
        self.assertNotIn("可考虑提高宽基敞口", contested)

if __name__ == "__main__":
    unittest.main()
