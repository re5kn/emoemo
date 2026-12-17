"""コマンドラインで試す:  python -m emoemo "リリースおめでとうございます！"

引数なしで起動すると、1行ずつ入力して試せる対話モードになります。
"""
from __future__ import annotations

import argparse
import sys

from .text import last_sentence
from .suggester import DEFAULT_MODEL, DEFAULT_THRESHOLD, EmojiSuggester


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="emoemo", description="チャット文に合う絵文字を推薦します")
    ap.add_argument("text", nargs="*", help="推薦したい文（省略すると対話モード）")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--verbose", "-v", action="store_true", help="しきい値に関係なく上位5件のスコアを表示")
    args = ap.parse_args(argv)

    print("モデルを読み込み中...", file=sys.stderr)
    s = EmojiSuggester(model_name=args.model, threshold=args.threshold, top_k=args.top)

    def show(t: str) -> None:
        res = s.suggest(t)
        print(" ".join(x.emoji for x in res) if res else "（該当なし）")
        if args.verbose:
            ranked = s.scores(last_sentence(t) or t)
            for x in ranked[:5]:
                label = "（絵文字なし）" if x.emoji == "-" else x.emoji
                print(f"   {label} {x.score:.3f}  ← {x.matched}")
            none = next((x for x in ranked if x.emoji == "-"), None)
            if none and none not in ranked[:5]:
                print(f"   （絵文字なし） {none.score:.3f}  ← {none.matched}")

    if args.text:
        show(" ".join(args.text))
        return 0
    print("文を入力してください（空行で終了）", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            break
        show(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
