"""本物のモデルの代わりに、文字の出現でベクトルを作る簡易モデルで推薦処理を確かめる。"""
import numpy as np

from emoemo.dictionary import EmojiEntry, load_dictionary, parse_dictionary
from emoemo.suggester import EmojiSuggester


class CharEmbedder:
    """文字ごとのハッシュで作る bag-of-characters ベクトル（テスト専用）。"""

    model_name = None  # キャッシュしない

    def __call__(self, texts):
        out = np.zeros((len(texts), 512), dtype=np.float32)
        for i, t in enumerate(texts):
            for ch in t:
                out[i, hash(ch) % 512] += 1
        return out


ENTRIES = [
    EmojiEntry("🎉", ("おめでとう", "お祝い")),
    EmojiEntry("🙏", ("ありがとう", "お願いします")),
    EmojiEntry("😢", ("悲しい", "残念")),
]


def make(**kw):
    return EmojiSuggester(ENTRIES, CharEmbedder(), **kw)


def test_best_match_ranks_first():
    s = make(threshold=0.5)
    assert s.suggest("ありがとう！")[0].emoji == "🙏"
    assert s.suggest("おめでとう")[0].emoji == "🎉"


def test_threshold_filters_everything():
    s = make(threshold=0.99)
    assert s.suggest("全然関係ない文章") == []


def test_uses_last_sentence_only():
    s = make(threshold=0.5)
    assert s.suggest("悲しい。ありがとう")[0].emoji == "🙏"


def test_scores_reports_matched_description():
    s = make()
    top = s.scores("お願いします")[0]
    assert top.emoji == "🙏" and top.matched == "お願いします"
    assert abs(top.score - 1.0) < 1e-5


def test_top_k_and_gap():
    s = make(threshold=0.0, max_gap=1.0)
    assert len(s.suggest("おめでとう", top_k=2)) == 2
    s = make(threshold=0.0, max_gap=0.0)
    assert len(s.suggest("おめでとう")) == 1


def test_cache_roundtrip(tmp_path):
    class Named(CharEmbedder):
        model_name = "fake"

        def __init__(self):
            self.calls = 0

        def __call__(self, texts):
            self.calls += 1
            return super().__call__(texts)

    e1 = Named()
    EmojiSuggester(ENTRIES, e1, cache_dir=tmp_path)
    assert list(tmp_path.glob("vectors-*.npy"))
    e2 = Named()
    EmojiSuggester(ENTRIES, e2, cache_dir=tmp_path)
    assert e2.calls == 0  # 辞書のベクトル化はキャッシュから読むので呼ばれない


def test_bundled_dictionary_is_valid():
    entries = load_dictionary()
    assert len(entries) >= 100
    assert all(e.descriptions for e in entries)


def test_parse_errors():
    import pytest

    with pytest.raises(ValueError):
        parse_dictionary("🎉\n")
    with pytest.raises(ValueError):
        parse_dictionary("🎉\ta\n🎉\tb\n")


def test_neutral_examples_suppress_suggestions():
    entries = ENTRIES + [EmojiEntry("-", ("入力します",))]
    s = EmojiSuggester(entries, CharEmbedder(), threshold=0.0, max_gap=1.0)
    assert s.suggest("入力します") == []  # 「絵文字なし」が一番近い
    assert s.suggest("ありがとう")[0].emoji == "🙏"
    assert all(r.emoji != "-" for r in s.suggest("ありがとう"))


def test_neutral_lines_are_merged():
    entries = parse_dictionary("-\ta\tb\n🎉\tc\n-\td\n")
    assert entries[0] == EmojiEntry("-", ("a", "b", "d"))
    assert len(entries) == 2
