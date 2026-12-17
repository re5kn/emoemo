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
    rows = []  # (top1 score, top1 正解か, 絵文字を付けるべき文か)
    for text, gold in samples:
        ranked = s.scores(last_sentence(text))
        top = ranked[0]
        ok = top.emoji in gold
        rows.append((top.score, ok, bool(gold)))
        mark = "○" if ok else ("-" if not gold else "×")
        cands = "  ".join(f"{r.emoji}{r.score:.3f}" for r in ranked[:3])
        print(f"{mark} {text[:28]:<28}  {cands}   期待: {' '.join(gold) or '（なし）'}")

    if args.sweep:
        print("\nしきい値   正解率  付いた割合  余計に付いた")
        best = None
        for th in np.arange(0.78, 0.95, 0.01):
            fired = [(ok, want) for sc, ok, want in rows if sc >= th]
            n_want = sum(1 for *_, w in rows if w) or 1
            n_none = sum(1 for *_, w in rows if not w) or 1
            correct = sum(1 for ok, w in fired if ok)
            prec = correct / len(fired) if fired else 0.0
            rec = correct / n_want
            fp = sum(1 for ok, w in fired if not w) / n_none
            f = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
            print(f"  {th:.2f}     {prec:5.0%}    {rec:5.0%}      {fp:5.0%}")
            if best is None or f > best[0]:
                best = (f, th)
        print(f"\nおすすめのしきい値: {best[1]:.2f}  （--threshold で指定できます）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
