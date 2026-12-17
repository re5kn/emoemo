"""しきい値を決めるための評価ツール。

    python tools/evaluate.py                    # 各文の上位3件のスコアを表示
    python tools/evaluate.py --sweep            # しきい値ごとの成績を表示して、おすすめ値を出す
    python tools/evaluate.py --samples my.tsv   # 自分で用意したチャット文で評価

samples.tsv の書式: 文<TAB>付いてほしい絵文字（スペース区切り）。2列目が空なら「付かないのが正解」。
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from emoemo.suggester import DEFAULT_MODEL, EmojiSuggester  # noqa: E402
from emoemo.text import last_sentence  # noqa: E402


def load_samples(path):
    out = []
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip() or line.startswith("#"):
            continue
        text, _, gold = line.partition("\t")
        out.append((text.strip(), set(gold.split())))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=os.path.join(os.path.dirname(__file__), "samples.tsv"))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--sweep", action="store_true")
    args = ap.parse_args()

    s = EmojiSuggester(model_name=args.model)
    samples = load_samples(args.samples)
    results = []  # (scores() の結果, 期待する絵文字)
    for text, gold in samples:
        ranked = s.scores(last_sentence(text))
        results.append((ranked, gold))
        got = s.select(ranked)
        ok = bool(got) and got[0].emoji in gold if gold else not got
        cands = "  ".join(
            f"{'なし' if r.emoji == '-' else r.emoji}{r.score:.3f}" for r in ranked[:3]
        )
        shown = " ".join(g.emoji for g in got) or "（なし）"
        print(f"{'○' if ok else '×'} {text[:24]:<24} 出力: {shown:<8} 上位: {cands}   期待: {' '.join(gold) or '（なし）'}")

    if args.sweep:
        print("\nしきい値   正解率  付いた割合  余計に付いた")
        n_want = sum(1 for _, g in results if g) or 1
        n_none = sum(1 for _, g in results if not g) or 1
        best = None
        for th in np.arange(0.80, 0.97, 0.01):
            fired = correct = fp = 0
            for ranked, gold in results:
                got = s.select(ranked, threshold=th)
                if not got:
                    continue
                fired += 1
                correct += got[0].emoji in gold
                fp += not gold
            prec = correct / fired if fired else 0.0
            rec = correct / n_want
            f = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
            print(f"  {th:.2f}     {prec:5.0%}    {rec:5.0%}      {fp / n_none:5.0%}")
            if best is None or f > best[0]:
                best = (f, th)
        print(f"\nおすすめのしきい値: {best[1]:.2f}  （--threshold で指定できます）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
