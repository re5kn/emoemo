"""入力中の文字列から「推薦に使う文」を切り出す処理と、推薦を出すきっかけの判定。

UI やOSに依存しない純粋なロジックなので、テストしやすいようここに分けています。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 文の終わりとみなす文字
SENTENCE_END = "。！？!?♪…"
_SPLIT = re.compile(r"(?<=[。！？!?♪…\n])(?![。！？!?♪…])")
# 末尾に付いている絵文字・記号・空白（推薦の邪魔になるので落とす）
_TRAILING_NOISE = re.compile(r"[\s\u200d\ufe0f\U0001F000-\U0001FAFF\u2600-\u27BF]+$")


def last_sentence(text: str, max_chars: int = 120) -> str:
    """カーソル直前の、空でない最後の1文を返す。

    「了解です。ありがとうございます！」→「ありがとうございます！」
    文末記号の後ろに何も書かれていなければ、その記号で終わる文を返す。
    """
    text = _TRAILING_NOISE.sub("", text or "")
    parts = [p.strip() for p in _SPLIT.split(text)]
    parts = [p for p in parts if p.strip(SENTENCE_END)]
    if not parts:
        return ""
    s = parts[-1]
    return s[-max_chars:]


def ends_sentence(text: str) -> bool:
    t = (text or "").rstrip()
    return bool(t) and t[-1] in SENTENCE_END


@dataclass
class TriggerState:
    """入力欄の文字列の変化を見て、推薦を出すタイミングを決める。

    - 文末記号（。！？など）が新しく入力された直後
    - 文字が変わったあと pause 秒以上入力が止まったとき
    同じ文字列に対しては一度しか発火しない。
    """

    pause: float = 1.0
    min_chars: int = 2
    _last_text: str | None = None
    _changed_at: float = 0.0
    _fired_for: str | None = None

    def update(self, text: str, now: float) -> bool:
        if text != self._last_text:
            grew = self._last_text is not None and len(text) > len(self._last_text)
            self._last_text = text
            self._changed_at = now
            if grew and ends_sentence(text) and self._ok(text):
                self._fired_for = text
                return True
            return False
        if (
            text != self._fired_for
            and now - self._changed_at >= self.pause
            and self._ok(text)
        ):
            self._fired_for = text
            return True
        return False

    def _ok(self, text: str) -> bool:
        return len(last_sentence(text).strip(SENTENCE_END)) >= self.min_chars
