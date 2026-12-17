"""埋め込みベクトルの類似度で絵文字を推薦する。

流れ:
  1. 辞書の説明文をすべてベクトル化（初回だけ。結果はキャッシュに保存）
  2. 入力文をベクトル化
  3. コサイン類似度を計算し、絵文字ごとに「一番近い説明文」の値をスコアにする
  4. スコアの高い順に、しきい値を超えたものを最大 top_k 個返す
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from .dictionary import EmojiEntry, load_dictionary
from .text import last_sentence

DEFAULT_MODEL = "intfloat/multilingual-e5-small"
# multilingual-e5 は無関係な文どうしでも 0.7〜0.8 程度の値が出るため、しきい値は高めです。
# 実際のチャット文で tools/evaluate.py を回して調整してください。
DEFAULT_THRESHOLD = 0.86
# 1位とのスコア差がこれより大きい候補は出さない（ついでの候補を減らす）
DEFAULT_MAX_GAP = 0.03
# 「絵文字なし」の例文（辞書で絵文字が "-" の行）より、これ以上高くないと出さない
DEFAULT_MARGIN = 0.01
NONE = "-"

Embedder = Callable[[Sequence[str]], np.ndarray]


@dataclass(frozen=True)
class Suggestion:
    emoji: str
    score: float
    matched: str  # 一番近かった説明文（調整用）


class SentenceTransformerEmbedder:
    """sentence-transformers で動くローカルの埋め込みモデル。

    初回だけ Hugging Face からモデルをダウンロードし、その後はオフラインで動きます。
    入力した文章が外部に送られることはありません。
    """

    def __init__(self, model_name: str = DEFAULT_MODEL, device: str | None = None):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model = SentenceTransformer(model_name, device=device)
        # e5 系は先頭に "query: " を付ける決まり。文どうしの類似度は両側とも query にする。
        self.prefix = "query: " if "e5" in model_name.lower() else ""

    def __call__(self, texts: Sequence[str]) -> np.ndarray:
        vecs = self.model.encode(
            [self.prefix + t for t in texts],
            normalize_embeddings=True,
            convert_to_numpy=True,
            batch_size=64,
        )
        return np.asarray(vecs, dtype=np.float32)


def _normalize(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.maximum(n, 1e-12)


def default_cache_dir() -> Path:
    base = os.environ.get("EMOEMO_CACHE") or os.environ.get("LOCALAPPDATA")
    return Path(base) / "emoemo" if base else Path.home() / ".cache" / "emoemo"


class EmojiSuggester:
    def __init__(
        self,
        entries: list[EmojiEntry] | None = None,
        embedder: Embedder | None = None,
        *,
        model_name: str = DEFAULT_MODEL,
        threshold: float = DEFAULT_THRESHOLD,
        max_gap: float = DEFAULT_MAX_GAP,
        margin: float = DEFAULT_MARGIN,
        top_k: int = 3,
        cache_dir: str | Path | None = None,
    ):
        self.entries = entries if entries is not None else load_dictionary()
        self.embedder = embedder or SentenceTransformerEmbedder(model_name)
        self.threshold = threshold
        self.max_gap = max_gap
        self.margin = margin
        self.top_k = top_k

        texts: list[str] = []
        owner: list[int] = []
        for i, e in enumerate(self.entries):
            for d in e.descriptions:
                texts.append(d)
                owner.append(i)
        self._texts = texts
        self._owner = np.array(owner, dtype=np.int64)
        name = getattr(self.embedder, "model_name", None)
        self._matrix = self._load_or_build(texts, name, cache_dir)

    # ---- ベクトルの事前計算（キャッシュ付き） ----
    def _load_or_build(self, texts, name, cache_dir) -> np.ndarray:
        cache_file = None
        if name:  # モデル名が分かるときだけキャッシュする
            key = hashlib.sha256(("\n".join(texts) + "\0" + name).encode()).hexdigest()[:16]
            d = Path(cache_dir) if cache_dir else default_cache_dir()
            cache_file = d / f"vectors-{key}.npy"
            if cache_file.exists():
                m = np.load(cache_file)
                if m.shape[0] == len(texts):
                    return m
        m = _normalize(self.embedder(texts))
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            np.save(cache_file, m)
        return m

    # ---- 推薦 ----
    def scores(self, text: str) -> list[Suggestion]:
        """全絵文字のスコアを高い順に返す（しきい値なし。調整用）。"""
        q = _normalize(self.embedder([text]))[0]
        sims = self._matrix @ q
        best = np.full(len(self.entries), -1.0, dtype=np.float32)
        best_idx = np.zeros(len(self.entries), dtype=np.int64)
        for j in np.argsort(sims):  # 昇順に上書き → 最後に最大値が残る
            best[self._owner[j]] = sims[j]
            best_idx[self._owner[j]] = j
        order = np.argsort(-best)
        return [
            Suggestion(self.entries[i].emoji, float(best[i]), self._texts[best_idx[i]])
            for i in order
        ]

    def select(
        self, ranked: list[Suggestion], top_k: int | None = None, threshold: float | None = None
    ) -> list[Suggestion]:
        """scores() の結果から、実際に出す候補を選ぶ。

        - しきい値以上であること
        - 「絵文字なし」の例文より margin 以上高いこと（普通の文に近いなら出さない）
        - 1位とのスコア差が max_gap 以内であること
        """
        k = self.top_k if top_k is None else top_k
        th = self.threshold if threshold is None else threshold
        neutral = next((r.score for r in ranked if r.emoji == NONE), -1.0)
        cands = [
            r for r in ranked
            if r.emoji != NONE and r.score >= th and r.score - neutral >= self.margin
        ]
        if not cands:
            return []
        top = cands[0].score
        return [r for r in cands if top - r.score <= self.max_gap][:k]

    def suggest(
        self,
        text: str,
        top_k: int | None = None,
        threshold: float | None = None,
    ) -> list[Suggestion]:
        """入力中の文章から絵文字を推薦する。合うものがなければ空リスト。"""
        sentence = last_sentence(text)
        if not sentence:
            return []
        return self.select(self.scores(sentence), top_k, threshold)


_default: EmojiSuggester | None = None


def suggest(text: str, top_k: int = 3) -> list[str]:
    """一番手軽な入口。絵文字の文字列のリストを返す。

    例: suggest("リリースおめでとうございます！") → ['🎉', '🎊']
    """
    global _default
    if _default is None:
        _default = EmojiSuggester()
    return [s.emoji for s in _default.suggest(text, top_k=top_k)]
