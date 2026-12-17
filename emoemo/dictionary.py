"""絵文字辞書（emoji_ja.tsv）の読み込み。"""
from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path


@dataclass(frozen=True)
class EmojiEntry:
    emoji: str
    descriptions: tuple[str, ...]


def default_dictionary_path() -> Path:
    return Path(str(resources.files("emoemo") / "data" / "emoji_ja.tsv"))


def parse_dictionary(text: str) -> list[EmojiEntry]:
    """書式: 絵文字<TAB>説明文<TAB>説明文...  （# で始まる行と空行は無視）

    絵文字が "-" の行は「絵文字を付けない文」の例。複数行に分けて書ける。
    """
    entries: list[EmojiEntry] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split("\t") if c.strip()]
        if len(cols) < 2:
            raise ValueError(f"{lineno}行目: 説明文がありません: {raw!r}")
        emoji, descs = cols[0], tuple(cols[1:])
        if emoji == "-" and emoji in seen:  # 「絵文字なし」は複数行に分けて書ける
            i = next(i for i, e in enumerate(entries) if e.emoji == "-")
            entries[i] = EmojiEntry("-", entries[i].descriptions + descs)
            continue
        if emoji in seen:
            raise ValueError(f"{lineno}行目: 絵文字 {emoji} が重複しています")
        seen.add(emoji)
        entries.append(EmojiEntry(emoji, descs))
    return entries


def load_dictionary(path: str | Path | None = None) -> list[EmojiEntry]:
    p = Path(path) if path else default_dictionary_path()
    return parse_dictionary(p.read_text(encoding="utf-8"))
