#!/usr/bin/env python3
"""Extract reviewed DGF, Duoyu, subtitle and BruceGold chat HTML as readable text."""
import html as htmlmod
import re
import sys
from pathlib import Path
import json

from rolling_forecast import chat_cards, chat_paths



def strip_tags(s: str) -> str:
    s = re.sub(r"<style.*?</style>|<script.*?</script>", "", s, flags=re.S)
    s = re.sub(r"data:image/[^\"']+", "", s)  # 丢弃 base64 图片数据
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmlmod.unescape(s)
    return re.sub(r"[ \t]+", " ", s).strip()


def grab(block: str, pattern: str) -> str:
    m = re.search(pattern, block, flags=re.S)
    return strip_tags(m.group(1)) if m else ""


def main(path: str) -> None:
    s = open(path, encoding="utf-8").read()
    out = []

    # post-card format (dgf/duoyu)
    for c in re.split(r'<article class="post-card"', s)[1:]:
        if re.search(r'\bdata-unscored="1"', c.split('>', 1)[0]):
            continue
        ts_m = re.search(r'data-ts="([^"]+)"', c)
        id_m = re.search(r'data-post-id="([^"]+)"', c)
        post_id = id_m.group(1) if id_m else "?"
        ts = ts_m.group(1) if ts_m else "?"
        title = grab(c, r"<h3>(.*?)</h3>")
        stance = grab(c, r'<p class="market-stance"[^>]*>(.*?)</p>')
        summary = grab(c, r'<div class="summary">(.*?)</div>')
        raw = grab(c, r'<details class="raw-block"[^>]*>.*?<pre>(.*?)</pre>')
        if len(raw) > 700:
            raw = raw[:700] + " …(截断)"
        out.append(f"### [{ts}] {title} | ID {post_id}\n态度行: {stance}\n总结: {summary}\n原文: {raw}\n")

    # sub-card format (brucegold)
    for c in re.split(r'<article class="sub-card"', s)[1:]:
        meta_m = re.search(r"发布时间：(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))", c)
        ts = meta_m.group(1).replace("T", " ") if meta_m else "?"
        url_m = re.search(r'href="(https://www\.douyin\.com/video/(\d+))"', c)
        post_id = url_m.group(2) if url_m else "?"
        title = grab(c, r"<h3>(.*?)</h3>")
        stance = grab(c, r'<p class="market-stance"[^>]*>(.*?)</p>')
        summary = grab(c, r'<h4>总结归纳</h4>\s*<p>(.*?)</p>')
        raw = grab(c, r'<details class="transcript"[^>]*>.*?<ol>(.*?)</ol>')
        if len(raw) > 700:
            raw = raw[:700] + " …(截断)"
        out.append(f"### [{ts}] {title} | ID {post_id}\n态度行: {stance}\n总结: {summary}\n原文: {raw}\n")

    if Path(path).stem.endswith("_群聊"):
        html_path = Path(path)
        signals = chat_cards(html_path)
        raw, _ = chat_paths(html_path)
        payload = json.loads(raw.read_text(encoding="utf-8"))
        messages = {item["id"]: item for item in payload["messages"]}
        from importlib.util import module_from_spec, spec_from_file_location
        from rolling_forecast import CHAT_RENDERER
        spec = spec_from_file_location("render_browser_chat", CHAT_RENDERER)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载群聊渲染器: {CHAT_RENDERER}")
        renderer = module_from_spec(spec)
        spec.loader.exec_module(renderer)
        for block in renderer.build_blocks(payload):
            ident = block["block_id"]
            signal = signals[ident]
            clock = signal.timestamp.strftime("%Y-%m-%d %H:%M") if signal.time_known else f"{block['day']} 未标精确分钟"
            text = "\n".join(messages[message_id]["text"] for message_id in block["message_ids"] if messages[message_id]["text"])
            out.append(f"### [{clock}] 群聊消息块 | ID {ident}\n评分: {signal.score:+d}｜范围: {signal.scope or '未指定'}｜时间尺度: {signal.timescale or '未指定'}\n依据: {signal.evidence}\n原文: {text or '（无文字；图片未 OCR）'}\n")
    print("\n".join(out))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法: extract_text.py <final.html>")
    main(sys.argv[1])
