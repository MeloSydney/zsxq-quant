#!/usr/bin/env python3
"""大锅饭导出脚本的窄范围离线回归测试。"""

import importlib.util
import io
import json
import tempfile
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "zsxq_export.py"
SPEC = importlib.util.spec_from_file_location("dgf_zsxq_export", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class FetchTopicsRegressionTests(unittest.TestCase):
    def test_authentication_failure_after_retries_fails_closed(self):
        error = urllib.error.HTTPError(
            "https://api.zsxq.com", 401, "Unauthorized", {}, io.BytesIO(b"")
        )
        with patch.object(MODULE.urllib.request, "urlopen", side_effect=error) as mocked_open, patch(
            "time.sleep", return_value=None
        ), redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "取消导出"):
                MODULE.fetch_topics("secret", "2026-11-01", "2026-11-02")
        self.assertEqual(mocked_open.call_count, 6)

    def test_business_error_after_retries_fails_closed(self):
        failed = {"succeeded": False, "error": "内部错误"}
        with patch.object(
            MODULE.urllib.request,
            "urlopen",
            side_effect=[FakeResponse(failed) for _ in range(6)],
        ) as mocked_open, patch("time.sleep", return_value=None), redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "取消导出"):
                MODULE.fetch_topics("secret", "2026-11-01", "2026-11-02")
        self.assertEqual(mocked_open.call_count, 6)

    def test_overlapping_pages_keep_first_topic_and_advance_cursor(self):
        first = {"topic_id": 123, "create_time": "2026-11-02T10:00:00+08:00"}
        overlap = {"topic_id": 123, "create_time": "2026-11-02T09:00:00+08:00"}
        second = {"topic_id": 456, "create_time": "2026-11-02T08:00:00+08:00"}
        pages = [
            {"succeeded": True, "resp_data": {"topics": [first], "is_end": False}},
            {"succeeded": True, "resp_data": {"topics": [overlap, second], "is_end": True}},
        ]
        with patch.object(MODULE.urllib.request, "urlopen", side_effect=map(FakeResponse, pages)) as mocked_open, patch(
            "time.sleep", return_value=None
        ):
            topics = MODULE.fetch_topics("secret", "2026-11-01", "2026-11-02")
        self.assertEqual(topics, [first, second])
        self.assertEqual(len({str(t["topic_id"]) for t in topics}), len(topics))
        self.assertEqual(mocked_open.call_count, 2)
        self.assertIn("end_time=2026-11-02T10%3A00%3A00%2B08%3A00", mocked_open.call_args_list[1].args[0].full_url)

    def test_missing_topic_id_fails_closed(self):
        page = {"succeeded": True, "resp_data": {"topics": [
            {"create_time": "2026-11-02T10:00:00+08:00"}
        ], "is_end": True}}
        with patch.object(MODULE.urllib.request, "urlopen", return_value=FakeResponse(page)):
            with self.assertRaisesRegex(RuntimeError, "缺少 topic_id"):
                MODULE.fetch_topics("secret", "2026-11-01", "2026-11-02")


class TopicIdContractTests(unittest.TestCase):
    def test_markdown_headings_include_original_topic_id(self):
        posts = [
            {
                "topic_id": "123",
                "created": "2026-11-01T10:00:00+08:00",
                "score": 8,
                "title": "标题",
                "text": "正文",
                "tags": [],
                "files": [],
                "comments": [],
                "ocr": "",
            }
        ]
        questions = [dict(posts[0], topic_id="456", score=None, title="问题")]
        markdown = MODULE.generate_markdown(
            posts,
            questions,
            "2026-11-01",
            "2026-11-02",
            2,
            0,
            True,
        )

        self.assertIn("## ⭐ 8分 | 11-01 10:00 | 标题 | ID `123`", markdown)
        self.assertIn("### ❓ ⭐ 无分 | 11-01 10:00 | 问题 | ID `456`", markdown)


class StageTimingTests(unittest.TestCase):
    def test_export_reports_network_wait_and_ocr_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            output.mkdir()
            link = Path(directory) / "dgf.html"
            link.symlink_to(output, target_is_directory=True)
            source = {"topic_id": 123, "type": "talk", "create_time": "2026-11-02T10:00:00+08:00",
                      "talk": {"text": "正文", "owner": {"name": "星主"}}}
            stdout = io.StringIO()
            with patch.object(MODULE, "OUTPUT_DIR", link), patch.object(
                MODULE, "fetch_topics", return_value=[source]
            ), patch.object(MODULE, "fetch_comments", return_value=[]), patch.object(
                MODULE, "ocr_topic_images", return_value=""
            ), patch("time.sleep", return_value=None), patch.object(
                sys, "argv", ["zsxq_export.py", "fake-token", "--start", "2026-11-02", "--end", "2026-11-02"]
            ), redirect_stdout(stdout):
                MODULE.main()
            report = stdout.getvalue()
            self.assertIn("阶段耗时（墙钟秒）：", report)
            for label in ("API 分页", "评论请求及展开", "帖间限流等待", "站内长文及附图", "帖子附图 OCR", "帖子格式化及审计", "Markdown 生成及写入"):
                self.assertRegex(report, label + r" \d+\.\d{3}")
            self.assertEqual(len(list(output.glob("*_raw_*.md"))), 1)


if __name__ == "__main__":
    unittest.main()
