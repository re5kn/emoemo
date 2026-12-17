"""選択した文に絵文字を足す処理（OS に依存しない部分）。"""
from __future__ import annotations

import re

_TRAILING_SPACE = re.compile(r"\s+$")


def append_emoji(text: str, emoji: str) -> str:
    """文の末尾に絵文字を足す。末尾の空白・改行は絵文字の後ろに残す。

    すでに同じ絵文字で終わっているときは何もしない。
    「ありがとうございます！\n」+ 🙏 →「ありがとうございます！🙏\n」
    """
    m = _TRAILING_SPACE.search(text)
    body, tail = (text[: m.start()], m.group()) if m else (text, "")
    if not body or body.endswith(emoji):
        return text
    return body + emoji + tail
